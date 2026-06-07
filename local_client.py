"""
╔══════════════════════════════════════════════════════════════╗
║         FACE ATTEND — LOCAL PC CLIENT  v2.0                  ║
║                                                              ║
║  Flow:                                                       ║
║  1. Dashboard pe student register karo (photos bhi wahan)   ║
║  2. Yahan sirf: python local_client.py --train               ║
║  3. Phir:       python local_client.py  (attendance mode)   ║
╚══════════════════════════════════════════════════════════════╝

SETUP:
  pip install cmake dlib
  pip install face-recognition opencv-python requests python-dotenv

.env file banao:
  CLOUD_URL=https://your-app.up.railway.app
  API_KEY=your_api_key_here
"""

import cv2
import face_recognition
import numpy as np
import os
import requests
import time
import json
import pickle
import base64
import argparse
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

CLOUD_URL  = os.getenv('CLOUD_URL', 'https://faceattendancesystem-production.up.railway.app')
API_KEY    = os.getenv('API_KEY', '')
MODEL_FILE = 'face_model.pkl'
HEADERS    = {'X-API-Key': API_KEY, 'Content-Type': 'application/json'}

GREEN  = (0, 200, 80)
RED    = (50, 50, 220)
YELLOW = (0, 200, 240)
WHITE  = (255, 255, 255)
BLACK  = (0, 0, 0)
CYAN   = (200, 220, 0)

# ==================== CLOUD ====================

def check_server():
    try:
        r = requests.get(f"{CLOUD_URL}/api/health", timeout=5)
        return r.status_code == 200
    except:
        return False

def get_all_photos():
    """Cloud se SAARI student photos ek saath pull karo"""
    print("☁️  Downloading student photos from cloud...")
    try:
        r = requests.get(f"{CLOUD_URL}/api/all_photos", headers=HEADERS, timeout=60)
        if r.status_code == 200:
            return r.json().get('students', {})
        print(f"❌ Error {r.status_code}: {r.text}")
        return {}
    except Exception as e:
        print(f"❌ Connection error: {e}")
        return {}

def mark_present(student_id):
    try:
        r = requests.post(f"{CLOUD_URL}/api/mark_attendance",
                          headers=HEADERS, json={'student_id': student_id}, timeout=10)
        return r.json()
    except Exception as e:
        return {'error': str(e)}

def mark_all_absent():
    try:
        r = requests.post(f"{CLOUD_URL}/api/mark_absent_bulk",
                          headers=HEADERS,
                          json={'date': datetime.now().strftime('%Y-%m-%d')}, timeout=15)
        return r.json()
    except Exception as e:
        return {'error': str(e)}

def get_stats():
    try:
        r = requests.get(f"{CLOUD_URL}/api/stats", headers=HEADERS, timeout=5)
        return r.json()
    except:
        return {}

# ==================== TRAIN ====================

def train_model():
    """
    Cloud se photos download karo → face encodings banao → model save karo
    Dashboard pe jo photos click ki thi woh yahan kaam aayengi
    """
    print("\n" + "═"*55)
    print("  TRAINING FACE MODEL FROM CLOUD PHOTOS")
    print("═"*55)

    if not check_server():
        print("❌ Cloud server offline! Check karo."); return False

    all_students = get_all_photos()
    if not all_students:
        print("❌ Koi student photos nahi mili cloud pe.")
        print("   Dashboard → Students → Register Student → Photos capture karo"); return False

    known_encodings = []
    known_ids       = []
    known_names     = []

    for sid, info in all_students.items():
        name   = info['name']
        photos = info['photos']
        count  = 0
        print(f"\n  Processing: {name} ({sid}) — {len(photos)} photos")
        for i, b64 in enumerate(photos):
            try:
                img_bytes = base64.b64decode(b64)
                np_arr    = np.frombuffer(img_bytes, dtype=np.uint8)
                img_bgr   = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
                img_rgb   = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
                encs      = face_recognition.face_encodings(img_rgb)
                if encs:
                    known_encodings.append(encs[0])
                    known_ids.append(sid)
                    known_names.append(name)
                    count += 1
                    print(f"    ✅ Photo {i+1} OK")
                else:
                    print(f"    ⚠️  Photo {i+1} — face nahi mila (blurry/dark?)")
            except Exception as e:
                print(f"    ❌ Photo {i+1} error: {e}")
        print(f"  → {count}/{len(photos)} photos se encodings bane")

    if not known_encodings:
        print("\n❌ Koi encoding nahi bana. Photos dobara click karo dashboard pe."); return False

    model = {
        'encodings': known_encodings,
        'ids':       known_ids,
        'names':     known_names,
        'trained_at': datetime.now().isoformat(),
        'total_students': len(set(known_ids))
    }
    with open(MODEL_FILE, 'wb') as f:
        pickle.dump(model, f)

    print(f"\n✅ Model ready!")
    print(f"   Students : {len(set(known_ids))}")
    print(f"   Encodings: {len(known_encodings)}")
    print(f"   Saved to : {MODEL_FILE}")
    print("\nAb attendance ke liye: python local_client.py\n")
    return True

def load_model():
    if not os.path.exists(MODEL_FILE):
        print("❌ face_model.pkl nahi mila!")
        print("   Pehle run karo: python local_client.py --train"); return None
    with open(MODEL_FILE, 'rb') as f:
        return pickle.load(f)

# ==================== ATTENDANCE LOOP ====================

