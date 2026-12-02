from flask import Flask, jsonify, request, send_file, session
from engine import Engine
from lookup import parse_sentence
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
from datetime import timedelta
import secrets
from concurrent.futures import ThreadPoolExecutor

app = Flask(__name__)

# Local dev/testing mode: skips Google sign-in for API calls so automated
# browsers (Chrome DevTools) can drive the app. Only honoured for direct
# loopback requests (see _dev_bypass), never for proxied/production traffic.
DEV_MODE = os.environ.get('JPYVOCAB_DEV') == '1'
if DEV_MODE:
    print("\n" + "!" * 70 +
          "\n  JPYVOCAB_DEV=1: AUTH BYPASS ENABLED for loopback requests. Never use in production." +
          "\n" + "!" * 70 + "\n", flush=True)

def _load_secret_key():
    """Stable secret so the session survives restarts (env wins, else a local file)."""
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.secret_key')
    if not os.path.exists(path):
        with open(path, 'w') as f:
            f.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    with open(path) as f:
        return f.read().strip()

app.config.update(
    SECRET_KEY=_load_secret_key(),
    PERMANENT_SESSION_LIFETIME=timedelta(days=60),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    # Production is HTTPS (.page is HSTS-preloaded); dev mode runs on plain http.
    SESSION_COOKIE_SECURE=not DEV_MODE,
)

engine = Engine()

# engine.py's module-level Jamdict caches a SQLite connection bound to the
# first thread that uses it, and Flask serves each request on a new thread.
# Run all engine/dictionary work on one dedicated thread so that connection
# is always used from the thread that created it (this also serialises access
# to Engine's shared state, which is fine for a single user).
_engine_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='engine')

def run_engine(fn, *args, **kwargs):
    return _engine_executor.submit(fn, *args, **kwargs).result()
tts_client = texttospeech.TextToSpeechClient(client_options={"api_key": os.environ.get("TTS_KEY")})

# Single-user app: only this Google account may access it.
ALLOWED_EMAIL = "thebunanna@gmail.com"
GOOGLE_CLIENT_ID = os.environ.get(
    'GOOGLE_CLIENT_ID',
    "448742772334-3brst5hb2skd403o2999v9fdspb9a8ro.apps.googleusercontent.com",
)

def _dev_bypass():
    """True only in dev mode for a direct (non-proxied) request from this machine."""
    return (
        DEV_MODE
        and request.remote_addr in ('127.0.0.1', '::1')
        and 'X-Forwarded-For' not in request.headers
        and 'X-Real-IP' not in request.headers
    )

def is_authenticated():
    return session.get('email') == ALLOWED_EMAIL or _dev_bypass()

def require_auth(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not is_authenticated():
            return jsonify({'error': 'Unauthorized'}), 401
        return f(*args, **kwargs)
    return decorated_function

@app.route('/api/login', methods=['POST'])
def login():
    """Exchange a Google ID token (from Sign-In) for a long-lived session cookie."""
    token = (request.json or {}).get('credential')
    if not token:
        return jsonify({'success': False, 'error': 'No credential provided'}), 400
    try:
        idinfo = id_token.verify_oauth2_token(token, requests.Request(), GOOGLE_CLIENT_ID)
    except Exception as e:
        print(f"Token verification failed: {e}")
        return jsonify({'success': False, 'error': 'Invalid token'}), 401
    if idinfo.get('email') != ALLOWED_EMAIL or not idinfo.get('email_verified'):
        return jsonify({'success': False, 'error': 'Access denied'}), 403
    session.clear()
    session.permanent = True
    session['email'] = ALLOWED_EMAIL
    return jsonify({'success': True})

@app.route('/api/me', methods=['GET'])
def me():
    return jsonify({'authenticated': is_authenticated(), 'dev': _dev_bypass()})

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})

@app.route('/api/next', methods=['GET'])
@require_auth
def get_next():
    """Get the next card and sentence to review"""
    text, card, vocab = run_engine(engine.get_next)
    
    # Tokenise + dictionary lookups (local-first; see lookup.py)
    words, hiragana, katakana, detailed = run_engine(parse_sentence, text, 80)

    return jsonify({
        'text': text,
        'words': words,
        'hiragana': hiragana,
        'katakana': katakana,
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

_last_review_key = None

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

    # Idempotency: a duplicate submit (double tap, retry) carries the identical
    # pre-review card state. Applying it again would double-advance the FSRS
    # schedule, so acknowledge it without re-reviewing. Single user, so one
    # remembered key is enough. Check+review run as one job on the engine
    # thread, so concurrent duplicates can't both get through.
    review_key = (vocab_id, card_data.get('last_review'), card_data.get('reps'), card_data.get('due'))

    def review_once():
        global _last_review_key
        if review_key == _last_review_key:
            return None
        result = engine.review_card(card, vocab_id, fsrs_rating)
        _last_review_key = review_key
        return result

    updated_card = run_engine(review_once)
    if updated_card is None:
        return jsonify({'success': True, 'duplicate': True})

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
    
    run_engine(engine.ban_word, word)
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
    
    words, hiragana, katakana, detailed = run_engine(parse_sentence, text, 80)

    return jsonify({
        'words': words,
        'hiragana': hiragana,
        'katakana': katakana,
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
    # The Werkzeug debugger allows arbitrary code execution, so it is only
    # enabled in local dev mode, which also binds to loopback only.
    app.run(debug=DEV_MODE, host='127.0.0.1' if DEV_MODE else '0.0.0.0', port=5000)
