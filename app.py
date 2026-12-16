import os, sqlite3, json, logging
from flask import Flask, request, abort
import requests

logging.basicConfig(level=logging.INFO)
app = Flask(__name__)
TOKEN = os.getenv("BOT_TOKEN", "")
PIN = os.getenv("CLASS_PIN", "")
SECRET = os.getenv("WEBHOOK_SECRET", "")
DB = os.getenv("DB_PATH", "game.db")
API = f"https://api.telegram.org/bot{TOKEN}" if TOKEN else ""
TEAMS = ["RED", "BLUE", "GREEN", "YELLOW"]
ROUNDS = {
 "start": ("🎮 O‘yin boshlandi! 4 jamoaga bo‘lining: Red, Blue, Green, Yellow.", "Start"),
 "teams": ("👥 Jamoalar: 🔴 Red • 🔵 Blue • 🟢 Green • 🟡 Yellow. Har jamoada taxminan 7–8 o‘quvchi.", "Teams"),
 "quiz": ("🧠 ENGLISH QUIZ — 10 ta savol. Har to‘g‘ri javob uchun /add TEAM 10 buyrug‘i bilan ball qo‘shing.", "English Quiz"),
 "yesno": ("🚫 DON’T SAY YES OR NO — 4 daqiqa. Javob berishda YES yoki NO demang!", "Yes/No"),
 "mime": ("🎭 MIME CHALLENGE — 5 daqiqa. So‘z yoki iborani gapirmasdan ko‘rsating.", "Mime"),
 "last": ("🔤 LAST LETTER — 5 daqiqa. Oldingi so‘zning oxirgi harfi bilan yangi inglizcha so‘z ayting.", "Last Letter"),
 "fast": ("⚡ FAST ANSWER — 5 daqiqa. Savollarga imkon qadar tez va to‘g‘ri javob bering.", "Fast Answer"),
 "final": ("🏆 SUPER FINAL — 4 daqiqa. Eng kuchli jamoalar finalda bellashadi!", "Super Final"),
 "score": ("📊 Joriy hisob:", "Live Score"),
 "admin": ("🔒 ADMIN PANEL\nBall qo‘shish: /add RED 10\nHisobni nolga tushirish: /reset", "Admin")
}

def conn():
 c=sqlite3.connect(DB)
 c.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), host INTEGER, unlocked INTEGER DEFAULT 0, round TEXT DEFAULT '')")
 c.execute("INSERT OR IGNORE INTO settings(id) VALUES(1)")
 c.execute("CREATE TABLE IF NOT EXISTS scores (team TEXT PRIMARY KEY, points INTEGER NOT NULL DEFAULT 0)")
 for t in TEAMS: c.execute("INSERT OR IGNORE INTO scores(team,points) VALUES(?,0)",(t,))
 c.commit()
 return c

def get_settings():
 c=conn(); row=c.execute("SELECT host,unlocked,round FROM settings WHERE id=1").fetchone(); c.close()
 return {"host":row[0],"unlocked":row[1],"round":row[2]}

def set_settings(host=None, unlocked=None, round_name=None):
 s=get_settings(); c=conn()
 c.execute("UPDATE settings SET host=?,unlocked=?,round=? WHERE id=1",(s["host"] if host is None else host,s["unlocked"] if unlocked is None else unlocked,s["round"] if round_name is None else round_name))
 c.commit(); c.close()

def api(method, payload):
 if not API: return {}
 r=requests.post(API+"/"+method,json=payload,timeout=15); r.raise_for_status(); return r.json()

def send(chat,text,keyboard=None):
 p={"chat_id":chat,"text":text}
 if keyboard: p["reply_markup"]={"inline_keyboard":keyboard}
 api("sendMessage",p)

