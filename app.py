from flask import Flask, render_template, request, jsonify, redirect, url_for, flash, session, send_file
from flask_cors import CORS
import os
from datetime import datetime, timedelta
import hashlib
import secrets
import psycopg2
from psycopg2.extras import RealDictCursor
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import json
import base64
from functools import wraps
import io

load_dotenv()

app = Flask(__name__)
CORS(app)
app.secret_key = os.getenv('SECRET_KEY', secrets.token_hex(32))
app.permanent_session_lifetime = timedelta(hours=24)
app.config['MAX_CONTENT_LENGTH'] = 32 * 1024 * 1024  # 32MB max

# ==================== DATABASE ====================

def get_db():
    DATABASE_URL = os.getenv('DATABASE_URL')
    if not DATABASE_URL:
        raise Exception("DATABASE_URL environment variable not set!")
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS students (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT,
        phone TEXT,
        parent_name TEXT,
        parent_phone TEXT,
        parent_email TEXT,
        registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_active BOOLEAN DEFAULT TRUE
    )''')

    # Store face photos as base64 in DB (for small deployments)
    c.execute('''CREATE TABLE IF NOT EXISTS student_photos (
        id SERIAL PRIMARY KEY,
        student_id TEXT REFERENCES students(id) ON DELETE CASCADE,
        photo_data BYTEA NOT NULL,
        photo_index INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS attendance (
        id SERIAL PRIMARY KEY,
        student_id TEXT REFERENCES students(id),
        date DATE NOT NULL,
        time TIME NOT NULL,
        status TEXT DEFAULT 'present',
        marked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS absent_notifications (
        id SERIAL PRIMARY KEY,
        student_id TEXT REFERENCES students(id),
        date DATE NOT NULL,
        notification_type TEXT,
        sent_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS api_keys (
        id SERIAL PRIMARY KEY,
        key_hash TEXT NOT NULL,
        label TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_active BOOLEAN DEFAULT TRUE
    )''')

    conn.commit()
    c.close()
    conn.close()
    print("✅ PostgreSQL Database initialized")

try:
    init_db()
except Exception as e:
    print(f"⚠️ DB init error: {e}")

# ==================== AUTH ====================

TEACHER_USERNAME = os.getenv('TEACHER_USERNAME', 'teacher')
TEACHER_PASSWORD_HASH = hashlib.sha256(
    os.getenv('TEACHER_PASSWORD', 'admin123').encode()
).hexdigest()

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('logged_in'):
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def api_key_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        key = request.headers.get('X-API-Key') or request.args.get('api_key')
        if not key:
            return jsonify({'error': 'API key required'}), 401
        key_hash = hashlib.sha256(key.encode()).hexdigest()
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id FROM api_keys WHERE key_hash=%s AND is_active=TRUE", (key_hash,))
            row = c.fetchone()
            c.close()
            conn.close()
            if not row:
                return jsonify({'error': 'Invalid API key'}), 401
        except Exception as e:
            return jsonify({'error': str(e)}), 500
        return f(*args, **kwargs)
    return decorated

# ==================== NOTIFICATION SERVICE ====================

class NotificationService:
    def __init__(self):
        self.email_sender = os.getenv('EMAIL_SENDER')
        self.email_password = os.getenv('EMAIL_PASSWORD')
        self.twilio_client = None
        twilio_sid = os.getenv('TWILIO_ACCOUNT_SID')
        if twilio_sid:
            try:
                from twilio.rest import Client
                self.twilio_client = Client(twilio_sid, os.getenv('TWILIO_AUTH_TOKEN'))
                self.twilio_phone = os.getenv('TWILIO_PHONE_NUMBER')
            except Exception as e:
                print(f"Twilio init error: {e}")

    def send_email(self, to_email, student_name, student_id, parent_name, absent_date):
        if not self.email_sender or not self.email_password or not to_email:
            return False
        try:
            subject = f"Attendance Alert: {student_name} Absent on {absent_date}"
            body = f"""Dear {parent_name},

Your ward {student_name} (Student ID: {student_id}) was marked ABSENT on {absent_date}.

Date: {absent_date}
Notification Time: {datetime.now().strftime('%H:%M:%S')}

Please contact the college office if this absence is unexpected.

Best regards,
AI Attendance System"""
            msg = MIMEMultipart()
            msg['From'] = self.email_sender
            msg['To'] = to_email
            msg['Subject'] = subject
            msg.attach(MIMEText(body, 'plain'))
            server = smtplib.SMTP('smtp.gmail.com', 587)
            server.starttls()
            server.login(self.email_sender, self.email_password)
            server.send_message(msg)
            server.quit()
            return True
        except Exception as e:
            print(f"Email error: {e}")
            return False

    def send_sms(self, to_phone, student_name, absent_date):
        if not self.twilio_client or not to_phone:
            return False
        try:
            msg = f"Alert: {student_name} was absent on {absent_date}. Contact college. - AI Attendance"
            self.twilio_client.messages.create(body=msg, from_=self.twilio_phone, to=to_phone)
            return True
        except Exception as e:
            print(f"SMS error: {e}")
            return False

notification_service = NotificationService()

# ==================== WEB ROUTES ====================

@app.route('/')
def index():
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('logged_in'):
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        if username == TEACHER_USERNAME and \
           hashlib.sha256(password.encode()).hexdigest() == TEACHER_PASSWORD_HASH:
            session['logged_in'] = True
            session['username'] = username
            session.permanent = True
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'error')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    try:
        conn = get_db()
        c = conn.cursor()
        today = datetime.now().strftime('%Y-%m-%d')

        c.execute("SELECT COUNT(*) as count FROM students WHERE is_active=TRUE")
        total = c.fetchone()['count']

        c.execute("SELECT COUNT(*) as count FROM attendance WHERE date=%s AND status='present'", (today,))
        present = c.fetchone()['count']

        c.execute("SELECT COUNT(*) as count FROM attendance WHERE date=%s AND status='absent'", (today,))
        absent = c.fetchone()['count']

        c.execute("""
            SELECT date,
                   COUNT(CASE WHEN status='present' THEN 1 END) as present_count,
                   COUNT(CASE WHEN status='absent' THEN 1 END) as absent_count
            FROM attendance
            WHERE date >= CURRENT_DATE - INTERVAL '7 days'
            GROUP BY date ORDER BY date
        """)
        trend = [dict(r) for r in c.fetchall()]

        c.execute("""
            SELECT s.name, s.id, a.time, a.status
            FROM attendance a JOIN students s ON a.student_id = s.id
            WHERE a.date = %s
            ORDER BY a.marked_at DESC LIMIT 10
        """, (today,))
        recent = [dict(r) for r in c.fetchall()]

        c.close()
        conn.close()
        return render_template('dashboard.html',
            total_students=total, present_today=present, absent_today=absent,
            not_marked=max(0, total - present - absent),
            trend=json.dumps(trend, default=str), recent=recent, today=today)
    except Exception as e:
        flash(f'Database error: {str(e)}', 'error')
        return render_template('dashboard.html',
            total_students=0, present_today=0, absent_today=0, not_marked=0,
            trend='[]', recent=[], today=datetime.now().strftime('%Y-%m-%d'))

# ==================== STUDENTS ====================

@app.route('/students')
@login_required
def students():
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT s.*, COUNT(p.id) as photo_count
            FROM students s
            LEFT JOIN student_photos p ON s.id = p.student_id
            WHERE s.is_active=TRUE
            GROUP BY s.id
            ORDER BY s.registration_date DESC
        """)
        students_list = [dict(r) for r in c.fetchall()]
        c.close()
        conn.close()
        return render_template('students.html', students=students_list)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return render_template('students.html', students=[])

@app.route('/register_student', methods=['GET'])
@login_required
def register_student():
    return render_template('register_student.html')

@app.route('/add_student', methods=['POST'])
@login_required
def add_student():
    try:
        data = request.form
        student_id = data.get('student_id', '').strip()
        name = data.get('name', '').strip()
        email = data.get('email', '').strip()
        phone = data.get('phone', '').strip()
        parent_name = data.get('parent_name', '').strip()
        parent_phone = data.get('parent_phone', '').strip()
        parent_email = data.get('parent_email', '').strip()

        if not all([student_id, name, parent_name, parent_phone]):
            return jsonify({'error': 'Student ID, Name, Parent Name, Parent Phone required'}), 400

        conn = get_db()
        c = conn.cursor()
        c.execute("""INSERT INTO students (id, name, email, phone, parent_name, parent_phone, parent_email)
                     VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                  (student_id, name, email, phone, parent_name, parent_phone, parent_email))
        conn.commit()
        c.close()
        conn.close()
        return jsonify({'success': True, 'student_id': student_id, 'name': name})
    except psycopg2.errors.UniqueViolation:
        return jsonify({'error': 'Student ID already exists!'}), 409
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/upload_photo', methods=['POST'])
@login_required
def upload_photo():
    """Browser camera se ek photo receive karo (base64)"""
    try:
        data = request.json
        student_id = data.get('student_id')
        photo_b64  = data.get('photo')   # data:image/jpeg;base64,....
        photo_idx  = data.get('index', 0)

        if not student_id or not photo_b64:
            return jsonify({'error': 'student_id and photo required'}), 400

        # Strip data URL prefix
        if ',' in photo_b64:
            photo_b64 = photo_b64.split(',')[1]
        photo_bytes = base64.b64decode(photo_b64)

        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT id FROM students WHERE id=%s AND is_active=TRUE", (student_id,))
        if not c.fetchone():
            c.close(); conn.close()
            return jsonify({'error': 'Student not found'}), 404

        c.execute("""INSERT INTO student_photos (student_id, photo_data, photo_index)
                     VALUES (%s, %s, %s)""", (student_id, psycopg2.Binary(photo_bytes), photo_idx))
        conn.commit()

        c.execute("SELECT COUNT(*) as cnt FROM student_photos WHERE student_id=%s", (student_id,))
        count = c.fetchone()['cnt']
        c.close()
        conn.close()
        return jsonify({'success': True, 'total_photos': count})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/delete_student/<student_id>', methods=['POST'])
@login_required
def delete_student(student_id):
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("UPDATE students SET is_active=FALSE WHERE id=%s", (student_id,))
        conn.commit()
        c.close()
        conn.close()
        flash('Student removed.', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    return redirect(url_for('students'))

# ==================== REPORTS ====================

@app.route('/reports')
@login_required
def reports():
    date = request.args.get('date', datetime.now().strftime('%Y-%m-%d'))
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT s.name, s.id, s.parent_name, s.parent_phone, a.time, a.status
            FROM attendance a JOIN students s ON a.student_id = s.id
            WHERE a.date = %s ORDER BY a.status, a.time
        """, (date,))
        records = [dict(r) for r in c.fetchall()]

        c.execute("""
            SELECT s.name, s.id FROM students s
            WHERE s.is_active=TRUE AND s.id NOT IN (
                SELECT student_id FROM attendance WHERE date=%s
            )
        """, (date,))
        not_marked = [dict(r) for r in c.fetchall()]
        c.close()
        conn.close()
        return render_template('reports.html', records=records, not_marked=not_marked, date=date)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return render_template('reports.html', records=[], not_marked=[], date=date)

@app.route('/send_notifications', methods=['POST'])
@login_required
def send_notifications():
    date = request.form.get('date', datetime.now().strftime('%Y-%m-%d'))
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT s.id, s.name, s.parent_name, s.parent_phone, s.parent_email
            FROM attendance a JOIN students s ON a.student_id = s.id
            WHERE a.date = %s AND a.status = 'absent' AND s.is_active = TRUE
        """, (date,))
        absent_students = [dict(r) for r in c.fetchall()]
        email_sent = sms_sent = 0
        for st in absent_students:
            if st['parent_email']:
                if notification_service.send_email(st['parent_email'], st['name'], st['id'], st['parent_name'], date):
                    email_sent += 1
                    c.execute("INSERT INTO absent_notifications (student_id, date, notification_type) VALUES (%s,%s,'email')", (st['id'], date))
            if st['parent_phone']:
                if notification_service.send_sms(st['parent_phone'], st['name'], date):
                    sms_sent += 1
                    c.execute("INSERT INTO absent_notifications (student_id, date, notification_type) VALUES (%s,%s,'sms')", (st['id'], date))
        conn.commit()
        c.close()
        conn.close()
        flash(f'✅ {email_sent} emails + {sms_sent} SMS sent!', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    return redirect(url_for('reports', date=date))

# ==================== API KEYS ====================

@app.route('/api_keys')
@login_required
def api_keys():
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT id, label, created_at, is_active FROM api_keys ORDER BY created_at DESC")
        keys = [dict(r) for r in c.fetchall()]
        c.close()
        conn.close()
        return render_template('api_keys.html', keys=keys)
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return render_template('api_keys.html', keys=[])

@app.route('/generate_api_key', methods=['POST'])
@login_required
def generate_api_key():
    label = request.form.get('label', 'Local PC').strip()
    new_key = secrets.token_hex(32)
    key_hash = hashlib.sha256(new_key.encode()).hexdigest()
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO api_keys (key_hash, label) VALUES (%s, %s)", (key_hash, label))
        conn.commit()
        c.close()
        conn.close()
        flash(f'API Key (copy now!): {new_key}', 'key')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    return redirect(url_for('api_keys'))

@app.route('/revoke_api_key/<int:key_id>', methods=['POST'])
@login_required
def revoke_api_key(key_id):
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("UPDATE api_keys SET is_active=FALSE WHERE id=%s", (key_id,))
        conn.commit()
        c.close()
        conn.close()
        flash('Key revoked.', 'info')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    return redirect(url_for('api_keys'))

# ==================== LOCAL PC API ====================

@app.route('/api/students', methods=['GET'])
@api_key_required
def api_get_students():
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT s.id, s.name, COUNT(p.id) as photo_count
            FROM students s
            LEFT JOIN student_photos p ON s.id = p.student_id
            WHERE s.is_active=TRUE
            GROUP BY s.id, s.name
        """)
        students_list = [dict(r) for r in c.fetchall()]
        c.close()
        conn.close()
        return jsonify({'success': True, 'students': students_list})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/student_photos/<student_id>', methods=['GET'])
@api_key_required
def api_get_student_photos(student_id):
    """Local PC pulls photos for a student to train face model"""
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT photo_data, photo_index FROM student_photos WHERE student_id=%s ORDER BY photo_index", (student_id,))
        rows = c.fetchall()
        c.close()
        conn.close()
        photos = []
        for row in rows:
            b64 = base64.b64encode(bytes(row['photo_data'])).decode('utf-8')
            photos.append({'index': row['photo_index'], 'data': b64})
        return jsonify({'success': True, 'student_id': student_id, 'photos': photos})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/all_photos', methods=['GET'])
@api_key_required
def api_all_photos():
    """Local PC pulls ALL student photos at once for bulk training"""
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT p.student_id, s.name, p.photo_data, p.photo_index
            FROM student_photos p
            JOIN students s ON p.student_id = s.id
            WHERE s.is_active = TRUE
            ORDER BY p.student_id, p.photo_index
        """)
        rows = c.fetchall()
        c.close()
        conn.close()

        result = {}
        for row in rows:
            sid = row['student_id']
            if sid not in result:
                result[sid] = {'name': row['name'], 'photos': []}
            b64 = base64.b64encode(bytes(row['photo_data'])).decode('utf-8')
            result[sid]['photos'].append(b64)

        return jsonify({'success': True, 'students': result, 'total': len(result)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/mark_attendance', methods=['POST'])
@api_key_required
def api_mark_attendance():
    data = request.json
    if not data or not data.get('student_id'):
        return jsonify({'error': 'student_id required'}), 400
    student_id = data['student_id']
    today = datetime.now().strftime('%Y-%m-%d')
    now_time = datetime.now().strftime('%H:%M:%S')
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT name FROM students WHERE id=%s AND is_active=TRUE", (student_id,))
        student = c.fetchone()
        if not student:
            c.close(); conn.close()
            return jsonify({'error': 'Student not found'}), 404
        c.execute("SELECT id FROM attendance WHERE student_id=%s AND date=%s", (student_id, today))
        if c.fetchone():
            c.close(); conn.close()
            return jsonify({'success': False, 'message': f"{student['name']} already marked", 'already_marked': True})
        c.execute("INSERT INTO attendance (student_id, date, time, status) VALUES (%s,%s,%s,'present')",
                  (student_id, today, now_time))
        conn.commit()
        c.close()
        conn.close()
        return jsonify({'success': True, 'message': f"{student['name']} marked PRESENT", 'time': now_time})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/mark_absent_bulk', methods=['POST'])
@api_key_required
def api_mark_absent_bulk():
    data = request.json or {}
    date = data.get('date', datetime.now().strftime('%Y-%m-%d'))
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT id FROM students WHERE is_active=TRUE")
        all_students = [r['id'] for r in c.fetchall()]
        c.execute("SELECT student_id FROM attendance WHERE date=%s", (date,))
        already = [r['student_id'] for r in c.fetchall()]
        count = 0
        for sid in all_students:
            if sid not in already:
                c.execute("INSERT INTO attendance (student_id, date, time, status) VALUES (%s,%s,%s,'absent')",
                          (sid, date, datetime.now().strftime('%H:%M:%S')))
                count += 1
        conn.commit()
        c.close()
        conn.close()
        return jsonify({'success': True, 'absent_marked': count})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/stats', methods=['GET'])
@api_key_required
def api_stats():
    try:
        conn = get_db()
        c = conn.cursor()
        today = datetime.now().strftime('%Y-%m-%d')
        c.execute("SELECT COUNT(*) as count FROM students WHERE is_active=TRUE")
        total = c.fetchone()['count']
        c.execute("SELECT COUNT(*) as count FROM attendance WHERE date=%s AND status='present'", (today,))
        present = c.fetchone()['count']
        c.close()
        conn.close()
        return jsonify({'total_students': total, 'present_today': present, 'absent_today': total - present})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/health', methods=['GET'])
def api_health():
    return jsonify({'status': 'ok', 'time': datetime.now().isoformat()})

if __name__ == '__main__':
    port = int(os.getenv('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
