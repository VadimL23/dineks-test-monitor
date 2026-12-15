import hashlib
import json
import sqlite3
import time
from datetime import datetime


SCHEMA = """
CREATE TABLE IF NOT EXISTS tenders (
    tender_id INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    active INTEGER NOT NULL,
    accepted INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tender_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    changes TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt REAL NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_status
ON outbox(status, next_attempt);

CREATE TABLE IF NOT EXISTS geo_cache (
    city_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    source_count INTEGER,
    new_count INTEGER NOT NULL DEFAULT 0,
    changed_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
"""


def fingerprint(tender):
    encoded = json.dumps(
        tender, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def now():
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"


class Store:
    def __init__(self, path):
        self.connection = sqlite3.connect(path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.executescript(SCHEMA)
        columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(tenders)")
        }
        if "accepted" not in columns:
            self.connection.execute(
                "ALTER TABLE tenders ADD COLUMN accepted INTEGER NOT NULL DEFAULT 0"
            )
            self.connection.commit()

    def close(self):
        self.connection.close()

    def is_empty(self):
        row = self.connection.execute(
            "SELECT COUNT(*) AS count FROM tenders"
        ).fetchone()
        return row["count"] == 0

    def start_run(self):
        cursor = self.connection.execute(
            "INSERT INTO runs(started_at) VALUES (?)", (now(),)
        )
        self.connection.commit()
        return cursor.lastrowid

    def finish_run(
        self,
        run_id,
        source_count=None,
        new_count=0,
        changed_count=0,
        removed_count=0,
        rejected_count=0,
        error=None,
    ):
        self.connection.execute(
            """
            UPDATE runs
            SET finished_at=?, source_count=?, new_count=?, changed_count=?,
                removed_count=?, rejected_count=?, error=?
            WHERE id=?
            """,
            (
                now(),
                source_count,
                new_count,
                changed_count,
                removed_count,
                rejected_count,
                error,
                run_id,
            ),
        )
        self.connection.commit()

    def observe(self, tenders, accepted_ids, seed=False):
        counts = {"new": 0, "changed": 0, "removed": 0, "rejected": 0}
        active_ids = {int(tender["id"]) for tender in tenders}
        incoming = {int(tender["id"]): tender for tender in tenders}
        timestamp = now()

        with self.connection:
            existing = {
                row["tender_id"]: row
                for row in self.connection.execute(
                    "SELECT * FROM tenders WHERE tender_id IN ({})".format(
                        ",".join("?" for _ in active_ids)
                    ),
                    tuple(active_ids),
                )
            } if active_ids else {}

            for tender_id, tender in incoming.items():
                raw = json.dumps(
                    tender, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                digest = fingerprint(tender)
                old = existing.get(tender_id)
                if old is None:
                    self.connection.execute(
                        """
                        INSERT INTO tenders
                        (tender_id, fingerprint, raw_json, active, accepted,
                         first_seen, last_seen)
                        VALUES (?, ?, ?, 1, ?, ?, ?)
                        """,
                        (
                            tender_id,
                            digest,
                            raw,
                            int(tender_id in accepted_ids),
                            timestamp,
                            timestamp,
                        ),
                    )
                    if not seed and tender_id in accepted_ids:
                        self._enqueue("new", tender_id, tender)
                        counts["new"] += 1
                elif old["fingerprint"] != digest:
                    changes = changed_fields(
                        json.loads(old["raw_json"]), tender
                    )
                    self.connection.execute(
                        """
                        UPDATE tenders
                        SET fingerprint=?, raw_json=?, active=1, accepted=?,
                            last_seen=?
                        WHERE tender_id=?
                        """,
                        (
                            digest,
                            raw,
                            int(tender_id in accepted_ids),
                            timestamp,
                            tender_id,
                        ),
                    )
                    if not seed and tender_id in accepted_ids:
                        self._enqueue(
                            "changed", tender_id, tender, json.dumps(changes)
                        )
                        counts["changed"] += 1
                else:
                    self.connection.execute(
                        """
                        UPDATE tenders
                        SET active=1, accepted=?, last_seen=? WHERE tender_id=?
                        """,
                        (int(tender_id in accepted_ids), timestamp, tender_id),
                    )

            for row in self.connection.execute(
                "SELECT * FROM tenders WHERE active=1"
            ):
                tender_id = row["tender_id"]
                if tender_id not in active_ids:
                    old = json.loads(row["raw_json"])
                    old["status"] = 3
                    self.connection.execute(
                        "UPDATE tenders SET active=0, last_seen=? WHERE tender_id=?",
                        (timestamp, tender_id),
                    )
                    if not seed and row["accepted"]:
                        self._enqueue("removed", tender_id, old)
                        counts["removed"] += 1

        counts["rejected"] = len(tenders) - len(accepted_ids)
        return counts

    def _enqueue(self, kind, tender_id, tender, changes=None):
        self.connection.execute(
            """
            INSERT INTO outbox
            (tender_id, kind, snapshot, changes, status, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (
                tender_id,
                kind,
                json.dumps(tender, ensure_ascii=False, sort_keys=True),
                changes,
                now(),
            ),
        )

    def pending_messages(self, limit=20):
        return [
            dict(row)
            for row in self.connection.execute(
                """
                SELECT * FROM outbox
                WHERE status IN ('pending', 'sending') AND next_attempt <= ?
                ORDER BY id LIMIT ?
                """,
                (time.time(), limit),
            )
        ]

    def mark_sending(self, outbox_id):
        with self.connection:
            self.connection.execute(
                "UPDATE outbox SET status='sending', next_attempt=? WHERE id=?",
                (time.time() + 300, outbox_id),
            )

    def mark_sent(self, outbox_id):
        with self.connection:
            self.connection.execute(
                """
                UPDATE outbox SET status='sent', sent_at=?, last_error=NULL
                WHERE id=?
                """,
                (now(), outbox_id),
            )

    def mark_failed(self, outbox_id, error, attempts, delay):
        with self.connection:
            self.connection.execute(
                """
                UPDATE outbox
                SET status='pending', attempts=?, next_attempt=?, last_error=?
                WHERE id=?
                """,
                (attempts, time.time() + delay, str(error)[:1000], outbox_id),
            )

    def get_cities(self, city_ids):
        if not city_ids:
            return {}
        rows = self.connection.execute(
            "SELECT city_id, name FROM geo_cache WHERE city_id IN ({})".format(
                ",".join("?" for _ in city_ids)
            ),
            tuple(city_ids),
        )
        return {row["city_id"]: row["name"] for row in rows}

    def put_cities(self, cities):
        timestamp = now()
        with self.connection:
            self.connection.executemany(
                """
                INSERT INTO geo_cache(city_id, name, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(city_id) DO UPDATE SET name=excluded.name,
                    updated_at=excluded.updated_at
                """,
                [(city_id, name, timestamp) for city_id, name in cities.items()],
            )

    def status(self):
        return {
            "tenders": self.connection.execute(
                "SELECT COUNT(*) FROM tenders"
            ).fetchone()[0],
            "active": self.connection.execute(
                "SELECT COUNT(*) FROM tenders WHERE active=1"
            ).fetchone()[0],
            "pending": self.connection.execute(
                "SELECT COUNT(*) FROM outbox WHERE status='pending'"
            ).fetchone()[0],
            "sending": self.connection.execute(
                "SELECT COUNT(*) FROM outbox WHERE status='sending'"
            ).fetchone()[0],
            "sent": self.connection.execute(
                "SELECT COUNT(*) FROM outbox WHERE status='sent'"
            ).fetchone()[0],
            "last_run": self.connection.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
            ).fetchone(),
        }


def changed_fields(before, after):
    keys = (
        "status",
        "deletion_date",
        "close_date",
        "cargo_type_name",
        "contract_volume",
        "contract_volume_unit_id",
        "intensity_min",
        "intensity_max",
        "intensity_period_id",
        "phases",
        "trips",
        "cashless_with_vat",
        "cashless_without_vat",
        "cash",
        "contract_value",
        "tender_subject",
    )
    return [
        key
        for key in keys
        if before.get(key) != after.get(key)
    ]

