import sqlite3
import pandas as pd
import re
from flask import Flask, render_template, request, redirect, url_for, jsonify, session, g, flash
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
from werkzeug.security import generate_password_hash, check_password_hash
from googleapiclient.discovery import build
from deep_translator import GoogleTranslator
from concurrent.futures import ThreadPoolExecutor, as_completed

app = Flask(__name__)
app.secret_key = "sentimentai_secret_2024"
DB_PATH = "database.db"
analyzer = SentimentIntensityAnalyzer()

YOUTUBE_API_KEY = "AIzaSyDUfc3Mb5TJQic5A79lwwH8VdvewNfYQcY"

# ============================================================
# BEFORE REQUEST
# ============================================================

@app.before_request
def before_request():
    g.user_id   = session.get('user_id', None)
    g.user_name = session.get('user_name', None)

# ============================================================
# DB HELPERS
# ============================================================

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    db.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, email TEXT UNIQUE, password TEXT
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        text TEXT NOT NULL, sentiment TEXT NOT NULL,
        confidence REAL DEFAULT 0, source TEXT DEFAULT 'manual',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        video_url TEXT NOT NULL,
        video_id TEXT,
        video_title TEXT,
        channel_name TEXT,
        thumbnail TEXT,
        view_count INTEGER DEFAULT 0,
        like_count INTEGER DEFAULT 0,
        total_on_video INTEGER DEFAULT 0,
        positive INTEGER DEFAULT 0,
        negative INTEGER DEFAULT 0,
        neutral INTEGER DEFAULT 0,
        total_analyzed INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )''')
    db.commit()

# ============================================================
# SENTIMENT — accurate, negation-aware
# ============================================================

NEGATION_WORDS = {
    "not","never","no","cannot","can't","won't","don't",
    "doesn't","didn't","isn't","wasn't","hardly","barely",
    "nothing","neither","nor","without"
}

def safe_translate(text):
    try:
        ascii_ratio = sum(c.isascii() for c in text) / max(len(text), 1)
        if ascii_ratio > 0.85:
            return text
        result = GoogleTranslator(source='auto', target='en').translate(text)
        return result if result else text
    except Exception:
        return text

def analyze_sentiment(text):
    """
    Accurate sentiment: VADER + negation fix.
    Neutral = truly mixed/borderline only.
    Raw pos/neg scores used to prevent over-classifying as neutral.
    """
    if not text or not text.strip():
        return 'Neutral', 50

    translated = safe_translate(text)
    clean      = re.sub(r'\s+', ' ', translated.lower().strip())
    scores     = analyzer.polarity_scores(clean)
    compound   = scores['compound']
    pos_raw    = scores['pos']
    neg_raw    = scores['neg']

    # Negation adjustment
    words = clean.split()
    for i, w in enumerate(words):
        if w in NEGATION_WORDS and i + 1 < len(words):
            nw = analyzer.polarity_scores(words[i + 1])['compound']
            if nw > 0.3:
                compound -= 0.4        # "not good" → negative
            elif nw < -0.3:
                compound += 0.35       # "not bad"  → positive
    compound = max(-1.0, min(1.0, compound))

    # Classify
    if compound >= 0.08:
        return 'Positive', round(min(compound * 100, 99), 1)
    elif compound <= -0.08:
        return 'Negative', round(min(abs(compound) * 100, 99), 1)
    else:
        # In the borderline zone — check raw scores to avoid wrong neutral
        if pos_raw > 0.25 and pos_raw > neg_raw * 1.4:
            return 'Positive', round(pos_raw * 75, 1)
        if neg_raw > 0.25 and neg_raw > pos_raw * 1.4:
            return 'Negative', round(neg_raw * 75, 1)
        return 'Neutral', round((1 - abs(compound)) * 65 + 25, 1)

def process_comment(item):
    try:
        snippet = item['snippet']['topLevelComment']['snippet']
        text    = snippet.get('textDisplay', '').strip()
        author  = snippet.get('authorDisplayName', 'Unknown')
        likes   = snippet.get('likeCount', 0)
        if not text:
            return None
        sentiment, confidence = analyze_sentiment(text)
        return {'text': text, 'sentiment': sentiment,
                'confidence': confidence, 'author': author, 'likes': likes}
    except Exception:
        return None

# ============================================================
# UTILS
# ============================================================

def get_video_id(url):
    patterns = [
        r'(?:v=|\/)([0-9A-Za-z_-]{11}).*',
        r'(?:embed\/)([0-9A-Za-z_-]{11})',
        r'(?:youtu\.be\/)([0-9A-Za-z_-]{11})',
        r'(?:shorts\/)([0-9A-Za-z_-]{11})',
    ]
    for p in patterns:
        m = re.search(p, url)
        if m: return m.group(1)
    return None

def is_valid_name(name):
    return re.match(r'^[A-Za-z ]+$', name)

def is_strong_password(pw):
    return re.match(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&]).{8,}$', pw)

def get_summary_data():
    db = get_db()
    try:
        df = pd.read_sql("SELECT sentiment FROM comments", db)
        total = len(df)
        if total == 0:
            return {"total": 0, "positive": 0, "negative": 0, "neutral": 0}
        return {
            "total":    total,
            "positive": int(len(df[df['sentiment'] == 'Positive'])),
            "negative": int(len(df[df['sentiment'] == 'Negative'])),
            "neutral":  int(len(df[df['sentiment'] == 'Neutral']))
        }
    except Exception:
        return {"total": 0, "positive": 0, "negative": 0, "neutral": 0}

def migrate_activity_table(db):
    """Add new columns to old databases safely."""
    for col, col_type in [
        ('channel_name',   'TEXT'),
        ('thumbnail',      'TEXT'),
        ('view_count',     'INTEGER DEFAULT 0'),
        ('like_count',     'INTEGER DEFAULT 0'),
        ('total_on_video', 'INTEGER DEFAULT 0'),
    ]:
        try:
            db.execute(f"ALTER TABLE activity ADD COLUMN {col} {col_type}")
            db.commit()
        except Exception:
            pass

# ============================================================
# ROUTES
# ============================================================

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    error = None
    if request.method == "POST":
        name     = request.form.get("name", "").strip()
        email    = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not is_valid_name(name):
            error = "Name should contain only alphabets"
        elif not is_strong_password(password):
            error = "Password must have uppercase, lowercase, number & special character (@$!%*?&)"
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (name, email, password) VALUES (?, ?, ?)",
                           (name, email, generate_password_hash(password)))
                db.commit()
                flash("Account created successfully! Please login.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                error = "This email is already registered. Please login."
    return render_template("register.html", error=error)

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        email    = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        db   = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user['password'], password):
            session['user_id']   = user['id']
            session['user_name'] = user['name']
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("dashboard"))
        else:
            error = "Invalid email or password. Please try again."
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully!", "success")
    return redirect(url_for("home"))

@app.route("/dashboard")
def dashboard():
    if 'user_id' not in session:
        flash("Please login to access dashboard.", "error")
        return redirect(url_for("login"))
    return render_template("dashboard.html", **get_summary_data())

# ── MY ACTIVITY ───────────────────────────────────────────────
@app.route("/my-activity")
def my_activity():
    if 'user_id' not in session:
        flash("Please login to view your activity.", "error")
        return redirect(url_for("login"))

    db = get_db()
    migrate_activity_table(db)

    activities = db.execute(
        "SELECT * FROM activity WHERE user_id = ? ORDER BY created_at DESC",
        (session['user_id'],)
    ).fetchall()

    activities_list = []
    for a in activities:
        total = a['total_analyzed'] or 0
        pos   = a['positive'] or 0
        neg   = a['negative'] or 0
        neu   = a['neutral']  or 0
        pos_pct = round((pos / total) * 100) if total else 0
        neg_pct = round((neg / total) * 100) if total else 0
        neu_pct = 100 - pos_pct - neg_pct
        if neu_pct < 0: neu_pct = 0

        activities_list.append({
            'id':             a['id'],
            'video_url':      a['video_url'],
            'video_id':       a['video_id'] or '',
            'video_title':    a['video_title'] or 'Video Analysis',
            'channel_name':   a['channel_name'] or '',
            'thumbnail':      a['thumbnail'] or '',
            'view_count':     a['view_count'] or 0,
            'like_count':     a['like_count'] or 0,
            'total_on_video': a['total_on_video'] or 0,
            'positive':       pos,
            'negative':       neg,
            'neutral':        neu,
            'total':          total,
            'pos_pct':        pos_pct,
            'neg_pct':        neg_pct,
            'neu_pct':        neu_pct,
            'date':           a['created_at']
        })

    # ⚠️ FILE MUST BE SAVED AS: templates/my_activity.html  (underscore not dash)
    return render_template("my_activity.html", activities=activities_list)

# ── ANALYZE VIDEO ─────────────────────────────────────────────
@app.route("/analyze_video", methods=["POST"])
def analyze_video():
    if 'user_id' not in session:
        return jsonify({"error": "Please login first"}), 401

    data      = request.json
    video_url = data.get("video_url", "").strip()
    video_id  = get_video_id(video_url)
    user_id   = session['user_id']

    if not video_id:
        return jsonify({"error": "Invalid YouTube URL"}), 400

    try:
        youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY)

        # Video metadata
        v_resp = youtube.videos().list(part="snippet,statistics", id=video_id).execute()
        items  = v_resp.get('items')
        if not items:
            return jsonify({"error": "Video not found or is private"}), 404

        vd           = items[0]
        snippet_data = vd['snippet']
        stats        = vd.get('statistics', {})
        video_title  = snippet_data.get('title', 'Unknown Title')
        channel_name = snippet_data.get('channelTitle', 'Unknown Channel')
        thumbs       = snippet_data.get('thumbnails', {})
        thumbnail    = (thumbs.get('high') or thumbs.get('medium') or thumbs.get('default') or {}).get('url', '')
        view_count     = int(stats.get('viewCount',    0) or 0)
        like_count     = int(stats.get('likeCount',    0) or 0)
        total_on_video = int(stats.get('commentCount', 0) or 0)

        # ── Fetch ALL comments via pagination (up to 500 for accurate stats) ──
        all_items  = []
        page_token = None
        MAX_PAGES  = 5   # 5 × 100 = 500 comments max

        for _ in range(MAX_PAGES):
            kwargs = dict(
                part="snippet",
                videoId=video_id,
                maxResults=100,
                order="relevance",
                textFormat="plainText"
            )
            if page_token:
                kwargs['pageToken'] = page_token
            try:
                c_resp     = youtube.commentThreads().list(**kwargs).execute()
                page_items = c_resp.get('items') or []
                all_items.extend(page_items)
                page_token = c_resp.get('nextPageToken')
                if not page_token:
                    break
            except Exception:
                break

        if not all_items:
            return jsonify({"error": "No comments found (comments may be disabled on this video)."}), 200

        # ── Parallel sentiment on ALL comments ──
        processed = []
        with ThreadPoolExecutor(max_workers=12) as executor:
            futures = {executor.submit(process_comment, item): item for item in all_items}
            for future in as_completed(futures):
                result = future.result()
                if result:
                    processed.append(result)

        # ── Accurate counts from ALL comments ──
        p_count   = sum(1 for c in processed if c['sentiment'] == 'Positive')
        n_count   = sum(1 for c in processed if c['sentiment'] == 'Negative')
        neu_count = sum(1 for c in processed if c['sentiment'] == 'Neutral')
        total_fetched = p_count + n_count + neu_count

        # ── Top 50 for display (by likes) ──
        sorted_all = sorted(processed, key=lambda x: x['likes'], reverse=True)
        display_50 = sorted_all[:50]

        # ── Save to DB ──
        db = get_db()
        migrate_activity_table(db)
        db.execute(
            """INSERT INTO activity
               (user_id, video_url, video_id, video_title, channel_name, thumbnail,
                view_count, like_count, total_on_video,
                positive, negative, neutral, total_analyzed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, video_url, video_id, video_title, channel_name, thumbnail,
             view_count, like_count, total_on_video,
             p_count, n_count, neu_count, total_fetched)
        )
        db.commit()

        return jsonify({
            "positive":       p_count,
            "negative":       n_count,
            "neutral":        neu_count,
            "total_scanned":  total_fetched,      # ALL comments scanned
            "video_title":    video_title,
            "video_url":      video_url,
            "thumbnail":      thumbnail,
            "channel_name":   channel_name,
            "view_count":     view_count,
            "like_count":     like_count,
            "total_on_video": total_on_video,
            "results":        display_50           # top 50 shown in UI
        })

    except Exception as e:
        return jsonify({"error": str(e)})

@app.route("/about")
def about():
    return render_template("about.html")

@app.route("/forgot")
def forgot():
    return render_template("forgot.html")

# ============================================================

if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(debug=True)