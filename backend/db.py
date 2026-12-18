"""Banco SQLite (persistente) do Fut Rody Studio. Para produção basta apontar FUTRODY_DB para outro arquivo/volume;
a camada é isolada para trocar por Postgres/Supabase depois sem mudar a API."""
import json, sqlite3, threading, time
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE, pw_hash TEXT, salt TEXT, role TEXT DEFAULT 'user', created REAL);
CREATE TABLE IF NOT EXISTS tokens(token TEXT PRIMARY KEY, user_id INTEGER, created REAL, expires REAL, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS characters(user_id INTEGER, id TEXT, data TEXT, PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS usage(user_id INTEGER, day TEXT, kind TEXT, n REAL, PRIMARY KEY(user_id,day,kind));
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS series(id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT, memory TEXT, created REAL);
CREATE TABLE IF NOT EXISTS seasons(id INTEGER PRIMARY KEY, series_id INTEGER, number INTEGER, summary TEXT);
CREATE TABLE IF NOT EXISTS episodes(id INTEGER PRIMARY KEY, user_id INTEGER, series_id INTEGER, season INTEGER, number INTEGER,
  idea TEXT, duration_s INTEGER, quality TEXT, characters TEXT, extras INTEGER, scenario TEXT, plot TEXT, config TEXT, status TEXT, video TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS scenes(id INTEGER PRIMARY KEY, episode_id INTEGER, idx INTEGER, spec TEXT, hash TEXT, status TEXT, progress REAL, artifact TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, episode_id INTEGER, status TEXT, cancel INTEGER DEFAULT 0, created REAL, updated REAL, log TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS cache(hash TEXT PRIMARY KEY, artifact TEXT, created REAL);
"""
class DB:
    def __init__(self, path):
        self.c = sqlite3.connect(path, check_same_thread=False); self.c.row_factory = sqlite3.Row; self.lock = threading.RLock()
        with self.lock: self.c.executescript(SCHEMA); self.c.commit()
    def q(self, sql, a=()):
        with self.lock: return [dict(r) for r in self.c.execute(sql, a).fetchall()]
    def one(self, sql, a=()):
        r = self.q(sql, a); return r[0] if r else None
    def x(self, sql, a=()):
        with self.lock: cur = self.c.execute(sql, a); self.c.commit(); return cur.lastrowid
    def setting(self, k, default=None):
        r = self.one("SELECT v FROM settings WHERE k=?", (k,)); return json.loads(r["v"]) if r else default
    def set_setting(self, k, v): self.x("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))
