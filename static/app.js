// Global state
let currentData = null;
let currentWordIndex = 0;
let userInput = [];
let initialized = false;

// API base URL
const API_BASE = '/api';

// Auth: the server sets an HttpOnly session cookie after a one-time Google
// Sign-In, so the frontend never stores tokens. fetch() sends the cookie
// automatically (same origin).
function showApp() {
    document.getElementById('login-screen').style.display = 'none';
    document.getElementById('app-content').style.display = 'block';
    init();
}

function showLogin(message = '') {
    document.getElementById('app-content').style.display = 'none';
    document.getElementById('login-screen').style.display = 'flex';
    document.getElementById('login-error').textContent = message;
}

// Wrapper for API calls: JSON in/out, bounces to login on 401/403.
async function api(path, body) {
    const opts = body === undefined ? {} : {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    };
    const res = await fetch(`${API_BASE}${path}`, opts);
    if (res.status === 401 || res.status === 403) {
        showLogin('Session expired. Please sign in again.');
        throw new Error('Unauthorized');
    }
    if (!res.ok) throw new Error(`${path} failed: ${res.status}`);
    return res.json();
}

// Google Sign-In callback
async function handleCredentialResponse(response) {
    try {
        const res = await fetch(`${API_BASE}/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ credential: response.credential }),
        });
        const data = await res.json();
        if (data.success) {
            showApp();
        } else {
            showLogin('Access denied. Only authorized accounts can access this app.');
        }
    } catch (err) {
        console.error('Auth error:', err);
        showLogin('Authentication failed. Please try again.');
    }
}

// Check for an existing session on load
window.addEventListener('load', async () => {
    try {
        const res = await fetch(`${API_BASE}/me`);
        const data = await res.json();
        if (data.dev) showDevBanner();
        if (data.authenticated) showApp();
    } catch (err) {
        console.error('Session check failed:', err);
    }
});

// Visible marker so dev mode (auth bypass) is never mistaken for production.
function showDevBanner() {
    const banner = document.createElement('div');
    banner.textContent = 'DEV MODE: auth bypassed';
    banner.className = 'fixed top-0 left-0 right-0 z-[100] bg-red-700 text-white text-xs text-center py-0.5 pointer-events-none';
    document.body.appendChild(banner);
}

// Logout handler
function setupLogout() {
    document.getElementById('logout-btn').addEventListener('click', async () => {
        await fetch(`${API_BASE}/logout`, { method: 'POST' });
        location.reload();
    });
}

// Initialize app
async function init() {
    if (initialized) return;
    initialized = true;
    setupLogout();
    setupViewportHandler();
    await loadNext();
    setupEventListeners();
}

// Keep the fixed input bar above the on-screen keyboard.
// On many mobile browsers (notably iOS Safari) the keyboard overlays the page
// without shrinking the layout viewport, so `position: fixed; bottom: 0` and
// `dvh` units don't respond. The VisualViewport API reports the actually
// visible area, letting us translate the input bar up above the keyboard.
function setupViewportHandler() {
    const vv = window.visualViewport;
    if (!vv) return;

    const inputBar = document.getElementById('input-bar');
    if (!inputBar) return;

    const update = () => {
        // Only apply on mobile layout (input bar is fixed). On md+ it's static.
        if (window.getComputedStyle(inputBar).position !== 'fixed') {
            inputBar.style.transform = '';
            return;
        }
        // Amount of the layout viewport hidden below the visual viewport
        // (i.e. the keyboard height, plus any offset from scrolling).
        const offset = Math.round(window.innerHeight - vv.height - vv.offsetTop);
        inputBar.style.transform = offset > 0 ? `translateY(-${offset}px)` : '';
        // Keyboard covers the home indicator, so drop the safe-area padding.
        // (On Android with interactive-widget=resizes-content the layout
        // viewport shrinks instead, offset stays 0, and only this check differs.)
        const keyboardOpen = offset > 0 || (vv.height < window.screen.height * 0.75 && document.activeElement?.id === 'word-input');
        inputBar.classList.toggle('keyboard-open', keyboardOpen);
    };

    vv.addEventListener('resize', update);
    vv.addEventListener('scroll', update);
    update();
}

// Setup event listeners
function setupEventListeners() {
    const wordInput = document.getElementById('word-input');
    
    // Submit typed sentence (Enter on desktop, "Go" on mobile keyboards, or Check button)
    document.getElementById('input-bar').addEventListener('submit', async (e) => {
        e.preventDefault();
        // Ignore repeat submits once review is showing or a card is loading
        if (loadNextPromise || !document.getElementById('review-phase').classList.contains('hidden')) return;
        const words = splitWords(wordInput.value);
        const needed = currentData.words.length;
        if (words.length >= needed) {
            userInput = words;
            await showReviewPhase();
        } else {
            setTypingHint(`${words.length} / ${needed} words. Type ${needed - words.length} more before checking.`, true);
            wordInput.classList.remove('shake');
            void wordInput.offsetWidth; // restart animation
            wordInput.classList.add('shake');
            wordInput.focus();
        }
    });

    wordInput.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') loadNext();
    });

    document.getElementById('skip-typing').addEventListener('click', () => loadNext());

    // Handle typing display update
    wordInput.addEventListener('input', (e) => {
        updateTypingDisplay(e.target.value);
        updateWordCount(e.target.value);
    });

    // Navigation buttons
    document.getElementById('prev-word').addEventListener('click', () => {
        if (currentWordIndex > 0) {
            currentWordIndex--;
            updateWordDisplay();
        }
    });

    document.getElementById('next-word').addEventListener('click', () => {
        if (currentWordIndex < currentData.words.length - 1) {
            currentWordIndex++;
            updateWordDisplay();
        }
    });

    // Audio replay
    document.getElementById('replay-audio').addEventListener('click', async () => {
        unlockAudio();
        await playAudio(currentData.text);
    });

    // Skip without rating (mobile equivalent of Escape)
    document.getElementById('skip-review').addEventListener('click', () => loadNext());

    // Ban word
    document.getElementById('ban-word').addEventListener('click', async () => {
        const word = currentData.words[currentWordIndex];
        await banWord(word);
    });

    // Rating buttons
    document.querySelectorAll('.rating-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
            const rating = parseInt(btn.dataset.rating);
            await submitReview(rating);
        });
    });

    // Arrow keys for navigation
    document.addEventListener('keydown', (e) => {
        if (document.getElementById('review-phase').classList.contains('hidden')) {
            return;
        }

        if (e.key === 'ArrowLeft') {
            e.preventDefault();
            if (currentWordIndex > 0) {
                currentWordIndex--;
                updateWordDisplay();
            }
        } else if (e.key === 'ArrowRight') {
            e.preventDefault();
            if (currentWordIndex < currentData.words.length - 1) {
                currentWordIndex++;
                updateWordDisplay();
            }
        } else if (e.key === 'r') {
            e.preventDefault();
            playAudio(currentData.text);
        } else if (e.key === 'b') {
            e.preventDefault();
            const word = currentData.words[currentWordIndex];
            banWord(word);
        } else if (e.key >= '0' && e.key <= '3') {
            e.preventDefault();
            submitReview(parseInt(e.key));
        } else if (e.key === 'Escape') {
            e.preventDefault();
            loadNext();
        }
    });
}

// Load next card
// Only one card load at a time: repeated Skip/Escape/rating taps while a load
// is in flight reuse it instead of fetching (and swapping in) another card.
let loadNextPromise = null;
function loadNext() {
    if (!loadNextPromise) {
        setReviewControlsEnabled(false);
        loadNextPromise = loadNextInner().finally(() => {
            loadNextPromise = null;
            setReviewControlsEnabled(true);
        });
    }
    return loadNextPromise;
}

async function loadNextInner() {
    showLoading(true);
    
    try {
        audioEl.pause();
        currentData = await api('/next');
        
        currentWordIndex = 0;
        userInput = [];
        
        // Update vocab display
        document.getElementById('vocab-word').textContent = currentData.vocab.word;
        document.getElementById('vocab-translation').textContent = currentData.vocab.translated;
        
        // Reset and show typing phase
        document.getElementById('word-input').value = '';
        document.getElementById('typing-phase').classList.remove('hidden');
        document.getElementById('review-phase').classList.add('hidden');
        
        // Hide vocab info during typing
        document.getElementById('vocab-word').classList.add('hidden');
        document.getElementById('vocab-translation').classList.add('hidden');
        
        prefetchAudio(currentData.text).catch(() => {});
        updateTypingDisplay('');
        updateWordCount('');
        document.getElementById('word-input').focus();
        
    } catch (error) {
        console.error('Error loading next card:', error);
        alert('Error loading next card. Check console for details.');
    } finally {
        showLoading(false);
    }
}

// Split typed input on any whitespace (incl. full-width IME space U+3000)
function splitWords(value) {
    return value.trim().split(/\s+/).filter(w => w);
}

function setTypingHint(text, isError = false) {
    const hint = document.getElementById('typing-hint');
    hint.textContent = text;
    hint.classList.toggle('text-red-400', isError);
    hint.classList.toggle('text-gray-400', !isError);
}

function updateWordCount(value) {
    if (!currentData) return;
    const count = splitWords(value).length;
    const needed = currentData.words.length;
    setTypingHint(count >= needed
        ? `${count} / ${needed} words. Ready, press Enter or Check.`
        : `${count} / ${needed} words`);
}

// Update typing display
function updateTypingDisplay(input) {
    const display = document.getElementById('sentence-display');
    const hasTrailingSpace = input.endsWith(' ') && input.trim().length > 0;
    const inputWords = input.trim().split(/\s+/).filter(w => w);
    
    let html = '';
    
    if (hasTrailingSpace && inputWords.length < currentData.words.length) {
        // After space: show all typed words as green, next word as yellow
        for (let i = 0; i < inputWords.length && i < currentData.words.length; i++) {
            html += `<span class="word px-1.5 py-0.5 rounded-lg font-medium bg-green-600 text-white">${escapeHtml(currentData.words[i])}</span>`;
        }
        
        // Show next word as yellow (current target)
        if (inputWords.length < currentData.words.length) {
            html += `<span class="word current px-1.5 py-0.5 rounded-lg font-bold bg-yellow-500 text-gray-900">${escapeHtml(currentData.words[inputWords.length])}</span>`;
        }
        
        // Remaining words (gray)
        for (let i = inputWords.length + 1; i < currentData.words.length; i++) {
            html += `<span class="word px-1.5 py-0.5 rounded-lg font-medium bg-gray-600 text-gray-300">${escapeHtml(currentData.words[i])}</span>`;
        }
    } else {
        // While typing: show completed words as green, current word as yellow
        for (let i = 0; i < inputWords.length - 1 && i < currentData.words.length; i++) {
            html += `<span class="word px-1.5 py-0.5 rounded-lg font-medium bg-green-600 text-white">${escapeHtml(currentData.words[i])}</span>`;
        }
        
        // Current word being typed (yellow)
        if (inputWords.length > 0 && inputWords.length <= currentData.words.length) {
            html += `<span class="word current px-1.5 py-0.5 rounded-lg font-bold bg-yellow-500 text-gray-900">${escapeHtml(currentData.words[inputWords.length - 1])}</span>`;
        }
        
        // Remaining words (gray)
        for (let i = inputWords.length; i < currentData.words.length; i++) {
            html += `<span class="word px-1.5 py-0.5 rounded-lg font-medium bg-gray-600 text-gray-300">${escapeHtml(currentData.words[i])}</span>`;
        }
    }
    
    display.innerHTML = html;
}

// Show review phase
async function showReviewPhase() {
    // Must run synchronously inside the submit gesture so iOS allows the
    // later (post-network) play() call on the same element.
    unlockAudio();

    document.getElementById('typing-phase').classList.add('hidden');
    document.getElementById('review-phase').classList.remove('hidden');
    document.getElementById('vocab-word').classList.remove('hidden');
    document.getElementById('vocab-translation').classList.remove('hidden');

    // Render immediately; translation and audio fill in as they arrive.
    const card = currentData;
    card.translation = null;
    updateWordDisplay();
    window.scrollTo(0, 0);

    playAudio(card.text);
    try {
        const translationData = await api('/translate', {text: card.text});
        card.translation = decodeHtml(translationData.translated);
    } catch (error) {
        console.error('Error translating:', error);
        card.translation = '(translation failed)';
    }
    if (currentData === card) updateWordDisplay(); // ignore if user moved on
}

// Update word display in review phase
function updateWordDisplay() {
    // Update word navigation display
    const wordsHtml = currentData.words.map((word, idx) => {
        const classes = idx === currentWordIndex 
            ? 'word current px-2.5 py-1 rounded-lg font-bold bg-yellow-500 text-gray-900 cursor-pointer'
            : 'word px-2.5 py-1 rounded-lg font-medium bg-gray-600 text-gray-200 cursor-pointer hover:-translate-y-0.5 hover:bg-gray-500';
        return `<span class="${classes}" data-word-index="${idx}">${escapeHtml(word)}</span>`;
    }).join('');
    document.getElementById('sentence-words').innerHTML = wordsHtml;
    
    // Add click listeners to words
    document.querySelectorAll('#sentence-words .word').forEach(wordSpan => {
        wordSpan.addEventListener('click', () => {
            const idx = parseInt(wordSpan.dataset.wordIndex);
            currentWordIndex = idx;
            updateWordDisplay();
        });
    });
    
    // Update word details
    const details = currentData.detailed[currentWordIndex];
    let detailHtml = '<div class="space-y-2 leading-relaxed">';
    if (details && details.length > 0) {
        detailHtml += details.map(line => `<div>${escapeHtml(line)}</div>`).join('');
    } else {
        detailHtml += '<div>No dictionary entry found</div>';
    }
    detailHtml += '</div>';
    document.getElementById('word-detail').innerHTML = detailHtml;
    
    // Update sentence info
    document.getElementById('sentence-full').textContent = `Sentence: ${currentData.text}`;
    document.getElementById('sentence-translation').textContent = `Translation: ${currentData.translation || '...'}`;
    
    if (userInput.length > currentWordIndex) {
        document.getElementById('input-comparison').innerHTML = `
            <strong class="text-indigo-400">Your input:</strong> ${escapeHtml(userInput[currentWordIndex])}<br>
            <strong class="text-indigo-400">Hiragana:</strong> ${escapeHtml(currentData.hiragana[currentWordIndex])}<br>
            <strong class="text-indigo-400">Katakana:</strong> ${escapeHtml(currentData.katakana[currentWordIndex])}
        `;
    }
    
    // Ban status (check if currently banned)
    const word = currentData.words[currentWordIndex];
    
    // Vocab and card info
    document.getElementById('vocab-info').innerHTML = `
        <strong class="text-indigo-400">Vocab:</strong> ${escapeHtml(currentData.vocab.word)} (${escapeHtml(currentData.vocab.hira)}) - ${escapeHtml(currentData.vocab.translated)}
    `;
    document.getElementById('card-info').innerHTML = `
        <strong class="text-indigo-400">Card:</strong> Scheduled: ${currentData.card.scheduled_days} days | State: ${currentData.card.state} | Reps: ${currentData.card.reps}
    `;
}

// --- Audio ---------------------------------------------------------------
// One persistent element: iOS only lets an element play() after async work
// if that same element was first played during a user gesture.
const audioEl = new Audio();
audioEl.preload = 'auto';
let audioCache = { text: null, promise: null };

// ~50ms silent WAV used to unlock audio playback inside a user gesture.
const SILENT_WAV = (() => {
    const samples = 400, buf = new ArrayBuffer(44 + samples), v = new DataView(buf);
    const w = (o, str) => [...str].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
    w(0, 'RIFF'); v.setUint32(4, 36 + samples, true); w(8, 'WAVE'); w(12, 'fmt ');
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, 8000, true); v.setUint32(28, 8000, true); v.setUint16(32, 1, true);
    v.setUint16(34, 8, true); w(36, 'data'); v.setUint32(40, samples, true);
    for (let i = 0; i < samples; i++) v.setUint8(44 + i, 128);
    return 'data:audio/wav;base64,' + btoa(String.fromCharCode(...new Uint8Array(buf)));
})();

let audioUnlocked = false;
function unlockAudio() {
    if (audioUnlocked) return;
    audioUnlocked = true;
    audioEl.src = SILENT_WAV;
    audioEl.play().catch(() => { audioUnlocked = false; });
}

// Fetch TTS once per sentence; reused by auto-play and replay.
function prefetchAudio(text) {
    if (audioCache.text !== text) {
        const promise = api('/audio', {text}).then(d => `data:audio/mp3;base64,${d.audio}`);
        promise.catch(() => { if (audioCache.promise === promise) audioCache = { text: null, promise: null }; });
        audioCache = { text, promise };
    }
    return audioCache.promise;
}

async function playAudio(text) {
    const btn = document.getElementById('replay-audio');
    btn.disabled = true;
    btn.classList.add('opacity-50');
    try {
        const src = await prefetchAudio(text);
        if (currentData && currentData.text !== text) return; // moved on
        audioEl.pause();
        audioEl.src = src;
        audioEl.currentTime = 0;
        await audioEl.play();
    } catch (error) {
        console.error('Error playing audio:', error);
    } finally {
        btn.disabled = false;
        btn.classList.remove('opacity-50');
    }
}

// Ban word
async function banWord(word) {
    try {
        const data = await api('/ban-word', {word});
        
        document.getElementById('ban-status').textContent = `Banned: ${data.banned ? 'Yes' : 'No'}`;
    } catch (error) {
        console.error('Error banning word:', error);
    }
}

// Submit review
// Guards against double taps on mobile: a second tap would otherwise rate the
// same card twice and load a second card that replaces the first.
let reviewInFlight = false;

function setReviewControlsEnabled(enabled) {
    document.querySelectorAll('.rating-btn, #skip-review, #skip-typing').forEach(btn => {
        btn.disabled = !enabled;
        btn.classList.toggle('opacity-50', !enabled);
    });
}

async function submitReview(rating) {
    if (reviewInFlight || loadNextPromise || !currentData) return;
    reviewInFlight = true;
    setReviewControlsEnabled(false);
    showLoading(true);
    try {
        await api('/review', {
            rating,
            card: currentData.card_dict,
            vocab_id: currentData.vocab.id
        });
        await loadNext();
    } catch (error) {
        console.error('Error submitting review:', error);
        alert('Error submitting review');
    } finally {
        reviewInFlight = false;
        setReviewControlsEnabled(!loadNextPromise);
        showLoading(false);
    }
}

// Show/hide loading indicator
function showLoading(show) {
    document.getElementById('loading').classList.toggle('hidden', !show);
}

// Escape HTML
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// Decode HTML entities
function decodeHtml(html) {
    const txt = document.createElement('textarea');
    txt.innerHTML = html;
    return txt.value;
}

// Start the app
// Don't auto-init - wait for auth
// init();
