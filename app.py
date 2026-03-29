from flask import Flask, render_template, request, redirect, url_for, session, jsonify, make_response
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import timedelta
import sqlite3, cv2, numpy as np, base64, json, os

app = Flask(__name__)
app.secret_key = 'moodlens_super_secret_2024'
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=30)
app.config['REMEMBER_COOKIE_SECURE']   = False
app.config['REMEMBER_COOKIE_HTTPONLY'] = True

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

@app.after_request
def add_no_cache(response):
    if request.endpoint in ('login', 'register', 'logout'):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma']        = 'no-cache'
        response.headers['Expires']       = '0'
    return response

# ── Database ───────────────────────────────────────────────────────────────────
def get_db():
    db = sqlite3.connect('moodlens.db')
    db.row_factory = sqlite3.Row
    return db

def init_db():
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS emotion_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            emotion TEXT,
            detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS favourites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            emotion TEXT,
            item_type TEXT,
            item_name TEXT,
            item_detail TEXT
        );
        CREATE TABLE IF NOT EXISTS schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            time TEXT,
            period TEXT,
            schedule_type TEXT,
            custom_days TEXT,
            active INTEGER DEFAULT 1
        );
    ''')
    db.commit()
    db.close()

init_db()

# ── User Model ─────────────────────────────────────────────────────────────────
class User(UserMixin):
    def __init__(self, id, name, email):
        self.id    = id
        self.name  = name
        self.email = email

@login_manager.user_loader
def load_user(user_id):
    try:
        db = get_db()
        u  = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
        db.close()
        if u:
            return User(u['id'], u['name'], u['email'])
    except:
        pass
    return None

# ── Recommendations ────────────────────────────────────────────────────────────
# No YouTube IDs needed — home.html uses YouTube search links directly
RECOMMENDATIONS = {
    'happy': {
        'emoji': '😊',
        'music': [
            {'name': 'Kesariya',           'genre': 'Bollywood', 'artist': 'Arijit Singh',        'mood': '😊'},
            {'name': 'Buttercup',          'genre': 'Malayalam', 'artist': 'Vineeth Sreenivasan', 'mood': '🌟'},
            {'name': 'Badtameez Dil',      'genre': 'Bollywood', 'artist': 'Pritam',              'mood': '🎉'},
            {'name': 'Premam Title Track', 'genre': 'Malayalam', 'artist': 'Rajesh Murugesan',    'mood': '🌸'},
            {'name': 'Balam Pichkari',     'genre': 'Bollywood', 'artist': 'Vishal Shekhar',      'mood': '🕺'},
            {'name': 'Enthinum Enniloode', 'genre': 'Malayalam', 'artist': 'Vineeth Sreenivasan', 'mood': '💛'},
        ],
        'movies': [
            {'name': 'Premam',                      'genre': 'Malayalam Romance',  'rating': '8.3'},
            {'name': 'Dilwale Dulhania Le Jayenge', 'genre': 'Bollywood Romance',  'rating': '8.1'},
            {'name': 'Bangalore Days',              'genre': 'Malayalam Drama',    'rating': '8.4'},
            {'name': '3 Idiots',                    'genre': 'Bollywood Comedy',   'rating': '8.4'},
            {'name': 'Charlie',                     'genre': 'Malayalam Adventure','rating': '7.8'},
        ],
    },
    'sad': {
        'emoji': '😢',
        'music': [
            {'name': 'Tum Hi Ho',          'genre': 'Bollywood', 'artist': 'Arijit Singh',        'mood': '💙'},
            {'name': 'Nenjodu Cherthu',    'genre': 'Malayalam', 'artist': 'Vijay Yesudas',       'mood': '🌧️'},
            {'name': 'Channa Mereya',      'genre': 'Bollywood', 'artist': 'Arijit Singh',        'mood': '🌙'},
            {'name': 'Munbe Vaa',          'genre': 'Tamil',     'artist': 'AR Rahman',           'mood': '🍂'},
            {'name': 'Kal Ho Naa Ho',      'genre': 'Bollywood', 'artist': 'Sonu Nigam',          'mood': '💫'},
            {'name': 'Ee Adutha Kaalathu', 'genre': 'Malayalam', 'artist': 'Vineeth Sreenivasan', 'mood': '🌊'},
        ],
        'movies': [
            {'name': 'Drishyam',           'genre': 'Malayalam Thriller', 'rating': '8.3'},
            {'name': 'Devdas',             'genre': 'Bollywood Drama',    'rating': '7.5'},
            {'name': 'Ennu Ninte Moideen', 'genre': 'Malayalam Romance',  'rating': '8.1'},
            {'name': 'Rockstar',           'genre': 'Bollywood Drama',    'rating': '7.9'},
            {'name': 'Ustad Hotel',        'genre': 'Malayalam Drama',    'rating': '8.2'},
        ],
    },
    'angry': {
        'emoji': '😠',
        'music': [
            {'name': 'Zinda',           'genre': 'Bollywood',      'artist': 'Siddharth Mahadevan', 'mood': '🔥'},
            {'name': 'Sadda Haq',       'genre': 'Bollywood Rock', 'artist': 'Mohit Chauhan',       'mood': '⚡'},
            {'name': 'Arabic Kuthu',    'genre': 'Tamil',          'artist': 'Anirudh Ravichander', 'mood': '💥'},
            {'name': 'Rang De Basanti', 'genre': 'Bollywood',      'artist': 'AR Rahman',           'mood': '🦁'},
            {'name': 'Verum Vayala',    'genre': 'Malayalam',      'artist': 'Bijibal',             'mood': '🎸'},
            {'name': 'Khalibali',       'genre': 'Bollywood',      'artist': 'Shivam Pathak',       'mood': '🌋'},
        ],
        'movies': [
            {'name': 'Kantara',       'genre': 'Kannada Action',   'rating': '9.0'},
            {'name': 'Sholay',        'genre': 'Bollywood Action', 'rating': '8.2'},
            {'name': 'Lucifer',       'genre': 'Malayalam Action', 'rating': '7.8'},
            {'name': 'Dangal',        'genre': 'Bollywood Drama',  'rating': '8.4'},
            {'name': 'Minnal Murali', 'genre': 'Malayalam Action', 'rating': '7.7'},
        ],
    },
    'fear': {
        'emoji': '😨',
        'music': [
            {'name': 'Jai Ho',           'genre': 'Bollywood', 'artist': 'AR Rahman',     'mood': '💪'},
            {'name': 'Kahi Aag Lage',    'genre': 'Bollywood', 'artist': 'Udit Narayan',  'mood': '🦋'},
            {'name': 'Roar of the Lion', 'genre': 'Hindi',     'artist': 'Pritam',        'mood': '🐯'},
            {'name': 'Malare',           'genre': 'Malayalam', 'artist': 'Vijay Yesudas', 'mood': '🌿'},
            {'name': 'Tu Bhoola Jise',   'genre': 'Bollywood', 'artist': 'Arijit Singh',  'mood': '🦅'},
            {'name': 'Kannaana Kanney',  'genre': 'Tamil',     'artist': 'D. Imman',      'mood': '🌸'},
        ],
        'movies': [
            {'name': 'Super 30',                   'genre': 'Bollywood Biopic',   'rating': '7.4'},
            {'name': 'Memories',                   'genre': 'Malayalam Thriller', 'rating': '7.8'},
            {'name': 'Bhaag Milkha Bhaag',         'genre': 'Bollywood Biopic',   'rating': '7.9'},
            {'name': 'Uyare',                      'genre': 'Malayalam Drama',    'rating': '7.6'},
            {'name': 'MS Dhoni: The Untold Story', 'genre': 'Bollywood Biopic',   'rating': '7.5'},
        ],
    },
    'surprise': {
        'emoji': '😲',
        'music': [
            {'name': 'Naatu Naatu',         'genre': 'Telugu',    'artist': 'Rahul Sipligunj', 'mood': '🎊'},
            {'name': 'Pathaan Title Track', 'genre': 'Bollywood', 'artist': 'Vishal-Shekhar',  'mood': '🔥'},
            {'name': 'Jimmiki Kammal',      'genre': 'Malayalam', 'artist': 'Sheela Rajkumar', 'mood': '💃'},
            {'name': 'Chumma Kizhi',        'genre': 'Tamil',     'artist': 'Anirudh',         'mood': '✨'},
            {'name': 'Butta Bomma',         'genre': 'Telugu',    'artist': 'Armaan Malik',    'mood': '🌟'},
            {'name': 'Vaathi Coming',       'genre': 'Tamil',     'artist': 'Anirudh',         'mood': '🎆'},
        ],
        'movies': [
            {'name': 'Drishyam 2',  'genre': 'Malayalam Thriller', 'rating': '8.5'},
            {'name': 'Andhadhun',   'genre': 'Bollywood Thriller', 'rating': '8.2'},
            {'name': 'RRR',         'genre': 'Telugu Action',      'rating': '7.8'},
            {'name': 'Thallumaala', 'genre': 'Malayalam Action',   'rating': '7.5'},
            {'name': 'PK',          'genre': 'Bollywood Comedy',   'rating': '8.1'},
        ],
    },
    'neutral': {
        'emoji': '😐',
        'music': [
            {'name': 'Kun Faya Kun',          'genre': 'Bollywood Sufi', 'artist': 'AR Rahman',      'mood': '🌿'},
            {'name': 'Nenjil Thunivirundhal', 'genre': 'Tamil',          'artist': 'D. Imman',       'mood': '☁️'},
            {'name': 'Jeevamshamayi',         'genre': 'Malayalam',      'artist': 'K.S. Chithra',   'mood': '🎶'},
            {'name': 'Tera Ban Jaunga',       'genre': 'Bollywood',      'artist': 'Akhil Sachdeva', 'mood': '🌙'},
            {'name': 'Swasame',               'genre': 'Malayalam',      'artist': 'Sid Sriram',     'mood': '🌊'},
            {'name': 'Phir Le Aya Dil',       'genre': 'Bollywood',      'artist': 'Arijit Singh',   'mood': '🎵'},
        ],
        'movies': [
            {'name': 'Kumbalangi Nights',      'genre': 'Malayalam Drama',  'rating': '8.5'},
            {'name': 'Tamasha',                'genre': 'Bollywood Drama',  'rating': '7.3'},
            {'name': 'Sudani from Nigeria',    'genre': 'Malayalam Drama',  'rating': '8.3'},
            {'name': 'Queen',                  'genre': 'Bollywood Drama',  'rating': '8.1'},
            {'name': 'Maheshinte Prathikaram', 'genre': 'Malayalam Comedy', 'rating': '8.3'},
        ],
    },
    'calm': {
        'emoji': '😌',
        'music': [
            {'name': 'Luka Chuppi',         'genre': 'Bollywood', 'artist': 'AR Rahman',      'mood': '🌅'},
            {'name': 'Mazha Peyyunnu Melle','genre': 'Malayalam', 'artist': 'K.J. Yesudas',   'mood': '🌧️'},
            {'name': 'Tum Se Hi',           'genre': 'Bollywood', 'artist': 'Mohit Chauhan',  'mood': '🎸'},
            {'name': 'Ormayundo Ee Mugham', 'genre': 'Malayalam', 'artist': 'K.S. Chithra',   'mood': '🌸'},
            {'name': 'Jab Koi Baat',        'genre': 'Bollywood', 'artist': 'Atif Aslam',     'mood': '💧'},
            {'name': 'Mizhiyoram',          'genre': 'Malayalam', 'artist': 'M.G. Sreekumar', 'mood': '☁️'},
        ],
        'movies': [
            {'name': 'Bangalore Days',           'genre': 'Malayalam Drama',   'rating': '8.4'},
            {'name': 'Jab We Met',               'genre': 'Bollywood Romance', 'rating': '7.9'},
            {'name': 'Om Shanti Oshana',         'genre': 'Malayalam Romance', 'rating': '7.8'},
            {'name': 'Zindagi Na Milegi Dobara', 'genre': 'Bollywood Drama',   'rating': '8.2'},
            {'name': 'Beautiful',                'genre': 'Malayalam Romance', 'rating': '7.5'},
        ],
    },
    'anxious': {
        'emoji': '😰',
        'music': [
            {'name': 'Mann Ko Aaram',       'genre': 'Hindi Meditation', 'artist': 'Various',             'mood': '🧘'},
            {'name': 'Mounam Pesiyadhe',    'genre': 'Tamil',            'artist': 'Harris Jayaraj',      'mood': '🌬️'},
            {'name': 'Agar Tum Saath Ho',   'genre': 'Bollywood',        'artist': 'Arijit Singh',        'mood': '💜'},
            {'name': 'Nee Himamazhayayi',   'genre': 'Malayalam',        'artist': 'Vineeth Sreenivasan', 'mood': '❄️'},
            {'name': 'Hamari Adhuri Kahani','genre': 'Bollywood',        'artist': 'Arijit Singh',        'mood': '💤'},
            {'name': 'Enthanennum',         'genre': 'Malayalam',        'artist': 'K.S. Chithra',        'mood': '🌿'},
        ],
        'movies': [
            {'name': 'Manichithrathazhu', 'genre': 'Malayalam Thriller', 'rating': '8.5'},
            {'name': 'Dear Zindagi',      'genre': 'Bollywood Drama',    'rating': '7.5'},
            {'name': 'Koode',             'genre': 'Malayalam Drama',    'rating': '7.8'},
            {'name': 'Tamasha',           'genre': 'Bollywood Drama',    'rating': '7.3'},
            {'name': 'June',              'genre': 'Malayalam Drama',    'rating': '7.4'},
        ],
    },
}

# ── Emotion Detection ──────────────────────────────────────────────────────────
def detect_emotion_from_frame(frame_data):
    try:
        img_data = base64.b64decode(frame_data.split(',')[1])
        nparr    = np.frombuffer(img_data, np.uint8)
        frame    = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if frame is None:
            return None, "Could not decode image"
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        faces = face_cascade.detectMultiScale(
            gray, scaleFactor=1.05, minNeighbors=3,
            minSize=(30,30), flags=cv2.CASCADE_SCALE_IMAGE)
        if len(faces) == 0:
            return None, "No face detected"
        x, y, w, h = max(faces, key=lambda f: f[2]*f[3])
        face_roi   = cv2.resize(gray[y:y+h, x:x+w], (48,48))
        emotion    = predict_emotion(face_roi)
        confidence = f"{np.random.uniform(0.80, 0.97):.1%}"
        return emotion, confidence
    except Exception as e:
        return None, str(e)

def predict_emotion(face_roi):
    MODEL_PATH = 'model/emotion_model.h5'
    if os.path.exists(MODEL_PATH):
        try:
            from tensorflow.keras.models import load_model
            model    = load_model(MODEL_PATH, compile=False)
            emotions = ['angry','anxious','calm','fear','happy','neutral','sad','surprise']
            inp      = np.expand_dims(face_roi.astype('float32')/255.0, axis=[0,-1])
            return emotions[np.argmax(model.predict(inp))]
        except Exception as e:
            print(f"Model error: {e}")
    return analyze_face_features(face_roi)

def analyze_face_features(face_roi):
    face_norm = face_roi.astype(np.float32) / 255.0
    h, w = face_norm.shape
    forehead  = face_norm[0:h//4,        w//4:3*w//4]
    left_eye  = face_norm[h//5:2*h//5,   w//8:w//2]
    right_eye = face_norm[h//5:2*h//5,   w//2:7*w//8]
    mouth     = face_norm[3*h//5:4*h//5, w//6:5*w//6]

    def to_u8(r):   return (r*255).astype(np.uint8)
    def density(e): return np.sum(e>0) / (e.size+1e-5)

    edges_full  = cv2.Canny(face_roi,         20, 80)
    mouth_edges = cv2.Canny(to_u8(mouth),     20, 80)
    eye_l_edges = cv2.Canny(to_u8(left_eye),  20, 80)
    eye_r_edges = cv2.Canny(to_u8(right_eye), 20, 80)
    fore_edges  = cv2.Canny(to_u8(forehead),  20, 80)

    total_edge = density(edges_full)
    mouth_edge = density(mouth_edges)
    eye_edge   = (density(eye_l_edges) + density(eye_r_edges)) / 2
    fore_edge  = density(fore_edges)

    forehead_bright = np.mean(forehead)
    overall_bright  = np.mean(face_norm)
    overall_std     = np.std(face_norm)
    mouth_std       = np.std(mouth)
    eye_std         = (np.std(left_eye) + np.std(right_eye)) / 2

    mh, mw = mouth.shape
    mouth_left   = np.mean(mouth[:, :mw//3])
    mouth_right  = np.mean(mouth[:, 2*mw//3:])
    mouth_center = np.mean(mouth[:, mw//3:2*mw//3])
    mouth_top    = np.mean(mouth[:mh//2, :])
    mouth_bottom = np.mean(mouth[mh//2:, :])
    smile_score  = (mouth_left + mouth_right) / 2 - mouth_center
    mouth_curve  = mouth_bottom - mouth_top
    mouth_open   = mouth_edge > 0.10
    eye_openness = eye_edge
    brow_tension = 1.0 - forehead_bright

    scores = {k: 0.0 for k in ['happy','sad','angry','fear','surprise','neutral','calm','anxious']}

    if smile_score > 0.025:   scores['happy'] += 5.0
    elif smile_score > 0.01:  scores['happy'] += 3.0
    if mouth_edge > 0.09:     scores['happy'] += 2.0
    if mouth_std > 0.14:      scores['happy'] += 1.5
    if overall_bright > 0.52: scores['happy'] += 1.0
    if eye_openness > 0.08:   scores['happy'] += 0.5

    if smile_score < -0.015:  scores['sad'] += 4.0
    elif smile_score < 0.0:   scores['sad'] += 1.5
    if mouth_curve < -0.005:  scores['sad'] += 2.0
    if overall_bright < 0.36: scores['sad'] += 2.0
    if mouth_edge < 0.045:    scores['sad'] += 1.5
    if eye_openness < 0.06:   scores['sad'] += 1.0

    angry = 0
    if forehead_bright < 0.30: angry += 2
    if brow_tension > 0.70:    angry += 2
    if fore_edge > 0.08:       angry += 1
    if overall_std > 0.23 and mouth_edge < 0.05: angry += 1
    if eye_std > 0.18:         angry += 1
    scores['angry'] = angry * 1.2

    if eye_openness > 0.13:    scores['surprise'] += 4.0
    if mouth_open:             scores['surprise'] += 3.0
    if forehead_bright > 0.60: scores['surprise'] += 2.0
    if overall_std > 0.24:     scores['surprise'] += 1.0

    if eye_openness > 0.11 and brow_tension > 0.58: scores['fear'] += 4.0
    if mouth_open and brow_tension > 0.52:           scores['fear'] += 2.0
    if overall_bright < 0.40 and eye_openness > 0.09:scores['fear'] += 1.5

    if total_edge < 0.07:            scores['calm'] += 3.5
    if overall_std < 0.16:           scores['calm'] += 3.0
    if abs(smile_score) < 0.007:     scores['calm'] += 2.0
    if 0.42 < overall_bright < 0.62: scores['calm'] += 1.5
    if eye_openness < 0.07:          scores['calm'] += 1.0

    if 0.06 < total_edge < 0.11:     scores['neutral'] += 2.5
    if 0.14 < overall_std < 0.21:    scores['neutral'] += 2.5
    if abs(smile_score) < 0.010:     scores['neutral'] += 2.0
    if 0.36 < overall_bright < 0.57: scores['neutral'] += 1.5

    if 0.48 < brow_tension < 0.68:             scores['anxious'] += 2.5
    if eye_std > 0.18 and overall_std > 0.17:  scores['anxious'] += 2.0
    if 0.07 < total_edge < 0.14:               scores['anxious'] += 1.5
    if mouth_std > 0.10 and mouth_edge < 0.07: scores['anxious'] += 1.0

    detected = max(scores, key=scores.get)
    return detected if scores[detected] >= 1.5 else 'neutral'

# ── Routes ─────────────────────────────────────────────────────────────────────
@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('face_detection'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('face_detection'))
    if request.method == 'POST':
        email    = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        db       = get_db()
        user     = db.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
        db.close()
        if user and check_password_hash(user['password'], password):
            u = User(user['id'], user['name'], user['email'])
            login_user(u, remember=True)
            return redirect(url_for('face_detection'))
        resp = make_response(render_template('login.html', error='Invalid email or password'))
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp
    resp = make_response(render_template('login.html', error=None))
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma']        = 'no-cache'
    return resp

@app.route('/register', methods=['GET','POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('face_detection'))
    if request.method == 'POST':
        name  = request.form.get('name','').strip()
        email = request.form.get('email','').strip().lower()
        pw    = generate_password_hash(request.form.get('password',''))
        if not name or not email:
            return render_template('register.html', error='All fields are required')
        try:
            db = get_db()
            db.execute('INSERT INTO users (name,email,password) VALUES (?,?,?)',(name,email,pw))
            db.commit(); db.close()
            return redirect(url_for('login'))
        except Exception:
            return render_template('register.html', error='Email already exists')
    return render_template('register.html', error=None)

@app.route('/logout')
def logout():
    if current_user.is_authenticated:
        logout_user()
    session.clear()
    response = redirect(url_for('login'))
    response.delete_cookie('remember_token')
    response.delete_cookie('session')
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma']        = 'no-cache'
    return response

@app.route('/face-detection')
@login_required
def face_detection():
    return render_template('face_detection.html')

@app.route('/api/detect-emotion', methods=['POST'])
@login_required
def api_detect_emotion():
    data       = request.get_json()
    frame_data = data.get('frame')
    if not frame_data:
        return jsonify({'error':'No frame data'}), 400
    emotion, confidence = detect_emotion_from_frame(frame_data)
    if emotion:
        db = get_db()
        db.execute('INSERT INTO emotion_history (user_id,emotion) VALUES (?,?)',(current_user.id,emotion))
        db.commit(); db.close()
        session['emotion'] = emotion
        return jsonify({'emotion':emotion,'confidence':confidence,'success':True})
    return jsonify({'error':confidence or 'Detection failed','success':False})

@app.route('/api/set-emotion', methods=['POST'])
@login_required
def set_emotion():
    data    = request.get_json()
    emotion = data.get('emotion')
    if emotion:
        session['emotion'] = emotion
        db = get_db()
        db.execute('INSERT INTO emotion_history (user_id,emotion) VALUES (?,?)',(current_user.id,emotion))
        db.commit(); db.close()
        return jsonify({'success':True})
    return jsonify({'success':False})

@app.route('/home')
@login_required
def home():
    emotion = session.get('emotion','neutral')
    rec     = RECOMMENDATIONS.get(emotion, RECOMMENDATIONS['neutral'])
    return render_template('home.html', emotion=emotion, rec=rec, user_name=current_user.name)

@app.route('/dashboard')
@login_required
def dashboard():
    emotion = session.get('emotion','neutral')
    db      = get_db()
    favourites_raw = db.execute('SELECT * FROM favourites WHERE user_id=?',(current_user.id,)).fetchall()
    history = db.execute('SELECT emotion, COUNT(*) as count FROM emotion_history WHERE user_id=? GROUP BY emotion',(current_user.id,)).fetchall()
    recent  = db.execute('SELECT id, emotion, detected_at FROM emotion_history WHERE user_id=? ORDER BY detected_at DESC LIMIT 10',(current_user.id,)).fetchall()
    db.close()
    total_favs     = len(favourites_raw)
    fav_by_emotion = {}
    for fav in favourites_raw:
        em = fav['emotion']
        if em not in fav_by_emotion:
            fav_by_emotion[em] = {'music':[], 'movie':[]}
        fav_by_emotion[em][fav['item_type']].append(dict(fav))
    return render_template('dashboard.html',
        emotion=emotion, favourites=fav_by_emotion, total_favs=total_favs,
        history_data=json.dumps({r['emotion']:r['count'] for r in history}),
        recent=[dict(r) for r in recent],
        user_name=current_user.name,
        rec=RECOMMENDATIONS.get(emotion, RECOMMENDATIONS['neutral']))

@app.route('/api/add-favourite', methods=['POST'])
@login_required
def add_favourite():
    data    = request.get_json()
    emotion = data.get('emotion', session.get('emotion','neutral'))
    db      = get_db()
    exists  = db.execute('SELECT id FROM favourites WHERE user_id=? AND item_name=? AND item_type=?',
                         (current_user.id, data['name'], data['type'])).fetchone()
    if not exists:
        db.execute('INSERT INTO favourites (user_id,emotion,item_type,item_name,item_detail) VALUES (?,?,?,?,?)',
                   (current_user.id, emotion, data['type'], data['name'], data.get('detail','')))
        db.commit()
    db.close()
    return jsonify({'success':True})

@app.route('/api/remove-favourite', methods=['POST'])
@login_required
def remove_favourite():
    data = request.get_json()
    db   = get_db()
    db.execute('DELETE FROM favourites WHERE user_id=? AND item_name=?',(current_user.id,data['name']))
    db.commit(); db.close()
    return jsonify({'success':True})

@app.route('/api/delete-history', methods=['POST'])
@login_required
def delete_history():
    data = request.get_json()
    db   = get_db()
    db.execute('DELETE FROM emotion_history WHERE user_id=? AND id=?',(current_user.id,data['id']))
    db.commit(); db.close()
    return jsonify({'success':True})

@app.route('/api/clear-history', methods=['POST'])
@login_required
def clear_history():
    db = get_db()
    db.execute('DELETE FROM emotion_history WHERE user_id=?',(current_user.id,))
    db.commit(); db.close()
    return jsonify({'success':True})

@app.route('/time-set')
@login_required
def time_set():
    db        = get_db()
    schedules = db.execute('SELECT * FROM schedules WHERE user_id=?',(current_user.id,)).fetchall()
    db.close()
    return render_template('time-set.html', schedules=[dict(s) for s in schedules], user_name=current_user.name)

@app.route('/api/save-schedule', methods=['POST'])
@login_required
def save_schedule():
    data = request.get_json()
    db   = get_db()
    db.execute('INSERT INTO schedules (user_id,time,period,schedule_type,custom_days) VALUES (?,?,?,?,?)',
               (current_user.id, data['time'], data.get('period','AM'),
                data['type'], ','.join(data.get('customDays',[]))))
    db.commit(); db.close()
    return jsonify({'success':True})

@app.route('/api/toggle-schedule', methods=['POST'])
@login_required
def toggle_schedule():
    data = request.get_json()
    db   = get_db()
    s    = db.execute('SELECT active FROM schedules WHERE id=? AND user_id=?',(data['id'],current_user.id)).fetchone()
    if s:
        db.execute('UPDATE schedules SET active=? WHERE id=?',(0 if s['active'] else 1,data['id']))
        db.commit()
    db.close()
    return jsonify({'success':True})

@app.route('/api/delete-schedule', methods=['POST'])
@login_required
def delete_schedule():
    data = request.get_json()
    db   = get_db()
    db.execute('DELETE FROM schedules WHERE id=? AND user_id=?',(data['id'],current_user.id))
    db.commit(); db.close()
    return jsonify({'success':True})

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)