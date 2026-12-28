"""Minimal persistent state: no names, phones, handles or full chat logs."""
import sqlite3
import time
from datetime import datetime, timezone

def day():
    return datetime.now(timezone.utc).date().isoformat()

class Store:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS member (uid INTEGER PRIMARY KEY, favourite TEXT NOT NULL DEFAULT '', joined INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback (uid INTEGER NOT NULL REFERENCES member(uid) ON DELETE CASCADE,
            work TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('read','like','no')), PRIMARY KEY(uid,work));
        CREATE TABLE IF NOT EXISTS presented (uid INTEGER NOT NULL REFERENCES member(uid) ON DELETE CASCADE,
            work TEXT NOT NULL, PRIMARY KEY(uid,work));
        CREATE TABLE IF NOT EXISTS quota (day TEXT NOT NULL, uid INTEGER NOT NULL, count INTEGER NOT NULL,
            PRIMARY KEY(day,uid));
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        self.db.commit()
    def close(self): self.db.close()
    def has(self,uid): return self.db.execute("SELECT 1 FROM member WHERE uid=?",(uid,)).fetchone() is not None
    def join(self,uid,limit):
        with self.db:
            if self.has(uid):return True
            if self.db.execute("SELECT count(*) FROM member").fetchone()[0]>=limit:return False
            self.db.execute("INSERT INTO member(uid,joined) VALUES(?,?)",(uid,int(time.time())))
        return True
    def favourite(self,uid):
        r=self.db.execute("SELECT favourite FROM member WHERE uid=?",(uid,)).fetchone()
        return r[0] if r else ""
    def set_favourite(self,uid,text):
        with self.db:self.db.execute("UPDATE member SET favourite=? WHERE uid=?",(text,uid))
    def feedback(self,uid):
        return dict(self.db.execute("SELECT work,state FROM feedback WHERE uid=? ORDER BY work",(uid,)))
    def present(self,uid,works):
        with self.db:self.db.executemany("INSERT OR IGNORE INTO presented VALUES(?,?)",[(uid,w) for w in works])
    def vote(self,uid,work,state):
        if state not in {"read","like","no"}:return False
        if not self.db.execute("SELECT 1 FROM presented WHERE uid=? AND work=?",(uid,work)).fetchone():return False
        with self.db:self.db.execute("INSERT INTO feedback VALUES(?,?,?) ON CONFLICT(uid,work) DO UPDATE SET state=excluded.state",(uid,work,state))
        return True
    def forget(self,uid):
        # Keep daily usage counters until the next UTC day to prevent reset-based quota abuse;
        # remove taste/history and membership. Counters contain only id and number.
        with self.db:self.db.execute("DELETE FROM member WHERE uid=?",(uid,))
    def reserve(self,uid,per_user,total):
        d=day()
        with self.db:
            self.db.execute("DELETE FROM quota WHERE day<>?",(d,))
            n=self.db.execute("SELECT count FROM quota WHERE day=? AND uid=?",(d,uid)).fetchone()
            overall=self.db.execute("SELECT coalesce(sum(count),0) FROM quota WHERE day=?",(d,)).fetchone()[0]
            if (n and n[0]>=per_user) or overall>=total:return False
            self.db.execute("INSERT INTO quota VALUES(?,?,1) ON CONFLICT(day,uid) DO UPDATE SET count=count+1",(d,uid))
        return True
    def offset(self):
        r=self.db.execute("SELECT value FROM meta WHERE key='offset'").fetchone()
        return int(r[0]) if r else None
    def claim(self,update_id):
        # Mark before external actions. If the process crashes, no ambiguous resend.
        old=self.offset()
        if old is not None and update_id<old:return False
        with self.db:self.db.execute("INSERT INTO meta VALUES('offset',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(update_id+1),))
        return True