def run_attendance():
    print("\n" + "═"*55)
    print("   FACE ATTEND  v2.0  — ATTENDANCE MODE")
    print("═"*55)

    print("🌐 Server check...", end=' ', flush=True)
    if check_server(): print("✅ Online")
    else: print("❌ Offline — internet/URL check karo"); return

    model = load_model()
    if not model: return

    known_encodings = model['encodings']
    known_ids       = model['ids']
    known_names     = model['names']
    trained_at      = model.get('trained_at', '?')[:10]
    total_students  = model.get('total_students', len(set(known_ids)))

    stats = get_stats()
    already_present = stats.get('present_today', 0)

    print(f"🧠 Model: {total_students} students (trained {trained_at})")
    print(f"📊 Today: {already_present} already present")
    print(f"📡 Cloud: {CLOUD_URL}")
    print("\nControls: [Q] Quit & mark absent  |  [T] Retrain model\n")

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("❌ Camera nahi mili!"); return
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    marked_today = set()
    frame_count  = 0
    face_results = []
    status_msg   = "Camera ready — students saamne aao"
    status_color = WHITE
    status_time  = time.time()

    while True:
        ret, frame = cap.read()
        if not ret: break

        frame_count += 1
        key = cv2.waitKey(1) & 0xFF
        if key in (ord('q'), 27): break
        if key == ord('t'):
            cap.release(); cv2.destroyAllWindows()
            train_model()
            cap = cv2.VideoCapture(0)
            model = load_model()
            if model:
                known_encodings = model['encodings']
                known_ids       = model['ids']
                known_names     = model['names']
            face_results = []; continue

        if frame_count % 3 == 0:
            small = cv2.resize(frame, (0,0), fx=0.5, fy=0.5)
            rgb   = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            locs  = face_recognition.face_locations(rgb, model='hog')
            encs  = face_recognition.face_encodings(rgb, locs)

            face_results = []
            for enc, loc in zip(encs, locs):
                dists    = face_recognition.face_distance(known_encodings, enc)
                best_idx = np.argmin(dists) if len(dists) else -1
                match    = best_idx >= 0 and dists[best_idx] < 0.45

                if match:
                    sid  = known_ids[best_idx]
                    name = known_names[best_idx]
                    conf = int((1 - dists[best_idx]) * 100)

                    if sid not in marked_today:
                        res = mark_present(sid)
                        if res.get('success'):
                            marked_today.add(sid)
                            status_msg   = f"PRESENT: {name}  ({conf}% match)"
                            status_color = GREEN
                            status_time  = time.time()
                            print(f"[{datetime.now().strftime('%H:%M:%S')}] ✅ {name} ({sid}) PRESENT")
                        elif res.get('already_marked'):
                            marked_today.add(sid)
                            status_msg   = f"Already marked: {name}"
                            status_color = YELLOW
                            status_time  = time.time()
                        else:
                            status_msg   = f"API Error: {res.get('error','?')}"
                            status_color = RED
                            status_time  = time.time()
                    face_results.append((loc, name, conf, GREEN))
                else:
                    face_results.append((loc, "Unknown", 0, RED))

        # Draw
        for (top, right, bottom, left), name, conf, color in face_results:
            top*=2; right*=2; bottom*=2; left*=2
            cv2.rectangle(frame, (left,top),(right,bottom), color, 2)
            label = f"{name}  {conf}%" if conf else "Unknown"
            lw,lh = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)[0]
            cv2.rectangle(frame,(left,bottom-lh-14),(left+lw+10,bottom),color,-1)
            cv2.putText(frame, label, (left+5,bottom-5), cv2.FONT_HERSHEY_SIMPLEX, 0.6, BLACK, 2)

        h, w = frame.shape[:2]
        # Top bar
        cv2.rectangle(frame,(0,0),(w,52),(15,15,25),-1)
        now_s = datetime.now().strftime('%H:%M:%S')
        cv2.putText(frame, f"FACE ATTEND  |  {now_s}  |  Present: {len(marked_today)}  |  Total: {total_students}",
                    (14,34), cv2.FONT_HERSHEY_SIMPLEX, 0.65, WHITE, 2)
        # Status bar
        if time.time() - status_time < 3:
            cv2.rectangle(frame,(0,h-46),(w,h),(15,15,25),-1)
            cv2.putText(frame, status_msg, (14,h-14), cv2.FONT_HERSHEY_SIMPLEX, 0.65, status_color, 2)
        # Hint
        cv2.putText(frame,"Q = Quit & Mark Absent  |  T = Retrain",
                    (14,76), cv2.FONT_HERSHEY_SIMPLEX, 0.45,(100,100,140),1)

        cv2.imshow("Face Attend — Attendance", frame)

    cap.release()
    cv2.destroyAllWindows()

    print(f"\n📋 Session ended — {len(marked_today)} students present")
    print("🔄 Baaki students absent mark ho rahe hain...")
    res = mark_all_absent()
    if res.get('success'):
        print(f"✅ {res.get('absent_marked',0)} students absent marked")
    else:
        print(f"⚠️  Error: {res}")
    print("\nDashboard pe report dekho! 🎉\n")

# ==================== ENTRY ====================

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Face Attend Local Client')
    parser.add_argument('--train', action='store_true', help='Download photos from cloud & train model')
    parser.add_argument('--check', action='store_true', help='Check server connection')
    args = parser.parse_args()

    if args.check:
        ok = check_server()
        print(f"Server: {'✅ Online' if ok else '❌ Offline'}")
    elif args.train:
        train_model()
    else:
        run_attendance()
