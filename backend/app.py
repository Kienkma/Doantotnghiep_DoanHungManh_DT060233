import os
import re
import secrets
import sqlite3
import time
import traceback
from functools import wraps

from flask import (
    Flask,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
)
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from database import init_db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB = "database.db"


def load_secret():
    """Khoa bi mat: lay tu bien moi truong SECRET_KEY, neu khong co thi tao va luu vao secret.key."""
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = os.path.join(BASE_DIR, "secret.key")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__)
app.secret_key = load_secret()
serializer = URLSafeTimedSerializer(app.secret_key, salt="antifakecall-token")
TOKEN_MAX_AGE = 30 * 24 * 3600            # token app co hieu luc 30 ngay

UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024   # toi da 10 MB moi lan gui

init_db()

# Tai khoan Admin: dat mat khau bang bien moi truong ADMIN_PASSWORD
ADMIN_ACCOUNT = {
    "username": os.environ.get("ADMIN_USERNAME", "admin"),
    "password": os.environ.get("ADMIN_PASSWORD", "adminpassword123"),
}
if "ADMIN_PASSWORD" not in os.environ:
    print("[CANH BAO] Dang dung mat khau Admin mac dinh. Hay dat bien moi truong ADMIN_PASSWORD.")

# Khoa API cho Raspberry Pi (tuy chon). Neu dat PI_API_KEY thi Pi phai gui header X-Pi-Key.
PI_API_KEY = os.environ.get("PI_API_KEY", "")

ACTIVE_CALL_SESSIONS = {}
SESSION_TTL = 15 * 60                      # phien cuoc goi qua 15 phut bi xoa
FAILED_LOGINS = {}                         # (ip, username) -> danh sach thoi diem dang nhap sai
MAX_FAILED, FAIL_WINDOW = 5, 300
USERNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{3,32}$')
MIN_PASSWORD = 6


# ----------------- TIEN ICH -----------------
def normalize_phone(phone_str):
    """Chuan hoa SDT ve dinh dang chuan 0xxxxxxxxx"""
    if not phone_str:
        return ""
    clean = re.sub(r'[^0-9+]', '', phone_str.strip())
    if clean.startswith('+84'):
        clean = '0' + clean[3:]
    elif clean.startswith('84') and len(clean) > 9:
        clean = '0' + clean[2:]
    return clean


def safe_name(text):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', text)


def hash_password(password):
    return generate_password_hash(password)


def verify_password(stored, given):
    """Ho tro ca mat khau da bam va mat khau chu ro cu (se duoc nang cap khi dang nhap)."""
    if stored.startswith(("pbkdf2:", "scrypt:")):
        return check_password_hash(stored, given)
    return secrets.compare_digest(stored, given)


def purge_sessions():
    now = time.time()
    for u in [u for u, s in ACTIVE_CALL_SESSIONS.items() if now - s.get("ts", now) > SESSION_TTL]:
        ACTIVE_CALL_SESSIONS.pop(u, None)


def make_token(username):
    return serializer.dumps({"u": username})


