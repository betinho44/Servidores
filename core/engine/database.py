# language: Python 3 — Database SQLite (user_cookies, sessions, temp_users,
# user_settings, user_stats)
import time
import json
import sqlite3
import threading
import contextlib
from concurrent.futures import ThreadPoolExecutor

from config.settings import Config, log
from core.engine.utils import Utils


class Database:
    def __init__(self, path):
        self.path = path
        self._init_lock = threading.Lock()
        self._wal_set = False
        self._local = threading.local()

    def _conn(self):
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            return conn
        conn = sqlite3.connect(self.path, timeout=15,
                               check_same_thread=False,
                               isolation_level=None)
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        if not self._wal_set:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                self._wal_set = True
            except Exception:
                pass
        self._local.conn = conn
        return conn

    @contextlib.contextmanager
    def _db(self):
        conn = self._conn()
        try:
            conn.execute("BEGIN")
        except sqlite3.Error:
            try:
                conn.close()
            except Exception:
                pass
            self._local.conn = None
            conn = self._conn()
            conn.execute("BEGIN")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise

    def init(self):
        with self._init_lock:
            with self._db() as conn:
                conn.execute("""CREATE TABLE IF NOT EXISTS user_cookies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
                    name TEXT, country TEXT, plan TEXT, email TEXT,
                    tier TEXT DEFAULT 'free', cookie_json TEXT NOT NULL,
                    saved_at INTEGER NOT NULL, expires_at INTEGER NOT NULL)""")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_user ON user_cookies(user_id)")
                cur = conn.execute("PRAGMA table_info(user_cookies)").fetchall()
                cols = {r[1] for r in cur}
                if 'tier' not in cols:
                    conn.execute("ALTER TABLE user_cookies ADD COLUMN tier TEXT DEFAULT 'free'")
                if 'cookie_hash' not in cols:
                    conn.execute("ALTER TABLE user_cookies ADD COLUMN cookie_hash TEXT DEFAULT ''")
                if 'used' not in cols:
                    conn.execute("ALTER TABLE user_cookies ADD COLUMN used INTEGER DEFAULT 0")
                if 'used_at' not in cols:
                    conn.execute("ALTER TABLE user_cookies ADD COLUMN used_at INTEGER DEFAULT 0")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_user_hash ON user_cookies(user_id, cookie_hash)")
                conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
                    user_id INTEGER NOT NULL, file_hash TEXT NOT NULL, mode TEXT NOT NULL,
                    cookie_json TEXT NOT NULL, last_index INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL, PRIMARY KEY (user_id, file_hash, mode))""")
                conn.execute("""CREATE TABLE IF NOT EXISTS temp_users (
                    user_id INTEGER PRIMARY KEY,
                    expires_at INTEGER NOT NULL,
                    granted_at INTEGER NOT NULL,
                    granted_by INTEGER NOT NULL)""")
                conn.execute("""CREATE TABLE IF NOT EXISTS user_settings (
                    user_id INTEGER NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT,
                    PRIMARY KEY (user_id, key))""")
                conn.execute("""CREATE TABLE IF NOT EXISTS user_stats (
                    user_id INTEGER PRIMARY KEY,
                    tested INTEGER NOT NULL DEFAULT 0)""")

    def cleanup_expired(self):
        cutoff = int(time.time()) - 7 * 24 * 3600
        try:
            with self._db() as conn:
                conn.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff,))
        except Exception as e:
            log.debug(f"cleanup: {type(e).__name__}")

    def cleanup_periodic(self):
        now = int(time.time())
        cutoff = now - 7 * 24 * 3600
        try:
            with self._db() as conn:
                conn.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff,))
                conn.execute("DELETE FROM user_cookies WHERE expires_at <= ?", (now,))
                conn.execute("DELETE FROM temp_users WHERE expires_at <= ?", (now,))
        except Exception as e:
            log.debug(f"cleanup_periodic: {type(e).__name__}")

    def revalidate_expired(self, check_fn):
        now = int(time.time())
        with self._db() as conn:
            rows = conn.execute(
                "SELECT id, user_id, cookie_json FROM user_cookies WHERE expires_at <= ?",
                (now,)).fetchall()
        if not rows:
            return 0, 0
        kept = removed = 0
        new_exp = now + Config.VAULT_HOURS * 3600
        with ThreadPoolExecutor(max_workers=Config.VAULT_REVALIDATE_BATCH) as ex:
            fm = {}
            for cid, uid, cj in rows:
                try:
                    info = json.loads(cj)
                except Exception:
                    info = {}
                if not isinstance(info, dict):
                    info = {}
                ck = info.get('cookie') or {}
                if isinstance(ck, str):
                    try:
                        ck = json.loads(ck)
                    except Exception:
                        ck = {}
                fm[ex.submit(check_fn, ck)] = (cid, uid)
            for fut, (cid, uid) in fm.items():
                try:
                    r = fut.result(timeout=Config.CHECK_RELIABLE_SECONDS + 15)
                except Exception:
                    r = None
                ok = bool(r and r.get('ok'))
                tier = (r or {}).get('tier') or 'free'
                if ok and tier != 'free':
                    try:
                        with self._db() as conn:
                            conn.execute(
                                "UPDATE user_cookies SET expires_at=?, tier=?, plan=?, country=?, email=? WHERE id=?",
                                (new_exp, tier, r.get('plan',''), r.get('country',''),
                                 r.get('email',''), cid))
                        kept += 1
                    except Exception:
                        pass
                else:
                    try:
                        self.delete_user_cookie(uid, cid)
                        removed += 1
                    except Exception:
                        pass
        return kept, removed

    def save_user_cookie(self, uid, info):
        tier = info.get('tier') or 'free'
        if tier == 'free':
            return "skipped_free"
        cd = info.get('cookie') or {}
        ch = Utils.cookie_hash(cd)
        now = int(time.time())
        exp = now + Config.VAULT_HOURS * 3600
        try:
            with self._db() as conn:
                if ch:
                    r = conn.execute(
                        "SELECT id FROM user_cookies WHERE user_id=? AND cookie_hash=? AND expires_at>? LIMIT 1",
                        (uid, ch, now)).fetchone()
                    if r:
                        return "duplicate"
                conn.execute("""INSERT INTO user_cookies
                    (user_id,name,country,plan,email,tier,cookie_json,saved_at,expires_at,cookie_hash,used,used_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,0,0)""",
                    (uid, info.get('name',''), info.get('country',''), info.get('plan',''),
                     info.get('email',''), tier, json.dumps(info, default=str), now, exp, ch))
            return "inserted"
        except Exception as e:
            log.error(f"save_user_cookie: {type(e).__name__}: {e}")
            return "error"

    def delete_user_cookie(self, uid, cid):
        try:
            with self._db() as conn:
                cur = conn.execute("DELETE FROM user_cookies WHERE user_id=? AND id=?", (uid, cid))
                return "deleted" if cur.rowcount > 0 else "not_found"
        except Exception as e:
            log.error(f"delete: {type(e).__name__}")
            return "error"

    def update_user_cookie_recheck(self, uid, cid, info):
        tier = info.get('tier') or 'free'
        if tier == 'free':
            return self.delete_user_cookie(uid, cid)
        cd = info.get('cookie') or {}
        ch = Utils.cookie_hash(cd)
        now = int(time.time())
        exp = now + Config.VAULT_HOURS * 3600
        try:
            with self._db() as conn:
                cur = conn.execute("""UPDATE user_cookies SET
                    name=?,country=?,plan=?,email=?,tier=?,cookie_json=?,cookie_hash=?,expires_at=?
                    WHERE user_id=? AND id=?""",
                    (info.get('name',''), info.get('country',''), info.get('plan',''),
                     info.get('email',''), tier, json.dumps(info, default=str), ch, exp, uid, cid))
                return "updated" if cur.rowcount > 0 else "not_found"
        except Exception as e:
            log.error(f"update_recheck: {type(e).__name__}")
            return "error"

    def mark_cookie_used(self, uid, cid, delete=False):
        now = int(time.time())
        try:
            with self._db() as conn:
                if delete:
                    cur = conn.execute(
                        "DELETE FROM user_cookies WHERE user_id=? AND id=?", (uid, cid))
                    return "deleted" if cur.rowcount > 0 else "not_found"
                cur = conn.execute(
                    "UPDATE user_cookies SET used=1, used_at=? WHERE user_id=? AND id=?",
                    (now, uid, cid))
                return "marked" if cur.rowcount > 0 else "not_found"
        except Exception as e:
            log.error(f"mark_cookie_used: {type(e).__name__}")
            return "error"

    def get_available_premium(self, uid, limit=None):
        now = int(time.time())
        with self._db() as conn:
            base = """SELECT id,name,country,plan,email,tier,cookie_json,
                             saved_at, cookie_hash, expires_at
                      FROM user_cookies
                      WHERE user_id=? AND expires_at>? AND tier IN ('ultimate','mega','fan')
                        AND (used IS NULL OR used=0)
                      ORDER BY id DESC"""
            if limit:
                rows = conn.execute(base + " LIMIT ?", (uid, now, int(limit))).fetchall()
            else:
                rows = conn.execute(base, (uid, now)).fetchall()
        return self._rows(rows)

    def grant_temp_user(self, uid, seconds, granted_by):
        now = int(time.time())
        seconds = max(1, int(seconds))
        uid = int(uid)
        try:
            with self._db() as conn:
                conn.execute("""INSERT INTO temp_users(user_id, expires_at, granted_at, granted_by)
                    VALUES(?,?,?,?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        expires_at = CASE
                            WHEN temp_users.expires_at > ? THEN temp_users.expires_at + ?
                            ELSE excluded.expires_at
                        END,
                        granted_at = excluded.granted_at,
                        granted_by = excluded.granted_by""",
                    (uid, now + seconds, now, int(granted_by), now, seconds))
                r = conn.execute("SELECT expires_at FROM temp_users WHERE user_id=?",
                                 (uid,)).fetchone()
            return int(r[0]) if r else None
        except Exception as e:
            log.error(f"grant_temp_user: {type(e).__name__}")
            return None

    def revoke_temp_user(self, uid):
        try:
            with self._db() as conn:
                cur = conn.execute("DELETE FROM temp_users WHERE user_id=?", (int(uid),))
                return cur.rowcount > 0
        except Exception as e:
            log.error(f"revoke_temp_user: {type(e).__name__}")
            return False

    def is_temp_user_active(self, uid):
        status, _ = self.get_temp_user_status(uid)
        return status == 'active'

    def get_temp_user_status(self, uid):
        now = int(time.time())
        try:
            with self._db() as conn:
                r = conn.execute("SELECT expires_at FROM temp_users WHERE user_id=?",
                                 (int(uid),)).fetchone()
        except Exception:
            return None, None
        if not r:
            return None, None
        exp = int(r[0])
        if exp > now:
            return 'active', exp
        return 'expired', exp

    def get_temp_seconds_left(self, uid):
        status, expires = self.get_temp_user_status(uid)
        if status != 'active':
            return None
        return max(0, int(expires) - int(time.time()))

    def list_temp_users(self):
        now = int(time.time())
        with self._db() as conn:
            rows = conn.execute("""SELECT user_id, expires_at, granted_at, granted_by
                FROM temp_users WHERE expires_at>? ORDER BY expires_at ASC""",
                (now,)).fetchall()
        return [{'user_id': r[0], 'expires_at': r[1],
                 'granted_at': r[2], 'granted_by': r[3]} for r in rows]

    def increment_tested(self, uid, n=1):
        n = int(n)
        if n <= 0:
            return False
        try:
            with self._db() as conn:
                conn.execute("""INSERT INTO user_stats(user_id, tested) VALUES(?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET tested = user_stats.tested + excluded.tested""",
                    (int(uid), n))
            return True
        except Exception as e:
            log.error(f"increment_tested: {type(e).__name__}")
            return False

    def get_tested(self, uid):
        try:
            with self._db() as conn:
                r = conn.execute("SELECT tested FROM user_stats WHERE user_id=?",
                                 (int(uid),)).fetchone()
            return int(r[0]) if r else 0
        except Exception:
            return 0

    def get_user_setting(self, uid, key, default=None):
        try:
            with self._db() as conn:
                r = conn.execute(
                    "SELECT value FROM user_settings WHERE user_id=? AND key=?",
                    (int(uid), str(key))).fetchone()
                if r and r[0] is not None:
                    return r[0]
        except Exception:
            pass
        return default

    def set_user_setting(self, uid, key, value):
        try:
            with self._db() as conn:
                conn.execute("""INSERT INTO user_settings(user_id, key, value)
                    VALUES(?,?,?)
                    ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value""",
                    (int(uid), str(key), str(value)))
            return True
        except Exception as e:
            log.error(f"set_user_setting: {type(e).__name__}")
            return False

    def _rows(self, rows):
        out = []
        for r in rows:
            try:
                info = json.loads(r[6])
            except Exception:
                continue
            if not isinstance(info, dict):
                continue
            try:
                exp = r[9] if len(r) > 9 else None
                info.update(id=r[0], name=r[1] or info.get('name',''),
                            country=r[2] or info.get('country',''),
                            plan=r[3] or info.get('plan',''),
                            email=r[4] or info.get('email',''),
                            tier=r[5] or info.get('tier') or 'free',
                            saved_at=r[7], cookie_hash=r[8] or '',
                            expires_at=exp)
            except Exception:
                continue
            out.append(info)
        return out

    def get_user_cookies(self, uid, tier_filter=None):
        now = int(time.time())
        with self._db() as conn:
            base = """SELECT id,name,country,plan,email,tier,cookie_json,
                             saved_at, cookie_hash, expires_at
                      FROM user_cookies WHERE user_id=? AND expires_at>?"""
            if tier_filter:
                rows = conn.execute(base + " AND tier=? ORDER BY id DESC",
                                    (uid, now, tier_filter)).fetchall()
            else:
                rows = conn.execute(base + " ORDER BY id DESC", (uid, now)).fetchall()
        return self._rows(rows)

    def count_all_cookies(self):
        now = int(time.time())
        with self._db() as conn:
            r = conn.execute("SELECT COUNT(*) FROM user_cookies WHERE expires_at>?", (now,)).fetchone()
        return r[0] if r else 0

    def deduplicate_user_cookies(self, uid):
        now = int(time.time())
        with self._db() as conn:
            rows = conn.execute("""SELECT id, cookie_json FROM user_cookies
                WHERE user_id=? AND expires_at>? ORDER BY id ASC""", (uid, now)).fetchall()
        seen, bf, dups = {}, [], []
        for cid, cj in rows:
            try:
                info = json.loads(cj)
            except Exception:
                continue
            if not isinstance(info, dict):
                continue
            ch = Utils.cookie_hash(info.get('cookie') or {})
            if not ch:
                continue
            bf.append((cid, ch))
            if ch in seen:
                dups.append(seen[ch])
            seen[ch] = cid
        removed = 0
        with self._db() as conn:
            for cid, ch in bf:
                try:
                    conn.execute(
                        "UPDATE user_cookies SET cookie_hash=? WHERE id=? AND (cookie_hash IS NULL OR cookie_hash='')",
                        (ch, cid))
                except Exception:
                    pass
            for cid in dups:
                try:
                    conn.execute("DELETE FROM user_cookies WHERE id=? AND user_id=?", (cid, uid))
                    removed += 1
                except Exception:
                    pass
        return removed, len(rows)

    def tier_counts(self, uid):
        now = int(time.time())
        with self._db() as conn:
            rows = conn.execute("""SELECT tier, COUNT(*) FROM user_cookies
                WHERE user_id=? AND expires_at>? GROUP BY tier""", (uid, now)).fetchall()
        out = {'free': 0, 'fan': 0, 'mega': 0, 'ultimate': 0}
        for t, n in rows:
            out[t or 'free'] = n
        return out

    def count_user_cookies(self, uid):
        now = int(time.time())
        with self._db() as conn:
            r = conn.execute("SELECT COUNT(*) FROM user_cookies WHERE user_id=? AND expires_at>?",
                             (uid, now)).fetchone()
        return r[0] if r else 0

    def save_session(self, uid, fh, mode, cookies, last_idx):
        with self._db() as conn:
            conn.execute("""INSERT OR REPLACE INTO sessions
                (user_id,file_hash,mode,cookie_json,last_index,updated_at)
                VALUES (?,?,?,?,?,?)""",
                (uid, fh, mode, json.dumps(cookies, default=str), last_idx, int(time.time())))

    def load_session(self, uid, fh, mode):
        with self._db() as conn:
            r = conn.execute("""SELECT cookie_json, last_index FROM sessions
                WHERE user_id=? AND file_hash=? AND mode=?""", (uid, fh, mode)).fetchone()
        if not r:
            return None
        try:
            data = json.loads(r[0])
            return data, r[1]
        except Exception:
            return None

    def clear_session(self, uid, fh, mode):
        with self._db() as conn:
            conn.execute("DELETE FROM sessions WHERE user_id=? AND file_hash=? AND mode=?",
                         (uid, fh, mode))