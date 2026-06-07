# 👁 Face Attend v2.0 — AI Attendance System

## ✅ Full Flow

```
Dashboard pe:
  1. Students → Register Student → Details bharo + Camera se 10 photos click karo
  2. Sab students register ho jayen

Local PC pe:
  3. python local_client.py --train   ← cloud se photos pull karke model banao
  4. python local_client.py           ← camera khulega, attendance mode
  5. Q press karo → baaki sab absent mark
  6. Dashboard → Reports dekho
```

## 🚀 Railway Deploy

1. GitHub pe push karo
2. Railway → New Project → GitHub se
3. + Add PostgreSQL service
4. Variables add karo:
   - SECRET_KEY = random_string_32_chars
   - TEACHER_USERNAME = teacher
   - TEACHER_PASSWORD = apna_password
5. Done!

## 💻 Local PC Setup

```bash
pip install cmake dlib
pip install face-recognition opencv-python requests python-dotenv
```

.env file banao:
```
CLOUD_URL=https://your-app.up.railway.app
API_KEY=dashboard_se_generate_karo
```

```bash
python local_client.py --train   # pehli baar + jab bhi new student add karo
python local_client.py           # rozana attendance ke liye
```

## 🔐 Default Login
- Username: teacher
- Password: admin123
