"""Durable session events and bounded local evidence."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time


class Journal:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = self.folder / "journal.sqlite3"
        with closing(self.connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS events (
                   id INTEGER PRIMARY KEY, timestamp REAL NOT NULL, session TEXT NOT NULL,
                   generation INTEGER NOT NULL, profile TEXT NOT NULL, action TEXT NOT NULL,
                   status TEXT NOT NULL, details TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS matches (
                   session TEXT NOT NULL, generation INTEGER NOT NULL, timestamp REAL NOT NULL,
                   profile TEXT NOT NULL, outcome TEXT NOT NULL, duration REAL NOT NULL,
                   reward INTEGER, details TEXT NOT NULL, PRIMARY KEY(session, generation)
                );
            """)

    def connect(self):
        return sqlite3.connect(self.db, timeout=3)

    def event(self, session, generation, profile, action, status, details):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO events(timestamp,session,generation,profile,action,status,details) VALUES(?,?,?,?,?,?,?)",
                       (time.time(), session, generation, profile, action, status, json.dumps(details)))
            if db.execute("SELECT last_insert_rowid()").fetchone()[0] % 100 == 0:
                db.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 20000)")

    def match(self, session, generation, profile, outcome, duration, reward, details):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO matches VALUES(?,?,?,?,?,?,?,?)",
                       (session, generation, time.time(), profile, outcome, duration, reward, json.dumps(details)))
            db.execute("DELETE FROM matches WHERE rowid NOT IN (SELECT rowid FROM matches ORDER BY rowid DESC LIMIT 2000)")

    def save_evidence(self, session, generation, frame):
        path = self.folder / f"{session}-{generation}-{frame.id}.png"
        frame.image.save(path)
        files = sorted(self.folder.glob("*.png"), key=lambda item: item.stat().st_mtime, reverse=True)
        for old in files[30:]:
            old.unlink(missing_ok=True)
        return path.name

    def history(self, limit=200):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM matches ORDER BY timestamp DESC LIMIT ?", (limit,))]

    def feed(self, session=None, limit=100):
        query = "SELECT * FROM events"
        args = []
        if session:
            query += " WHERE session=?"
            args.append(session)
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(query + " ORDER BY id DESC LIMIT ?", (*args, limit))]