def token_username():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        data = serializer.loads(header[7:].strip(), max_age=TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    return data.get("u")


def claimed_username():
    return (request.form.get('username') or request.args.get('username') or '').strip()


def error(message, code):
    return jsonify({"status": "error", "message": message}), code


def token_required(f):
    """API cua app: bat buoc co token, username lay tu token (neu client gui username phai khop)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = token_username()
        if not user:
            return error("Chua dang nhap hoac phien da het han!", 401)
        claimed = claimed_username()
        if claimed and claimed != user:
            return error("Khong co quyen voi tai khoan nay!", 403)
        g.username = user
        g.is_admin = False
        return f(*args, **kwargs)
    return wrapper


def admin_or_token(f):
    """Web admin (session) duoc thao tac moi tai khoan; app chi duoc thao tac tai khoan cua minh."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get('is_admin'):
            g.username = claimed_username()
            g.is_admin = True
            return f(*args, **kwargs)
        return token_required(f)(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get('is_admin'):
            return error("Can quyen quan tri!", 403)
        return f(*args, **kwargs)
    return wrapper


def pi_key_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if PI_API_KEY and request.headers.get("X-Pi-Key", "") != PI_API_KEY:
            return error("Sai khoa API cua thiet bi!", 401)
        return f(*args, **kwargs)
    return wrapper


# ----------------- ADMIN DASHBOARD & AUTH -----------------
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Trang dang nhap danh rieng cho Admin tren Web"""
    if request.method == 'POST':
        u = request.form.get('username', '').strip()
        p = request.form.get('password', '').strip()
        if secrets.compare_digest(u, ADMIN_ACCOUNT['username']) and secrets.compare_digest(p, ADMIN_ACCOUNT['password']):
            session['is_admin'] = True
            return redirect('/')
        return render_template('admin_login.html', error="Sai tai khoan hoac mat khau quan tri!")
    return render_template('admin_login.html')


@app.route('/admin/logout')
def admin_logout():
    session.clear()
    return redirect('/admin/login')


@app.route('/')
def index():
    """Trang Web Dashboard hien thi danh sach User, Nguoi than va Voice mau"""
    if not session.get('is_admin'):
        return redirect('/admin/login')
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('''
        SELECT users.id AS user_id, users.full_name, users.username, users.password,
               relatives.id AS relative_id, relatives.relative_name, relatives.relative_phone, relatives.audio_path
        FROM users
        LEFT JOIN relatives ON users.id = relatives.user_id
        ORDER BY users.id DESC
    ''')
    data = [dict(row) for row in cursor.fetchall()]
    conn.close()
    for row in data:                      # khong hien thi gia tri bam mat khau ra man hinh
        row['password'] = '********'
    return render_template('index.html', data=data)


# ----------------- CAP NHAT MAT KHAU & SDT -----------------
@app.route('/api/update_user_password', methods=['POST'])
@admin_or_token
def update_user_password():
    """Doi mat khau: app phai gui old_password; admin web duoc dat lai truc tiep."""
    username = g.username
    old_password = request.form.get('old_password', '').strip()
    new_password = request.form.get('new_password', '').strip()
    if not username or not new_password:
        return error("Thieu du lieu tai khoan hoac mat khau moi!", 400)
    if len(new_password) < MIN_PASSWORD:
        return error(f"Mat khau moi phai co it nhat {MIN_PASSWORD} ky tu!", 400)

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("SELECT password FROM users WHERE username = ?", (username,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return error(f"Khong tim thay tai khoan {username}!", 404)
    if not g.is_admin and not verify_password(row[0], old_password):
        conn.close()
        return error("Mat khau hien tai khong dung!", 403)
    cursor.execute("UPDATE users SET password = ? WHERE username = ?", (hash_password(new_password), username))
    conn.commit()
    conn.close()
    return jsonify({"status": "success", "message": "Da cap nhat mat khau thanh cong!"})


@app.route('/api/update_relative_phone', methods=['POST'])
@admin_or_token
def update_relative_phone():
    """Chinh sua SDT nguoi than va cap nhat ten file ghi am tuong ung"""
    username = g.username
    old_phone = normalize_phone(request.form.get('old_phone', '').strip())
    new_phone = normalize_phone(request.form.get('new_phone', '').strip())
    if not username or not old_phone or not new_phone:
        return error("Thieu du lieu cap nhat!", 400)

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
    user = cursor.fetchone()
    if not user:
        conn.close()
        return error(f"User {username} khong ton tai!", 404)
    user_id = user[0]

    cursor.execute("SELECT audio_path FROM relatives WHERE user_id = ? AND relative_phone = ?", (user_id, old_phone))
    rel_row = cursor.fetchone()
    new_audio_filename = None
    if rel_row and rel_row[0]:
        old_filename = rel_row[0]
        ext = os.path.splitext(old_filename)[1] or ".wav"
        new_audio_filename = f"{safe_name(username)}_{new_phone}{ext}"
        old_filepath = os.path.join(app.config['UPLOAD_FOLDER'], old_filename)
        new_filepath = os.path.join(app.config['UPLOAD_FOLDER'], new_audio_filename)
        if os.path.exists(old_filepath):
            try:
                os.rename(old_filepath, new_filepath)
            except OSError as e:
                print("Loi doi ten file audio:", e)
                new_audio_filename = old_filename

    if new_audio_filename:
        cursor.execute('UPDATE relatives SET relative_phone = ?, audio_path = ? WHERE user_id = ? AND relative_phone = ?',
                       (new_phone, new_audio_filename, user_id, old_phone))
    else:
        cursor.execute('UPDATE relatives SET relative_phone = ? WHERE user_id = ? AND relative_phone = ?',
                       (new_phone, user_id, old_phone))
    conn.commit()
    rows_affected = cursor.rowcount
    conn.close()
    if rows_affected > 0:
        return jsonify({"status": "success", "message": f"Da doi so dien thoai thanh {new_phone} thanh cong!"})
    return error("Khong tim thay thong tin nguoi than cu!", 400)


# ----------------- DIEU PHOI CUOC GOI VOI APP & RASPBERRY PI 5 -----------------
@app.route('/api/report_call', methods=['POST'])
@token_required
def report_call():
    """App bao bat dau cuoc goi (OFFHOOK). Co the gui caller_phone rong (so an)."""
    purge_sessions()
    username = g.username
    caller_phone = normalize_phone(request.form.get('caller_phone', '').strip())
    print(f"[CALL STARTED] User {username} dang nghe may. Bat dau ghi am.")
    ACTIVE_CALL_SESSIONS[username] = {"caller_phone": caller_phone, "status": "IN_CALL", "verdict": None, "ts": time.time()}
    return jsonify({"status": "success", "message": "Server da ghi nhan cuoc goi bat dau!"})


@app.route('/api/report_call_ended', methods=['POST'])
@token_required
def report_call_ended():
    """App bao cuoc goi da ket thuc (IDLE), kich hoat Pi 5 dung ghi am va danh gia."""
    purge_sessions()
    username = g.username
    caller_phone = normalize_phone(request.form.get('caller_phone', '').strip())
    print(f"[CALL ENDED] User {username} ket thuc cuoc goi. Kich hoat Pi 5 danh gia!")
    if username in ACTIVE_CALL_SESSIONS:
        ACTIVE_CALL_SESSIONS[username]["status"] = "CALL_ENDED"
        ACTIVE_CALL_SESSIONS[username]["ts"] = time.time()
    else:
        ACTIVE_CALL_SESSIONS[username] = {"caller_phone": caller_phone, "status": "CALL_ENDED", "verdict": None, "ts": time.time()}
    return jsonify({"status": "success", "message": "Da cap nhat trang thai ket thuc cuoc goi!"})


@app.route('/api/pi_get_pending_call', methods=['GET'])
@pi_key_required
def pi_get_pending_call():
    """Raspberry Pi lay trang thai cuoc goi (IN_CALL: thu am; CALL_ENDED: suy luan AI)."""
    purge_sessions()
    for username, session_data in list(ACTIVE_CALL_SESSIONS.items()):
        status = session_data.get('status')
        caller_phone = session_data.get('caller_phone', '')
        if status == 'IN_CALL':
            resp = jsonify({"has_call": True, "status": "IN_CALL", "username": username, "caller_phone": caller_phone})
            resp.headers["Cache-Control"] = "no-store"
            return resp
        if status == 'CALL_ENDED':
            conn = sqlite3.connect(DB)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
                SELECT relatives.relative_name, relatives.relative_phone, relatives.audio_path
                FROM relatives JOIN users ON users.id = relatives.user_id
                WHERE users.username = ?
            ''', (username,))
            relatives = cursor.fetchall()
            conn.close()
            matched = None
            if caller_phone:
                for rel in relatives:
                    if normalize_phone(rel['relative_phone']) == caller_phone:
                        matched = rel
                        break
            session_data['relative_known'] = matched is not None
            session_data['has_profile'] = bool(matched and matched['audio_path'])
            if session_data['has_profile']:
                audio_file = matched['audio_path']
                resp = jsonify({"has_call": True, "status": "CALL_ENDED", "username": username, "caller_phone": caller_phone,
                                "is_relative": True, "relative_name": matched['relative_name'],
                                "audio_filename": audio_file, "audio_url": f"/uploads/{audio_file}"})
                resp.headers["Cache-Control"] = "no-store"
                return resp
            resp = jsonify({"has_call": True, "status": "CALL_ENDED", "username": username, "caller_phone": caller_phone,
                            "is_relative": False, "relative_name": None, "audio_filename": None, "audio_url": None})
            resp.headers["Cache-Control"] = "no-store"
            return resp
    resp = jsonify({"has_call": False})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route('/api/pi_submit_verdict', methods=['POST'])
@pi_key_required
def pi_submit_verdict():
    """Pi gui ket qua. NOT_MATCHED duoc phan loai lai: so khong phai nguoi than -> IGNORED (im lang), chua co mau giong -> NO_PROFILE."""
    username = request.form.get('username', '').strip()
    verdict_type = request.form.get('verdict_type', '').strip()
    s = ACTIVE_CALL_SESSIONS.get(username)
    if s is not None:
        if verdict_type == 'NOT_MATCHED':
            if not s.get('relative_known', False):
                verdict_type = 'IGNORED'            # so la / so an: khong canh bao rieng
            elif not s.get('has_profile', False):
                verdict_type = 'NO_PROFILE'
        s['status'] = 'COMPLETED'
        s['verdict'] = verdict_type
        s['ts'] = time.time()
        print(f"[VERDICT RECEIVED] User {username} -> Ket qua: {verdict_type}")
    return jsonify({"status": "success"})


@app.route('/api/pi_sync_profiles', methods=['GET'])
@pi_key_required
def pi_sync_profiles():
    """Tra ve toan bo danh sach (username, relative_phone, audio_url) de Pi 5 dong bo va don dep data."""
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('''
        SELECT users.username, relatives.relative_name, relatives.relative_phone, relatives.audio_path
        FROM relatives
        JOIN users ON users.id = relatives.user_id
        WHERE relatives.audio_path IS NOT NULL AND relatives.audio_path != ''
    ''')
    rows = cursor.fetchall()
    conn.close()

    profiles = []
    for r in rows:
        phone = normalize_phone(r['relative_phone'])
        audio_file = r['audio_path']
        full_path = os.path.join(app.config['UPLOAD_FOLDER'], audio_file)
        if phone and os.path.exists(full_path) and os.path.getsize(full_path) > 0:
            profiles.append({
                "username": r['username'],
                "relative_name": r['relative_name'],
                "relative_phone": phone,
                "audio_filename": audio_file,
                "audio_url": f"/uploads/{audio_file}",
                "file_size": os.path.getsize(full_path)
            })

    return jsonify({"status": "success", "profiles": profiles})


@app.route('/api/check_call_verdict', methods=['GET'])
@token_required
def check_call_verdict():
    """App kiem tra ket qua sau khi gac may."""
    session_data = ACTIVE_CALL_SESSIONS.get(g.username)
    if not session_data or session_data.get('status') != 'COMPLETED':
        return jsonify({"verdict": "PENDING"})
    verdict = session_data['verdict']
    ACTIVE_CALL_SESSIONS.pop(g.username, None)
    return jsonify({"verdict": verdict})


# ----------------- CAC API CO BAN CUA APP -----------------
@app.route('/api/register', methods=['POST'])
def register():
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '').strip()
    full_name = request.form.get('full_name', '').strip()
    if not username or not password:
        return error("Thieu tai khoan hoac mat khau!", 400)
    if not USERNAME_RE.match(username):
        return error("Ten dang nhap gom 3-32 ky tu chu, so, dau _ . -", 400)
    if len(password) < MIN_PASSWORD:
        return error(f"Mat khau phai co it nhat {MIN_PASSWORD} ky tu!", 400)
    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO users (username, password, full_name) VALUES (?, ?, ?)",
                       (username, hash_password(password), full_name or "Nguoi dung moi"))
        conn.commit()
        return jsonify({"status": "success", "message": "Dang ky thanh cong!"})
    except sqlite3.IntegrityError:
        return error("Ten dang nhap da ton tai!", 400)
    finally:
        conn.close()


@app.route('/api/login', methods=['POST'])
def login():
    """Dang nhap: tra ve token. Gioi han 5 lan sai trong 5 phut theo (IP, tai khoan)."""
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '').strip()
    key = (request.remote_addr, username)
    now = time.time()
    attempts = [t for t in FAILED_LOGINS.get(key, []) if now - t < FAIL_WINDOW]
    if len(attempts) >= MAX_FAILED:
        FAILED_LOGINS[key] = attempts
        return error("Dang nhap sai qua nhieu lan, vui long thu lai sau it phut!", 429)

    conn = sqlite3.connect(DB)
    cursor = conn.cursor()
    cursor.execute("SELECT password FROM users WHERE username = ?", (username,))
    row = cursor.fetchone()
    if row and verify_password(row[0], password):
        if not row[0].startswith(("pbkdf2:", "scrypt:")):          # nang cap mat khau chu ro cu len ban bam
            cursor.execute("UPDATE users SET password = ? WHERE username = ?", (hash_password(password), username))
            conn.commit()
        conn.close()
        FAILED_LOGINS.pop(key, None)
        return jsonify({"status": "success", "message": "Dang nhap thanh cong!", "token": make_token(username)})
    conn.close()
    attempts.append(now)
    FAILED_LOGINS[key] = attempts
    return error("Sai ten dang nhap hoac mat khau!", 401)


@app.route('/api/get_relatives', methods=['GET'])
@token_required
def get_relatives():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT id, full_name, username FROM users WHERE username = ?", (g.username,))
    user = cursor.fetchone()
    if not user:
        conn.close()
        return error("User khong ton tai!", 404)
    cursor.execute("SELECT relative_name, relative_phone, audio_path FROM relatives WHERE user_id = ?", (user["id"],))
    relatives = cursor.fetchall()
    conn.close()
    return jsonify({"status": "success", "full_name": user["full_name"], "username": user["username"],
                    "relatives": [dict(r) for r in relatives]})


@app.route('/api/upload', methods=['POST'])
@token_required
def upload_data():
    """Nhan file ghi am .wav va luu thong tin nguoi than."""
    try:
        relative_name = request.form.get('relative_name', '').strip()
        relative_phone = normalize_phone(request.form.get('relative_phone', '').strip())
        audio_file = request.files.get('audio')
        if not relative_name or not relative_phone or not audio_file:
            return error("Thieu du lieu gui len!", 400)

        conn = sqlite3.connect(DB)
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE username = ?", (g.username,))
        user = cursor.fetchone()
        if not user:
            conn.close()
            return error(f"Khong tim thay tai khoan '{g.username}'!", 400)

        audio_filename = f"{safe_name(g.username)}_{relative_phone}.wav"
        audio_file.save(os.path.join(app.config['UPLOAD_FOLDER'], audio_filename))
        user_id = user[0]
        cursor.execute("DELETE FROM relatives WHERE user_id = ? AND relative_phone = ?", (user_id, relative_phone))
        cursor.execute('INSERT INTO relatives (user_id, relative_name, relative_phone, audio_path) VALUES (?, ?, ?, ?)',
                       (user_id, relative_name, relative_phone, audio_filename))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "Luu nguoi than va file WAV thanh cong!"})
    except Exception as e:
        traceback.print_exc()
        return error(f"Loi: {e}", 500)


@app.route('/api/delete_relative', methods=['POST'])
@admin_or_token
def delete_relative():
    """Xoa nguoi than va file am thanh tuong ung"""
    try:
        relative_phone = normalize_phone(request.form.get('relative_phone', '').strip())
        conn = sqlite3.connect(DB)
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE username = ?", (g.username,))
        user = cursor.fetchone()
        if user:
            user_id = user[0]
            cursor.execute("SELECT audio_path FROM relatives WHERE user_id = ? AND relative_phone = ?", (user_id, relative_phone))
            row = cursor.fetchone()
            if row and row[0]:
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], row[0])
                if os.path.exists(file_path):
                    os.remove(file_path)
            cursor.execute("DELETE FROM relatives WHERE user_id = ? AND relative_phone = ?", (user_id, relative_phone))
            conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "Xoa thanh cong!"})
    except Exception as e:
        return error(str(e), 500)


@app.route('/api/delete_user', methods=['POST'])
@admin_required
def delete_user():
    """Xoa sach tai khoan User cung toan bo nguoi than va file am thanh (chi Admin)"""
    try:
        username = request.form.get('username', '').strip()
        conn = sqlite3.connect(DB)
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
        user = cursor.fetchone()
        if user:
            user_id = user[0]
            cursor.execute("SELECT audio_path FROM relatives WHERE user_id = ?", (user_id,))
            for r in cursor.fetchall():
                if r[0]:
                    fpath = os.path.join(app.config['UPLOAD_FOLDER'], r[0])
                    if os.path.exists(fpath):
                        os.remove(fpath)
            cursor.execute("DELETE FROM relatives WHERE user_id = ?", (user_id,))
            cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": f"Da xoa tai khoan {username}!"})
    except Exception as e:
        return error(str(e), 500)


# ----------------- CHAN SO THEO DAU SO (moi tai khoan co danh sach rieng) -----------------
DEFAULTS_VERSION = 2
DEFAULT_BLOCK_RULES = [
    ("024", "Hà Nội (tương đương +8424)", 1),
    ("028", "TP. Hồ Chí Minh (tương đương +8428)", 1),
]
PATTERN_RE = re.compile(r'^\+?[0-9]{2,15}$')
MAX_BLOCK_RULES = 200


def ensure_block_tables():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS block_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, pattern TEXT NOT NULL,
        note TEXT DEFAULT '', enabled INTEGER DEFAULT 1, is_default INTEGER DEFAULT 0,
        UNIQUE(user_id, pattern))""")
    conn.execute("CREATE TABLE IF NOT EXISTS block_seed (user_id INTEGER PRIMARY KEY)")
    try:
        conn.execute("ALTER TABLE block_seed ADD COLUMN version INTEGER DEFAULT 1")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    conn.close()


ensure_block_tables()


def normalize_pattern(raw):
    """Dua ve dang chuan: bo khoang trang, 00xx -> +xx, +84xxx -> 0xxx (khop voi so goi den trong nuoc)."""
    clean = re.sub(r'[^0-9+]', '', (raw or '').strip())
    if clean.startswith('00'):
        clean = '+' + clean[2:]
    if clean.startswith('+84'):
        clean = '0' + clean[3:]
    return clean


def user_id_of(conn, username):
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    return row[0] if row else None


def seed_defaults(conn, user_id, force=False):
    """Tao danh sach mac dinh lan dau; nang cap len DEFAULTS_VERSION mot lan (bo dau so mac dinh cu, giu dau so tu them)."""
    row = conn.execute("SELECT version FROM block_seed WHERE user_id = ?", (user_id,)).fetchone()
    current = {p for p, _, _ in DEFAULT_BLOCK_RULES}
    if row is not None and not force and (row[0] or 1) >= DEFAULTS_VERSION:
        return
    if force or (row is not None):
        marks = ",".join("?" * len(current))
        conn.execute(f"DELETE FROM block_rules WHERE user_id = ? AND is_default = 1 AND pattern NOT IN ({marks})",
                     (user_id, *current))
    if force:
        conn.execute("DELETE FROM block_rules WHERE user_id = ? AND is_default = 1", (user_id,))
    for pattern, note, enabled in DEFAULT_BLOCK_RULES:
        conn.execute("INSERT OR IGNORE INTO block_rules (user_id, pattern, note, enabled, is_default) VALUES (?, ?, ?, ?, 1)",
                     (user_id, pattern, note, enabled))
    conn.execute("INSERT OR REPLACE INTO block_seed (user_id, version) VALUES (?, ?)", (user_id, DEFAULTS_VERSION))
    conn.commit()


@app.route('/api/get_blocklist', methods=['GET'])
@token_required
def get_blocklist():
    conn = sqlite3.connect(DB)
    uid = user_id_of(conn, g.username)
    if uid is None:
        conn.close()
        return error("User khong ton tai!", 404)
    seed_defaults(conn, uid)
    rows = conn.execute("SELECT pattern, note, enabled, is_default FROM block_rules WHERE user_id = ? ORDER BY is_default DESC, pattern",
                        (uid,)).fetchall()
    conn.close()
    return jsonify({"status": "success", "rules": [
        {"pattern": r[0], "note": r[1], "enabled": bool(r[2]), "is_default": bool(r[3])} for r in rows]})


@app.route('/api/add_block_rule', methods=['POST'])
@token_required
def add_block_rule():
    pattern = normalize_pattern(request.form.get('pattern', ''))
    note = request.form.get('note', '').strip()[:100]
    if not PATTERN_RE.match(pattern):
        return error("Đầu số không hợp lệ (2 đến 15 chữ số, có thể bắt đầu bằng +).", 400)
    conn = sqlite3.connect(DB)
    uid = user_id_of(conn, g.username)
    if uid is None:
        conn.close()
        return error("User khong ton tai!", 404)
    seed_defaults(conn, uid)
    count = conn.execute("SELECT COUNT(*) FROM block_rules WHERE user_id = ?", (uid,)).fetchone()[0]
    if count >= MAX_BLOCK_RULES:
        conn.close()
        return error("Danh sách chặn đã đầy.", 400)
    try:
        conn.execute("INSERT INTO block_rules (user_id, pattern, note, enabled, is_default) VALUES (?, ?, ?, 1, 0)", (uid, pattern, note))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return error("Đầu số này đã có trong danh sách (dạng 0xx và +84xx là một).", 400)
    conn.close()
    return jsonify({"status": "success", "message": "Đã thêm đầu số chặn.", "pattern": pattern})


@app.route('/api/remove_block_rule', methods=['POST'])
@token_required
def remove_block_rule():
    pattern = normalize_pattern(request.form.get('pattern', ''))
    conn = sqlite3.connect(DB)
    uid = user_id_of(conn, g.username)
    conn.execute("DELETE FROM block_rules WHERE user_id = ? AND pattern = ?", (uid, pattern))
    conn.commit()
    conn.close()
    return jsonify({"status": "success", "message": "Đã xóa đầu số chặn."})


@app.route('/api/toggle_block_rule', methods=['POST'])
@token_required
def toggle_block_rule():
    pattern = normalize_pattern(request.form.get('pattern', ''))
    enabled = 1 if request.form.get('enabled', '1') in ('1', 'true', 'True') else 0
    conn = sqlite3.connect(DB)
    uid = user_id_of(conn, g.username)
    cur = conn.execute("UPDATE block_rules SET enabled = ? WHERE user_id = ? AND pattern = ?", (enabled, uid, pattern))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return error("Không tìm thấy đầu số.", 404)
    return jsonify({"status": "success", "message": "Da cap nhat."})


@app.route('/api/reset_block_defaults', methods=['POST'])
@token_required
def reset_block_defaults():
    """Khoi phuc danh sach mac dinh (giu nguyen cac dau so do nguoi dung tu them)."""
    conn = sqlite3.connect(DB)
    uid = user_id_of(conn, g.username)
    if uid is None:
        conn.close()
        return error("User khong ton tai!", 404)
    seed_defaults(conn, uid, force=True)
    conn.close()
    return jsonify({"status": "success", "message": "Đã khôi phục danh sách mặc định."})


@app.route('/uploads/<filename>')
def uploaded_file(filename):
    """Cung cap file am thanh. Neu dat PI_API_KEY thi chi Pi (co khoa) hoac Admin duoc tai."""
    if PI_API_KEY and not session.get('is_admin') and request.headers.get("X-Pi-Key", "") != PI_API_KEY:
        return error("Khong co quyen tai file!", 401)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


if __name__ == '__main__':
    print("\n--- DANH SACH ROUTE DANG CO TRONG FLASK ---")
    for rule in app.url_map.iter_rules():
        print(rule)
    print("-------------------------------------------\n")
    app.run(host='0.0.0.0', port=5000, threaded=True)