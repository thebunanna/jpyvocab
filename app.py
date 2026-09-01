from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from engine import Engine, get_parsed_str, get_detailed
from audio import play_text
from translate import translate_text
import os
import io
from google.cloud import texttospeech
from pydub import AudioSegment, effects
import base64
from google.auth.transport import requests
from google.oauth2 import id_token
from functools import wraps

app = Flask(__name__)
CORS(app)

engine = Engine()
tts_client = texttospeech.TextToSpeechClient(client_options={"api_key": os.environ.get("TTS_KEY")})

# Allowed email for access
ALLOWED_EMAIL = "thebunanna@gmail.com"

# Auth decorator
def require_auth(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_header = request.headers.get('Authorization')
        if not auth_header or not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Unauthorized', 'message': 'No token provided'}), 401
        
        token = auth_header.split('Bearer ')[1]
        
        try:
            # Verify the Google ID token
            idinfo = id_token.verify_oauth2_token(token, requests.Request())
            
            # Verify email
            email = idinfo.get('email')
            if email != ALLOWED_EMAIL:
                return jsonify({'error': 'Unauthorized', 'message': f'Access denied for {email}'}), 403
            
            # Token is valid and email matches
            request.user_email = email
            return f(*args, **kwargs)
        
        except Exception as e:
            print(f"Token verification failed: {e}")
            return jsonify({'error': 'Unauthorized', 'message': 'Invalid token'}), 401
    
    return decorated_function

@app.route('/api/verify-token', methods=['POST'])
def verify_token():
    """Verify Google OAuth token"""
    auth_header = request.headers.get('Authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        return jsonify({'success': False, 'error': 'No token provided'}), 401
    
    token = auth_header.split('Bearer ')[1]
    
    try:
        idinfo = id_token.verify_oauth2_token(token, requests.Request())
        email = idinfo.get('email')
        
        if email != ALLOWED_EMAIL:
            return jsonify({'success': False, 'error': f'Access denied for {email}'}), 403
        
        return jsonify({'success': True, 'email': email})
    except Exception as e:
        print(f"Token verification failed: {e}")
        return jsonify({'success': False, 'error': 'Invalid token'}), 401

@app.route('/api/next', methods=['GET'])
@require_auth
def get_next():
    """Get the next card and sentence to review"""
    text, card, vocab = engine.get_next()
    
    # Parse the text
    t_str, comp_str = get_parsed_str(text)
    hira_str, kata_str = t_str
    comp_str_split = comp_str.split(" ")
    
    # Get detailed info for all words
    detailed = get_detailed(text, 80)
    
    return jsonify({
        'text': text,
        'words': comp_str_split,
        'hiragana': hira_str.split(" "),
        'katakana': kata_str.split(" "),
        'vocab': {
            'id': vocab['id'],
            'word': vocab['word'],
            'hira': vocab['hira'],
            'translated': vocab['translated']
        },
        'card': {
            'scheduled_days': card.scheduled_days,
            'state': card.state.value,
            'reps': card.reps,
            'difficulty': card.difficulty
        },
        'card_dict': card.to_dict(),
        'detailed': detailed
    })

@app.route('/api/review', methods=['POST'])
@require_auth
def review_card():
    """Submit a rating for the current card"""
    data = request.json
    rating = data.get('rating')
    card_data = data.get('card')
    vocab_id = data.get('vocab_id')
    
    if rating is None or card_data is None or vocab_id is None:
        return jsonify({'error': 'Missing rating, card data, or vocab_id'}), 400
    
    # Rating: 0=Again, 1=Hard, 2=Good, 3=Easy (maps to FSRS Rating enum which is 1-4)
    from fsrs import Rating, Card
    rating_map = {0: Rating.Again, 1: Rating.Hard, 2: Rating.Good, 3: Rating.Easy}
    fsrs_rating = rating_map.get(rating)
    
    if fsrs_rating is None:
        return jsonify({'error': 'Invalid rating value'}), 400
    
    # Reconstruct Card object from data
    card = Card.from_dict(card_data)
    
    updated_card = engine.review_card(
        card, 
        vocab_id, 
        fsrs_rating
    )
    
    return jsonify({
        'success': True,
        'card': {
            'scheduled_days': updated_card.scheduled_days,
            'state': updated_card.state.value,
            'reps': updated_card.reps
        }
    })

@app.route('/api/ban-word', methods=['POST'])
@require_auth
def ban_word():
    """Toggle ban status for a word"""
    data = request.json
    word = data.get('word')
    
    if not word:
        return jsonify({'error': 'No word provided'}), 400
    
    engine.ban_word(word)
    is_banned = word in engine.banned
    
    return jsonify({
        'success': True,
        'word': word,
        'banned': is_banned
    })

@app.route('/api/translate', methods=['POST'])
@require_auth
def translate():
    """Translate Japanese text to English"""
    data = request.json
    text = data.get('text')
    
    if not text:
        return jsonify({'error': 'No text provided'}), 400
    
    translated = translate_text(text)
    
    return jsonify({
        'original': text,
        'translated': translated
    })

@app.route('/api/audio', methods=['POST'])
@require_auth
def get_audio():
    """Generate and return audio for Japanese text"""
    data = request.json
    text = data.get('text')
    
    if not text:
        return jsonify({'error': 'No text provided'}), 400
    
    # Generate audio using Google Cloud TTS
    synthesis_input = texttospeech.SynthesisInput(text=text)
    voice = texttospeech.VoiceSelectionParams(
        language_code="ja-JP", name="ja-JP-Standard-A"
    )
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3
    )
    
    response = tts_client.synthesize_speech(
        input=synthesis_input, voice=voice, audio_config=audio_config
    )
    
    # Normalize audio
    s = io.BytesIO(response.audio_content)
    song = effects.normalize(AudioSegment.from_file(s)) - 2
    
    # Export to bytes
    audio_bytes = io.BytesIO()
    song.export(audio_bytes, format='mp3')
    audio_bytes.seek(0)
    
    # Return as base64 for easy embedding
    audio_b64 = base64.b64encode(audio_bytes.read()).decode('utf-8')
    
    return jsonify({
        'audio': audio_b64
    })

@app.route('/api/parse', methods=['POST'])
@require_auth
def parse_text():
    """Parse Japanese text and return detailed information"""
    data = request.json
    text = data.get('text')
    
    if not text:
        return jsonify({'error': 'No text provided'}), 400
    
    t_str, comp_str = get_parsed_str(text)
    hira_str, kata_str = t_str
    detailed = get_detailed(text, 80)
    
    return jsonify({
        'words': comp_str.split(" "),
        'hiragana': hira_str.split(" "),
        'katakana': kata_str.split(" "),
        'detailed': detailed
    })

@app.route('/api/stats', methods=['GET'])
@require_auth
def get_stats():
    """Get statistics about current session"""
    return jsonify({
        'redo_count': len(engine.redo),
        'visited_count': len(engine.visted),
        'banned_count': len(engine.banned)
    })

@app.route('/')
def index():
    """Serve the main page"""
    return send_file('templates/index.html')

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
