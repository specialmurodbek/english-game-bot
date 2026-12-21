import os, json, sqlite3, hmac, hashlib, logging, secrets, string, time
from urllib.parse import parse_qsl
from flask import Flask, request, jsonify, send_from_directory, abort
import requests

logging.basicConfig(level=logging.INFO)
app = Flask(__name__)
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
WEBAPP_URL = os.getenv("WEBAPP_URL", "")
DB_PATH = os.getenv("DB_PATH", "english_game.db")

def db():
    c = sqlite3.connect(DB_PATH, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER UNIQUE NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('teacher','student')), full_name TEXT NOT NULL,
      username TEXT, photo_url TEXT, created_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS classes(
      id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INTEGER NOT NULL REFERENCES users(id),
      name TEXT NOT NULL, created_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS invitations(
      id INTEGER PRIMARY KEY AUTOINCREMENT, class_id INTEGER NOT NULL REFERENCES classes(id),
      code TEXT UNIQUE NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS class_members(
      class_id INTEGER NOT NULL REFERENCES classes(id), student_id INTEGER NOT NULL REFERENCES users(id),
      joined_at INTEGER NOT NULL, PRIMARY KEY(class_id,student_id));
    CREATE TABLE IF NOT EXISTS tests(
      id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INTEGER NOT NULL REFERENCES users(id),
      class_id INTEGER REFERENCES classes(id), title TEXT NOT NULL, subject TEXT NOT NULL,
      visibility TEXT NOT NULL CHECK(visibility IN ('public','private')),
      questions TEXT NOT NULL, created_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS attempts(
      id INTEGER PRIMARY KEY AUTOINCREMENT, test_id INTEGER NOT NULL REFERENCES tests(id),
      student_id INTEGER NOT NULL REFERENCES users(id), score INTEGER NOT NULL,
      total INTEGER NOT NULL, answers TEXT NOT NULL, completed_at INTEGER NOT NULL);
    """)
    c.execute("""CREATE TABLE IF NOT EXISTS support_requests(
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id),
      category TEXT NOT NULL, message TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', created_at INTEGER NOT NULL)""")
    columns={r["name"] for r in c.execute("PRAGMA table_info(users)").fetchall()}
    if "bio" not in columns: c.execute("ALTER TABLE users ADD COLUMN bio TEXT NOT NULL DEFAULT ''")
    if "english_level" not in columns: c.execute("ALTER TABLE users ADD COLUMN english_level TEXT NOT NULL DEFAULT 'B1 — Intermediate'")
    if "last_seen_at" not in columns: c.execute("ALTER TABLE users ADD COLUMN last_seen_at INTEGER NOT NULL DEFAULT 0")
    test_columns={r["name"] for r in c.execute("PRAGMA table_info(tests)").fetchall()}
    if "duration_minutes" not in test_columns: c.execute("ALTER TABLE tests ADD COLUMN duration_minutes INTEGER NOT NULL DEFAULT 0")
    c.execute("""CREATE TABLE IF NOT EXISTS test_sessions(
      id INTEGER PRIMARY KEY AUTOINCREMENT, test_id INTEGER NOT NULL REFERENCES tests(id),
      student_id INTEGER NOT NULL REFERENCES users(id), started_at INTEGER NOT NULL,
      expires_at INTEGER NOT NULL, submitted_at INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS group_links(
      id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INTEGER NOT NULL REFERENCES users(id),
      chat_id INTEGER NOT NULL UNIQUE, chat_title TEXT NOT NULL DEFAULT 'Telegram group', linked_at INTEGER NOT NULL)""")
    c.commit()
    return c

def telegram_user():
    raw = request.headers.get("X-Telegram-Init-Data", "")
    if not raw or not BOT_TOKEN:
        return None
    try:
        values = dict(parse_qsl(raw, keep_blank_values=True))
        received = values.pop("hash", "")
        auth_date = int(values.get("auth_date", "0"))
        if not received or abs(int(time.time()) - auth_date) > 86400:
            return None
        data_check = "\n".join(f"{k}={v}" for k,v in sorted(values.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received):
            return None
        user = json.loads(values.get("user", "{}"))
        if not user.get("id"):
            return None
        return user
    except Exception:
        logging.exception("Telegram initData validation failed")
        return None

def require_user():
    tg = telegram_user()
    if not tg:
        return None, (jsonify(error="Telegram orqali oching yoki sessiya tasdiqlanmadi."), 401)
    c = db()
    row = c.execute("SELECT * FROM users WHERE telegram_id=?", (tg["id"],)).fetchone()
    c.close()
    return (dict(row) if row else None), None

def fail(message, status=400):
    return jsonify(error=message), status

@app.get("/")
def index():
    return send_from_directory("webapp", "index.html")

@app.get("/features.js")
def feature_assets():
    return send_from_directory("webapp", "features.js", mimetype="application/javascript")

@app.get("/health")
def health():
    return jsonify(status="ok", app="English Game bot", version="miniapp-mvp")

@app.get("/api/me")
def me():
    user, error = require_user()
    if error: return error
    if not user: return fail("Profil topilmadi", 404)
    return jsonify(user={"name":user["full_name"],"username":("@"+user["username"].lstrip("@")) if user["username"] else "",
                         "role":user["role"],"photo_url":user["photo_url"],"bio":user.get("bio",""),"level":user.get("english_level","B1 — Intermediate")})

@app.post("/api/profile")
def save_profile():
    tg = telegram_user()
    if not tg: return fail("Telegram sessiyasi tasdiqlanmadi.", 401)
    data = request.get_json(silent=True) or {}
    role, name = data.get("role"), str(data.get("name","")).strip()[:80]
    username = str(data.get("username") or tg.get("username") or "").strip().lstrip("@")[:40]
    if role not in ("teacher","student") or not name: return fail("Rol yoki ism noto‘g‘ri.")
    c = db()
    existing = c.execute("SELECT id,role FROM users WHERE telegram_id=?", (tg["id"],)).fetchone()
    if existing and existing["role"] != role:
        c.close(); return fail("Profil roli oldin tanlangan. O‘zgartirish uchun administratorga murojaat qiling.", 403)
    if role == "student":
        code = str(data.get("invite_code","")).strip().upper()
        inv = c.execute("SELECT i.class_id FROM invitations i WHERE i.code=? AND i.active=1", (code,)).fetchone()
        if not inv: c.close(); return fail("Taklifnoma kodi noto‘g‘ri yoki faol emas.", 403)
    c.execute("""INSERT INTO users(telegram_id,role,full_name,username,photo_url,created_at)
      VALUES(?,?,?,?,?,?) ON CONFLICT(telegram_id) DO UPDATE SET full_name=excluded.full_name,username=excluded.username""",
      (tg["id"],role,name,username,tg.get("photo_url"),int(time.time())))
    uid=c.execute("SELECT id FROM users WHERE telegram_id=?", (tg["id"],)).fetchone()["id"]
    if role == "student":
        c.execute("INSERT OR IGNORE INTO class_members(class_id,student_id,joined_at) VALUES(?,?,?)",
                  (inv["class_id"],uid,int(time.time())))
    c.commit()
    row=c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    c.close()
    return jsonify(user={"name":row["full_name"],"username":("@"+row["username"]) if row["username"] else "",
                         "role":row["role"],"photo_url":row["photo_url"],"bio":row["bio"],"level":row["english_level"]})


@app.post("/api/profile/update")
def update_profile():
    user,error=require_user()
    if error:return error
    if not user:return fail("Profil topilmadi",404)
    data=request.get_json(silent=True) or {}
    name=str(data.get("name","")).strip()[:80]
    bio=str(data.get("bio","")).strip()[:240]
    level=str(data.get("level","B1 — Intermediate")).strip()[:40]
    allowed={"A1 — Beginner","A2 — Elementary","B1 — Intermediate","B2 — Upper-Intermediate","C1 — Advanced","C2 — Proficiency"}
    if not name:return fail("Ism va familiyani kiriting.")
    if level not in allowed:return fail("Daraja noto‘g‘ri.")
    c=db()
    c.execute("UPDATE users SET full_name=?,bio=?,english_level=? WHERE id=?",(name,bio,level,user["id"]))
    row=c.execute("SELECT full_name,username,role,photo_url,bio,english_level FROM users WHERE id=?",(user["id"],)).fetchone()
    c.commit();c.close()
    return jsonify(user={"name":row["full_name"],"username":("@"+row["username"]) if row["username"] else "", "role":row["role"],"photo_url":row["photo_url"],"bio":row["bio"],"level":row["english_level"]})

@app.post("/api/support")
def create_support_request():
    user,error=require_user()
    if error:return error
    if not user:return fail("Profil topilmadi",404)
    data=request.get_json(silent=True) or {}
    category=str(data.get("category","Boshqa")).strip()[:60]
    message=str(data.get("message","")).strip()[:1500]
    if len(message)<8:return fail("Xabar juda qisqa.")
    c=db()
    c.execute("INSERT INTO support_requests(user_id,category,message,created_at) VALUES(?,?,?,?)",(user["id"],category,message,int(time.time())))
    ticket_id=c.execute("SELECT last_insert_rowid()").fetchone()[0]
    c.commit();c.close()
    return jsonify(ok=True,ticket_id="EG-"+str(ticket_id).zfill(6))


@app.post("/api/ai-generate")
def ai_generate():
    user,error=require_user()
    if error:return error
    if not user or user["role"]!="teacher":return fail("Gemini orqali testni faqat ustoz yaratishi mumkin.",403)
    if not GEMINI_API_KEY:return fail("Gemini API kaliti Render’da sozlanmagan.",503)
    data=request.get_json(silent=True) or {}
    topic=str(data.get("topic","")).strip()[:180]
    level=str(data.get("level","B1")).strip()[:8]
    try: count=max(5,min(20,int(data.get("count",10))))
    except (TypeError,ValueError): count=10
    test_type=str(data.get("type","mixed")).strip()[:30]
    notes=str(data.get("notes","")).strip()[:300]
    if not topic:return fail("Test mavzusini kiriting.")
    prompt=("Create an English language multiple-choice test. Topic: {0}. CEFR level: {1}. "
            "Question type: {2}. Number of questions: exactly {3}. Additional teacher instructions: {4}. "
            "Return ONLY valid JSON with keys title and questions. Each question must have question (string), options (array of exactly 4 strings), answer (integer 0-3), explanation (short string). "
            "All questions, options and explanations must be in English. Ensure one unambiguously correct answer, plausible distractors, age-appropriate classroom content, and no duplicate questions."
            ).format(topic,level,test_type,count,notes or "None")
    url="https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent".format(GEMINI_MODEL)
    try:
        response=requests.post(url,headers={"x-goog-api-key":GEMINI_API_KEY,"Content-Type":"application/json"},
          json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"temperature":0.45,"responseMimeType":"application/json","maxOutputTokens":7000}},timeout=(8,70))
        if response.status_code>=400:
            logging.error("Gemini API returned HTTP %s",response.status_code)
            if response.status_code==429:
                return fail("Gemini so‘rovlar limiti vaqtincha tugadi. Biroz kutib qayta urinib ko‘ring.",503)
            if response.status_code in (401,403):
                return fail("Gemini API kalitini Google AI Studio’da tekshirish kerak.",503)
            return fail("Gemini xizmati vaqtincha javob bermadi. Keyinroq qayta urinib ko‘ring.",503)
        payload=response.json()
        candidates=payload.get("candidates") or []
        if not candidates or not candidates[0].get("content",{}).get("parts"):
            logging.warning("Gemini returned no text candidate; finishReason=%s", (candidates[0].get("finishReason") if candidates else "no_candidates"))
            return fail("Gemini savollarni tayyorlay olmadi. Mavzu yoki savollar sonini o‘zgartirib ko‘ring.",503)
        text_out=candidates[0]["content"]["parts"][0]["text"].strip()
        if text_out.startswith("```"):
            text_out=text_out.replace("```json","",1).replace("```","").strip()
        generated=json.loads(text_out)
        questions=generated.get("questions",[])
        if not isinstance(questions,list) or not 1<=len(questions)<=20:raise ValueError("Invalid question list")
        clean=[]
        for q in questions:
            opts=q.get("options",[]);ans=q.get("answer")
            if not isinstance(opts,list) or len(opts)!=4 or ans not in (0,1,2,3) or not str(q.get("question","")).strip():continue
            clean.append({"question":str(q["question"])[:500],"options":[str(x)[:250] for x in opts],"answer":ans,"explanation":str(q.get("explanation",""))[:500]})
        if not clean:raise ValueError("No valid questions")
        return jsonify(test={"title":str(generated.get("title") or topic)[:120],"subject":"English","questions":clean})
    except requests.Timeout:
        logging.warning("Gemini request timed out")
        return fail("Gemini javobi uzoq kutildi. Savollar sonini kamaytirib qayta urinib ko‘ring.",504)
    except requests.RequestException:
        logging.exception("Gemini network request failed")
        return fail("Gemini serveriga ulanib bo‘lmadi. Birozdan keyin qayta urinib ko‘ring.",503)
    except (KeyError,ValueError,TypeError):
        logging.exception("Gemini response parsing failed")
        return fail("Gemini javobi noto‘g‘ri formatda keldi. Qayta urinib ko‘ring.",503)

@app.post("/api/invites")
def create_invite():
    user,error=require_user()
    if error:return error
    if not user or user["role"]!="teacher":return fail("Faqat ustoz taklifnoma yaratishi mumkin.",403)
    name=str((request.get_json(silent=True) or {}).get("class_name","")).strip()[:80]
    if not name:return fail("Sinf nomini kiriting.")
    c=db()
    c.execute("INSERT INTO classes(teacher_id,name,created_at) VALUES(?,?,?)",(user["id"],name,int(time.time())))
    cid=c.execute("SELECT last_insert_rowid()").fetchone()[0]
    alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code="EG-"+''.join(secrets.choice(alphabet) for _ in range(6))
    c.execute("INSERT INTO invitations(class_id,code,created_at) VALUES(?,?,?)",(cid,code,int(time.time())))
    c.commit();c.close()
    return jsonify(code=code,class_name=name,class_id=cid)

@app.post("/api/manual-tests")
def manual_test():
    user,error=require_user()
    if error:return error
    if not user or user["role"]!="teacher":return fail("Testni faqat ustoz yarata oladi.",403)
    data=request.get_json(silent=True) or {}
    title=str(data.get("title","")).strip()[:120]
    subject="English"
    visibility=data.get("visibility","private")
    class_id=data.get("class_id")
    try: duration_minutes=max(0,min(180,int(data.get("duration_minutes",0))))
    except (TypeError,ValueError): duration_minutes=0
    if class_id:
        try: class_id=int(class_id)
        except (TypeError,ValueError): return fail("Sinf tanlovi noto‘g‘ri.")
        check=db()
        owned=check.execute("SELECT id FROM classes WHERE id=? AND teacher_id=?",(class_id,user["id"])).fetchone()
        check.close()
        if not owned:return fail("Bu sinf sizga tegishli emas.",403)
    questions=data.get("questions",[])
    if not title:return fail("Test nomini kiriting.")
    if visibility not in ("public","private"):return fail("Test turi noto‘g‘ri.")
    if not isinstance(questions,list) or not 1<=len(questions)<=50:return fail("1 dan 50 tagacha savol kiriting.")
    for q in questions:
        if not isinstance(q,dict) or not str(q.get("question","")).strip() or not isinstance(q.get("options"),list) or len(q["options"])!=4 or not all(str(x).strip() for x in q["options"]) or q.get("answer") not in (0,1,2,3):
            return fail("Har bir savolda savol matni, 4 ta javob va to‘g‘ri javob bo‘lishi kerak.")
    c=db()
    c.execute("INSERT INTO tests(teacher_id,class_id,title,subject,visibility,questions,created_at,duration_minutes) VALUES(?,?,?,?,?,?,?,?)",(user["id"],class_id,title,subject,visibility,json.dumps(questions,ensure_ascii=False),int(time.time()),duration_minutes))
    test_id=c.execute("SELECT last_insert_rowid()").fetchone()[0]
    c.commit();c.close()
    return jsonify(test={"id":test_id,"title":title,"subject":subject,"visibility":visibility,"class_id":class_id,"duration_minutes":duration_minutes,"questions":questions})
@app.get("/api/tests")
def list_tests():
    user,error=require_user()
    if error:return error
    if not user:return fail("Avval Telegram orqali profil yarating.",401)
    c=db()
    rows=c.execute("""SELECT t.id,t.title,t.subject,t.visibility,t.created_at,t.duration_minutes,
      (SELECT COUNT(*) FROM class_members m WHERE m.class_id=t.class_id) AS students
      FROM tests t WHERE t.visibility='public' OR t.teacher_id=? OR
      t.class_id IN (SELECT class_id FROM class_members WHERE student_id=?)
      ORDER BY t.id DESC LIMIT 100""",(user["id"],user["id"])).fetchall()
    out=[]
    for row in rows:
        item=dict(row)
        qrow=c.execute("SELECT questions FROM tests WHERE id=?",(row["id"],)).fetchone()
        try:item["question_count"]=len(json.loads(qrow["questions"]))
        except Exception:item["question_count"]=0
        out.append(item)
    c.close()
    return jsonify(tests=out)

@app.get("/api/tests/<int:test_id>")
def get_test(test_id):
    user,error=require_user()
    if error:return error
    if not user:return fail("Profil topilmadi",404)
    c=db()
    row=c.execute("""SELECT * FROM tests WHERE id=? AND
      (teacher_id=? OR visibility='public' OR class_id IN
       (SELECT class_id FROM class_members WHERE student_id=?))""",
      (test_id,user["id"],user["id"])).fetchone()
    c.close()
    if not row:return fail("Test topilmadi yoki sizga ruxsat berilmagan.",404)
    try:questions=json.loads(row["questions"])
    except (TypeError,ValueError):return fail("Test savollari buzilgan.",500)
    safe=[{"question":q.get("question",""),"options":q.get("options",[])} for q in questions]
    return jsonify(test={"id":row["id"],"title":row["title"],"subject":"English","duration_minutes":row["duration_minutes"],"questions":safe})

@app.post("/api/tests/<int:test_id>/submit")
def submit_test(test_id):
    user,error=require_user()
    if error:return error
    if not user:return fail("Profil topilmadi",404)
    data=request.get_json(silent=True) or {}
    answers=data.get("answers",[])
    c=db()
    row=c.execute("""SELECT * FROM tests WHERE id=? AND
      (teacher_id=? OR visibility='public' OR class_id IN
       (SELECT class_id FROM class_members WHERE student_id=?))""",
      (test_id,user["id"],user["id"])).fetchone()
    if not row:c.close();return fail("Test topilmadi yoki ruxsat yo‘q.",404)
    try:questions=json.loads(row["questions"])
    except (TypeError,ValueError):c.close();return fail("Test savollari buzilgan.",500)
    duration=int(row["duration_minutes"] or 0)
    session=c.execute("SELECT * FROM test_sessions WHERE test_id=? AND student_id=? AND submitted_at IS NULL ORDER BY started_at DESC LIMIT 1",(test_id,user["id"])).fetchone()
    if duration>0 and (not session or int(time.time())>session["expires_at"]):
        c.close();return fail("Test vaqti tugagan yoki test boshlanmagan.",410)
    if not isinstance(answers,list):c.close();return fail("Javoblar formati noto‘g‘ri.")
    answers=answers[:len(questions)]
    answers=[a if isinstance(a,int) and a in (0,1,2,3) else -1 for a in answers]
    answers += [-1]*(len(questions)-len(answers))
    score=sum(1 for i,q in enumerate(questions) if answers[i]==q.get("answer"))
    total=len(questions)
    c.execute("INSERT INTO attempts(test_id,student_id,score,total,answers,completed_at) VALUES(?,?,?,?,?,?)",
      (test_id,user["id"],score,total,json.dumps(answers),int(time.time())))
    if session:c.execute("UPDATE test_sessions SET submitted_at=? WHERE id=?",(int(time.time()),session["id"]))
    c.commit();c.close()
    review=[]
    for i,q in enumerate(questions):
        opts=q.get("options",[])
        review.append({"question":q.get("question",""),"selected":answers[i],
          "correct":q.get("answer"),"correct_text":opts[q.get("answer",0)] if len(opts)>q.get("answer",0) else "",
          "explanation":q.get("explanation",""),"is_correct":answers[i]==q.get("answer")})
    return jsonify(result={"score":score,"total":total,"percent":round(score*100/total) if total else 0,"review":review})

@app.get("/api/attempts")
def list_attempts():
    user,error=require_user()
    if error:return error
    if not user:return fail("Profil topilmadi",404)
    c=db()
    rows=c.execute("""SELECT a.id,a.score,a.total,a.completed_at,t.title
      FROM attempts a JOIN tests t ON t.id=a.test_id
      WHERE a.student_id=? ORDER BY a.id DESC LIMIT 30""",(user["id"],)).fetchall()
    c.close()
    return jsonify(attempts=[dict(x) for x in rows])


@app.get("/api/classes")
def list_classes():
    user,error=require_user()
    if error:return error
    c=db()
    if user["role"]=="teacher":
        rows=c.execute("""SELECT cl.id,cl.name,cl.created_at,
          (SELECT COUNT(*) FROM class_members m WHERE m.class_id=cl.id) AS member_count,
          (SELECT code FROM invitations i WHERE i.class_id=cl.id AND i.active=1 ORDER BY i.id DESC LIMIT 1) AS invite_code
          FROM classes cl WHERE cl.teacher_id=? ORDER BY cl.id DESC""",(user["id"],)).fetchall()
    else:
        rows=c.execute("""SELECT cl.id,cl.name,cl.created_at,u.full_name AS teacher_name,
          (SELECT COUNT(*) FROM class_members m WHERE m.class_id=cl.id) AS member_count
          FROM classes cl JOIN class_members mine ON mine.class_id=cl.id
          JOIN users u ON u.id=cl.teacher_id WHERE mine.student_id=? ORDER BY cl.id DESC""",(user["id"],)).fetchall()
    c.close()
    return jsonify(classes=[dict(x) for x in rows])

@app.get("/api/classes/<int:class_id>/members")
def class_members(class_id):
    user,error=require_user()
    if error:return error
    c=db()
    allowed=c.execute("""SELECT cl.id FROM classes cl WHERE cl.id=? AND
      (cl.teacher_id=? OR EXISTS(SELECT 1 FROM class_members m WHERE m.class_id=cl.id AND m.student_id=?))""",
      (class_id,user["id"],user["id"])).fetchone()
    if not allowed:c.close();return fail("Sinf topilmadi yoki ruxsat yo‘q.",403)
    now=int(time.time())
    rows=c.execute("""SELECT u.id,u.full_name,u.username,u.photo_url,u.last_seen_at,
      CASE WHEN u.last_seen_at>=? THEN 1 ELSE 0 END AS online
      FROM class_members m JOIN users u ON u.id=m.student_id
      WHERE m.class_id=? ORDER BY online DESC,u.full_name COLLATE NOCASE""",(now-120,class_id)).fetchall()
    c.close()
    return jsonify(members=[dict(x) for x in rows],online=sum(1 for x in rows if x["online"]),offline=sum(1 for x in rows if not x["online"]))

@app.post("/api/presence")
def update_presence():
    user,error=require_user()
    if error or not user:
        return jsonify(ok=True,online=False,authenticated=False)
    c=db()
    c.execute("UPDATE users SET last_seen_at=? WHERE id=?",(int(time.time()),user["id"]))
    c.commit();c.close()
    return jsonify(ok=True,online=True,authenticated=True)

@app.post("/api/tests/<int:test_id>/start")
def start_timed_test(test_id):
    user,error=require_user()
    if error:return error
    c=db()
    row=c.execute("""SELECT * FROM tests WHERE id=? AND
      (teacher_id=? OR visibility='public' OR class_id IN
       (SELECT class_id FROM class_members WHERE student_id=?))""",
      (test_id,user["id"],user["id"])).fetchone()
    if not row:c.close();return fail("Test topilmadi yoki ruxsat yo‘q.",404)
    duration=int(row["duration_minutes"] or 0)
    now=int(time.time())
    old=c.execute("SELECT * FROM test_sessions WHERE test_id=? AND student_id=? AND submitted_at IS NULL ORDER BY started_at DESC LIMIT 1",(test_id,user["id"])).fetchone()
    if old and now<=old["expires_at"]:
        c.close()
        return jsonify(started_at=old["started_at"],expires_at=old["expires_at"],remaining_seconds=max(0,old["expires_at"]-now),duration_minutes=duration)
    if old and now>old["expires_at"]:
        c.execute("UPDATE test_sessions SET submitted_at=? WHERE id=?",(now,old["id"]))
        c.commit();c.close();return fail("Bu test uchun ajratilgan vaqt tugagan.",410)
    expires=now+duration*60 if duration else now+86400
    c.execute("INSERT INTO test_sessions(test_id,student_id,started_at,expires_at) VALUES(?,?,?,?)",(test_id,user["id"],now,expires))
    c.commit();c.close()
    return jsonify(started_at=now,expires_at=expires,remaining_seconds=duration*60 if duration else 0,duration_minutes=duration)

def tg_call(method, payload):
    if not BOT_TOKEN: return {"ok":False,"description":"BOT_TOKEN missing"}
    try:
        r=requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",json=payload,timeout=20)
        data=r.json()
        if not data.get("ok"): logging.warning("Telegram %s failed: %s",method,data.get("description","unknown"))
        return data
    except Exception:
        logging.exception("Telegram API call failed: %s",method)
        return {"ok":False,"description":"Telegram API connection failed"}

@app.post("/hook")
def webhook():
    if not WEBHOOK_SECRET or request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
        abort(403)
    update=request.get_json(silent=True) or {}
    msg=update.get("message") or {}
    txt=(msg.get("text") or "").strip()
    chat_obj=msg.get("chat") or {}
    chat=chat_obj.get("id")
    sender=(msg.get("from") or {})
    sender_id=sender.get("id")
    chat_type=chat_obj.get("type","")
    if not chat or not txt: return "ok"
    if txt.startswith("/start") and chat_type=="private" and WEBAPP_URL:
        tg_call("sendMessage",{"chat_id":chat,"text":"🎓 English Game bot — AI ta’lim platformasi. Ilovani ochish uchun tugmani bosing.","reply_markup":{"inline_keyboard":[[{"text":"🚀 Ilovani ochish","web_app":{"url":WEBAPP_URL}}]]}})
        return "ok"
    command=txt.split()[0].split("@")[0].lower()
    if command=="/eg_help":
        tg_call("sendMessage",{"chat_id":chat,"text":"🎓 English Game guruh buyruqlari:\\n/eg_setgroup — guruhni ustoz profilingizga bog‘lash\\n/eg_test ID — vaqtli test yuborish\\n/eg_help — yordam"})
        return "ok"
    if command=="/eg_setgroup":
        if chat_type not in ("group","supergroup"):
            tg_call("sendMessage",{"chat_id":chat,"text":"Bu buyruqni Telegram guruhining ichida yuboring."})
            return "ok"
        c=db()
        teacher=c.execute("SELECT id,role FROM users WHERE telegram_id=?",(sender_id,)).fetchone()
        if not teacher or teacher["role"]!="teacher":
            c.close(); tg_call("sendMessage",{"chat_id":chat,"text":"Avval Mini App’da ustoz profilini yarating, so‘ng qayta urinib ko‘ring."}); return "ok"
        title=str(chat_obj.get("title") or "Telegram group")[:120]
        c.execute("INSERT INTO group_links(teacher_id,chat_id,chat_title,linked_at) VALUES(?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET teacher_id=excluded.teacher_id,chat_title=excluded.chat_title,linked_at=excluded.linked_at",(teacher["id"],chat,title,int(time.time())))
        c.commit(); c.close()
        tg_call("sendMessage",{"chat_id":chat,"text":"✅ Guruh ustoz profilingizga bog‘landi! Test yuborish uchun /eg_test TEST_ID buyrug‘idan foydalaning. /eg_help"}); return "ok"
    if command=="/eg_test":
        if chat_type not in ("group","supergroup"):
            tg_call("sendMessage",{"chat_id":chat,"text":"Vaqtli testni guruh ichida boshlang."}); return "ok"
        parts=txt.split()
        if len(parts)<2 or not parts[1].isdigit():
            tg_call("sendMessage",{"chat_id":chat,"text":"Foydalanish: /eg_test TEST_ID"}); return "ok"
        c=db()
        teacher=c.execute("SELECT id,role FROM users WHERE telegram_id=?",(sender_id,)).fetchone()
        link=c.execute("SELECT teacher_id FROM group_links WHERE chat_id=?",(chat,)).fetchone()
        if not teacher or teacher["role"]!="teacher" or not link or link["teacher_id"]!=teacher["id"]:
            c.close(); tg_call("sendMessage",{"chat_id":chat,"text":"⛔ Guruh sizning ustoz profilingizga bog‘lanmagan yoki buyruqni boshqa odam yubordi. Avval /eg_setgroup yuboring."}); return "ok"
        test=c.execute("SELECT id,title,questions,duration_minutes FROM tests WHERE id=? AND teacher_id=?",(int(parts[1]),teacher["id"])).fetchone(); c.close()
        if not test:
            tg_call("sendMessage",{"chat_id":chat,"text":"Test topilmadi. Test ID raqamini tekshiring."}); return "ok"
        try: questions=json.loads(test["questions"])
        except Exception: questions=[]
        if not questions:
            tg_call("sendMessage",{"chat_id":chat,"text":"Test savollari topilmadi."}); return "ok"
        duration=int(test["duration_minutes"] or 0)
        if duration<=0:
            tg_call("sendMessage",{"chat_id":chat,"text":"Guruh testi uchun test yaratishda 5 yoki 10 daqiqa vaqt belgilang."}); return "ok"
        seconds=min(600,max(30,duration*60))
        tg_call("sendMessage",{"chat_id":chat,"text":"🚀 ENGLISH GAME — GROUP QUIZ\\n📝 "+test["title"]+"\\n❓ Savollar: "+str(len(questions))+"\\n⏳ Vaqt: "+str(max(1,seconds//60))+" daqiqa\\n\\nHar bir savol Telegram Quiz shaklida yuboriladi va vaqt tugaganda yopiladi."})
        sent=0
        for index,q in enumerate(questions,1):
            options=q.get("options",[]); answer=q.get("answer")
            if len(options)!=4 or answer not in (0,1,2,3): continue
            result=tg_call("sendPoll",{"chat_id":chat,"question":str(index)+"/"+str(len(questions))+" · "+str(q.get("question",""))[:280],"options":[{"text":str(x)[:100]} for x in options],"type":"quiz","correct_option_id":answer,"is_anonymous":False,"open_period":seconds})
            if result.get("ok"): sent+=1
        tg_call("sendMessage",{"chat_id":chat,"text":"✅ "+str(sent)+" ta savol yuborildi. Telegram natijalarni har bir savol bo‘yicha ko‘rsatadi."}); return "ok"
    return "ok"
if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.getenv("PORT","10000")))
