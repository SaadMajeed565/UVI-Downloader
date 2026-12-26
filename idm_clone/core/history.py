import os
import sqlite3
import threading

from utils.paths import CONFIG_DIR

DB_PATH = str(CONFIG_DIR / "history.db")


class DownloadHistory:
    def __init__(self):
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self):
        with self._lock:
            conn = sqlite3.connect(DB_PATH)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    download_dir TEXT,
                    total_size INTEGER DEFAULT 0,
                    downloaded INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'completed',
                    priority INTEGER DEFAULT 1,
                    category TEXT DEFAULT 'Other',
                    speed_limit INTEGER DEFAULT 0,
                    error_msg TEXT DEFAULT '',
                    timestamp TEXT DEFAULT (datetime('now')),
                    completed_at TEXT DEFAULT (datetime('now'))
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_history_timestamp
                ON history(timestamp DESC)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_history_status
                ON history(status)
            """)
            for col in ["info_hash", "uploaded", "num_seeds", "num_peers", "is_torrent"]:
                try:
                    conn.execute(f"ALTER TABLE history ADD COLUMN {col} TEXT DEFAULT ''")
                except Exception:
                    pass
            try:
                conn.execute("ALTER TABLE history ADD COLUMN uploaded INTEGER DEFAULT 0")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE history ADD COLUMN num_seeds INTEGER DEFAULT 0")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE history ADD COLUMN num_peers INTEGER DEFAULT 0")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE history ADD COLUMN is_torrent INTEGER DEFAULT 0")
            except Exception:
                pass
            conn.commit()
            conn.close()

    def add(self, entry: dict):
        with self._lock:
            conn = sqlite3.connect(DB_PATH)
            conn.execute("""
                INSERT INTO history (url, filename, download_dir, total_size, downloaded,
                                     status, priority, category, speed_limit, error_msg,
                                     info_hash, uploaded, num_seeds, num_peers, is_torrent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                entry.get("url", ""),
                entry.get("filename", ""),
                entry.get("download_dir", ""),
                entry.get("total_size", 0),
                entry.get("downloaded", 0),
                "completed",
                entry.get("priority", 1),
                entry.get("category", "Other"),
                entry.get("speed_limit", 0),
                entry.get("error_msg", ""),
                entry.get("info_hash", ""),
                entry.get("uploaded", 0),
                entry.get("num_seeds", 0),
                entry.get("num_peers", 0),
                1 if entry.get("_torrent", False) else 0,
            ))
            conn.commit()
            conn.close()

    def search(self, query="", category="", status="", limit=100, offset=0):
        with self._lock:
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            conditions = []
            params = []

            if query:
                conditions.append("(filename LIKE ? OR url LIKE ?)")
                params.extend([f"%{query}%", f"%{query}%"])
            if category:
                conditions.append("category = ?")
                params.append(category)
            if status:
                conditions.append("status = ?")
                params.append(status)

            where = " AND ".join(conditions) if conditions else "1=1"
            rows = conn.execute(
                f"SELECT * FROM history WHERE {where} ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                params + [limit, offset]
            ).fetchall()
            conn.close()

            return [dict(row) for row in rows]

    def count(self, query="", category="", status=""):
        with self._lock:
            conn = sqlite3.connect(DB_PATH)
            conditions = []
            params = []
            if query:
                conditions.append("(filename LIKE ? OR url LIKE ?)")
                params.extend([f"%{query}%", f"%{query}%"])
            if category:
                conditions.append("category = ?")
                params.append(category)
            if status:
                conditions.append("status = ?")
                params.append(status)
            where = " AND ".join(conditions) if conditions else "1=1"
            count = conn.execute(
                f"SELECT COUNT(*) FROM history WHERE {where}", params
            ).fetchone()[0]
            conn.close()
            return count

    def clear(self):
        with self._lock:
            conn = sqlite3.connect(DB_PATH)
            conn.execute("DELETE FROM history")
            conn.commit()
            conn.close()

    def delete_entry(self, entry_id):
        with self._lock:
            conn = sqlite3.connect(DB_PATH)
            conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
            conn.commit()
            conn.close()
