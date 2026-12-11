import os
import sqlite3
import time
from pathlib import Path

guild_id = int(os.getenv("GUILD_ID") or 0)

def open_store(server_id):
    global db, guild_id
    guild_id = server_id
    path = Path(os.getenv("DATA_DIR", "data")) / f"{server_id}.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, detail TEXT, sent INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY, ts INTEGER, room TEXT, reason TEXT, status TEXT, result TEXT DEFAULT '');
    """)

if guild_id:
    open_store(guild_id)

def log(kind, detail):
    with db:
        db.execute("DELETE FROM events WHERE ts < unixepoch()-604800")
        db.execute("INSERT INTO events(ts,kind,detail) VALUES(unixepoch(),?,?)", (kind, detail))

def propose():
    counts = dict(db.execute("SELECT kind,count(*) FROM events WHERE ts>=unixepoch()-86400 GROUP BY kind"))
    options = [
        (counts.get("voice_join", 0), "gaming-night", "دخول للفوكال", "voice"),
        (counts.get("join", 0), "introductions", "دخول للسيرفر", "text"),
        (counts.get("message", 0), "clip-of-the-day", "ميساج فالسيرفر", "text"),
    ]
    n, room, signal, kind = max(options, key=lambda x: x[0])
    if not n:
        return "باقي ما تسجل حتى نشاط كافي للاقتراح."
    reason = f"تسجلو {n} ديال {signal} فآخر 24 ساعة. اقتراحي نخلق {kind} channel سميتو {room}."
    with db:
        existing = db.execute("SELECT id FROM plans WHERE room=? AND status='pending' AND ts>=unixepoch()-86400 ORDER BY id DESC LIMIT 1", (room,)).fetchone()
        pid = existing[0] if existing else db.execute("INSERT INTO plans(ts,room,reason,status) VALUES(unixepoch(),?,?,'pending')", (room, reason)).lastrowid
    return f"#{pid} · {reason}"

def approve(pid):
    with db:
        db.execute("UPDATE plans SET status='queued' WHERE id=? AND status='pending' AND ts>=unixepoch()-86400", (pid,))
    return status(pid)

def status(pid):
    row = db.execute("SELECT room,status,result,ts FROM plans WHERE id=?", (pid,)).fetchone()
    if not row:
        return "اقتراح غير موجود"
    room, state, result, ts = row
    if state == "pending" and ts < time.time()-86400:
        state = "expired"
    return f"#{pid} · {room} · {state} {result}"

def recent():
    return "\n".join(f"<t:{ts}:t> {detail}" for ts, detail in db.execute("SELECT ts,detail FROM events ORDER BY id DESC LIMIT 10")) or "ما تسجل والو."