def keyboard():
 return [
  [{"text":"🎮 Start Game","callback_data":"start"},{"text":"👥 Teams","callback_data":"teams"}],
  [{"text":"🧠 English Quiz","callback_data":"quiz"},{"text":"🚫 Yes / No","callback_data":"yesno"}],
  [{"text":"🎭 Mime Challenge","callback_data":"mime"},{"text":"🔤 Last Letter","callback_data":"last"}],
  [{"text":"⚡ Fast Answer","callback_data":"fast"},{"text":"🏆 Super Final","callback_data":"final"}],
  [{"text":"📊 Live Score","callback_data":"score"},{"text":"🔒 Admin Panel","callback_data":"admin"}]
 ]

def score_text():
 c=conn(); rows=c.execute("SELECT team,points FROM scores ORDER BY points DESC").fetchall(); c.close()
 icons={"RED":"🔴","BLUE":"🔵","GREEN":"🟢","YELLOW":"🟡"}
 return "📊 LIVE SCORE\n"+"\n".join(f"{icons[t]} {t.title()}: {p} ball" for t,p in rows)

@app.get("/")
def health(): return "English Game Bot is running."

@app.post("/hook")
def webhook():
 if not SECRET or request.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET: abort(403)
 update=request.get_json(silent=True) or {}
 msg=update.get("message")
 if msg:
  chat=msg["chat"]["id"]; uid=msg["from"]["id"]; txt=msg.get("text","").strip()
  if msg["chat"].get("type") != "private":
   send(chat,"O‘yin faqat boshlovchining shaxsiy bot chatida boshqariladi."); return "ok"
  s=get_settings()
  if txt=="/start":
   send(chat,"👋 English Game Bot — Classroom Edition\nSinf PIN-kodini kiriting. Botni faqat boshlovchi boshqaradi."); return "ok"
  if not s["unlocked"]:
   if PIN and txt==PIN:
    set_settings(host=uid,unlocked=1)
    send(chat,"✅ PIN to‘g‘ri! Siz boshlovchisiz. O‘yinni boshqarish uchun menyu:",keyboard())
   else: send(chat,"⛔ PIN noto‘g‘ri. Qayta urinib ko‘ring.")
   return "ok"
  if uid!=s["host"]:
   send(chat,"⛔ Bu botni faqat boshlovchi boshqaradi."); return "ok"
  if txt=="/menu": send(chat,"🎮 Bosh menyu",keyboard())
  elif txt.lower().startswith("/add "):
   parts=txt.split()
   if len(parts)!=3 or parts[1].upper() not in TEAMS:
    send(chat,"Format: /add RED 10"); return "ok"
   try: points=int(parts[2])
   except ValueError: send(chat,"Ball butun son bo‘lishi kerak."); return "ok"
   if not -100<=points<=1000: send(chat,"Ball -100 dan 1000 gacha bo‘lishi kerak."); return "ok"
   c=conn(); c.execute("UPDATE scores SET points=MAX(0,points+?) WHERE team=?",(points,parts[1].upper())); c.commit(); c.close()
   send(chat,score_text(),keyboard())
  elif txt=="/reset":
   c=conn(); c.execute("UPDATE scores SET points=0"); c.commit(); c.close()
   send(chat,"♻️ Barcha jamoalar ballari nolga tushirildi.",keyboard())
  else: send(chat,"Menyudan bo‘lim tanlang yoki /menu yozing.",keyboard())
 query=update.get("callback_query")
 if query:
  uid=query["from"]["id"]; chat=query["message"]["chat"]["id"]; data=query.get("data","")
  s=get_settings()
  if uid!=s["host"] or not s["unlocked"]:
   api("answerCallbackQuery",{"callback_query_id":query["id"],"text":"Faqat boshlovchi boshqaradi."}); return "ok"
  if data=="score": send(chat,score_text(),keyboard())
  elif data in ROUNDS:
   message,name=ROUNDS[data]; set_settings(round_name=name); send(chat,message,keyboard())
  api("answerCallbackQuery",{"callback_query_id":query["id"]})
 return "ok"

if __name__=="__main__":
 app.run(host="0.0.0.0",port=int(os.getenv("PORT","10000")))
