"""SQLite persistence that preserves original classification-event snapshots."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


class Storage:
    def __init__(self, path: str):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS certificates (
                    certificate_id TEXT PRIMARY KEY, creator_id TEXT UNIQUE NOT NULL,
                    issued_at TEXT NOT NULL, verification_status TEXT NOT NULL,
                    attestation INTEGER NOT NULL CHECK(attestation=1), process_description TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS submissions (
                    content_id TEXT PRIMARY KEY, creator_id TEXT NOT NULL, created_at TEXT NOT NULL,
                    content_type TEXT NOT NULL CHECK(content_type IN ('text','metadata')),
                    content_json TEXT NOT NULL, decision_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('classified','under_review')),
                    certificate_id TEXT REFERENCES certificates(certificate_id));
                CREATE TABLE IF NOT EXISTS appeals (
                    appeal_id TEXT PRIMARY KEY, content_id TEXT NOT NULL REFERENCES submissions(content_id),
                    created_at TEXT NOT NULL, creator_reasoning TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY, content_id TEXT REFERENCES submissions(content_id),
                    event_type TEXT NOT NULL, timestamp TEXT NOT NULL, payload_json TEXT NOT NULL);
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def event(db, kind: str, payload: dict, content_id=None):
        db.execute('INSERT INTO events VALUES (?,?,?,?,?)',
                   (str(uuid4()), content_id, kind, timestamp(), json.dumps(payload, allow_nan=False)))

    def save_submission(self, record: dict):
        cert = record.get('verified_human_credential')
        with self.connection() as db:
            db.execute('INSERT INTO submissions VALUES (?,?,?,?,?,?,?,?)',
                (record['content_id'], record['creator_id'], record['timestamp'], record['content_type'],
                 json.dumps(record['content']), json.dumps(record, allow_nan=False), record['status'],
                 cert['certificate_id'] if cert else None))
            self.event(db, 'classification', record, record['content_id'])

    def get_submission(self, content_id: str):
        with self.connection() as db:
            row = db.execute('SELECT decision_json,status FROM submissions WHERE content_id=?', (content_id,)).fetchone()
        if row is None:
            return None
        record = json.loads(row['decision_json']); record['status'] = row['status']
        return record

    def appeal(self, content_id: str, reasoning: str) -> dict | None:
        with self.connection() as db:
            row = db.execute('SELECT decision_json FROM submissions WHERE content_id=?', (content_id,)).fetchone()
            if row is None:
                return None
            original = json.loads(row['decision_json'])
            record = {'appeal_id': str(uuid4()), 'content_id': content_id, 'timestamp': timestamp(),
                      'creator_reasoning': reasoning, 'status': 'under_review',
                      'original_attribution': original['attribution'], 'original_confidence': original['confidence'],
                      'creator_id': original['creator_id'], 'content_type': original['content_type']}
            db.execute('INSERT INTO appeals VALUES (?,?,?,?)',
                       (record['appeal_id'], content_id, record['timestamp'], reasoning))
            db.execute("UPDATE submissions SET status='under_review' WHERE content_id=?", (content_id,))
            self.event(db, 'appeal', record, content_id)
        return record

    def certificate(self, creator_id: str):
        with self.connection() as db:
            row = db.execute('SELECT * FROM certificates WHERE creator_id=?', (creator_id,)).fetchone()
        if row is None:
            return None
        return {'certificate_id': row['certificate_id'], 'creator_id': row['creator_id'],
                'issued_at': row['issued_at'], 'verification_status': row['verification_status'],
                'display_label': 'Verified-human credential — self-attested prototype',
                'limitation': 'Creator attestation only; identity and authorship are not independently verified.'}

    def verify_human(self, creator_id: str, process: str) -> dict:
        with self.connection() as db:
            db.execute('INSERT OR IGNORE INTO certificates VALUES (?,?,?,?,?,?)',
                       (str(uuid4()), creator_id, timestamp(), 'self_attested', 1, process))
        return self.certificate(creator_id)

    def log(self, content_id=None) -> dict:
        with self.connection() as db:
            if content_id:
                rows = db.execute('SELECT * FROM events WHERE content_id=? ORDER BY rowid', (content_id,)).fetchall()
            else:
                rows = db.execute('SELECT * FROM events ORDER BY rowid').fetchall()
            current = dict(db.execute('SELECT content_id,status FROM submissions').fetchall())
        events = []
        for row in rows:
            item = {'event_id': row['event_id'], 'event_type': row['event_type'],
                    'timestamp': row['timestamp'], **json.loads(row['payload_json'])}
            item['current_status'] = current.get(row['content_id'])
            events.append(item)
        return {'events': events, 'count': len(events)}

    def analytics(self) -> dict:
        with self.connection() as db:
            rows = db.execute('SELECT decision_json,content_type FROM submissions').fetchall()
            appeals = db.execute('SELECT COUNT(*),COUNT(DISTINCT content_id) FROM appeals').fetchone()
        distribution = dict.fromkeys(('likely_ai', 'likely_human', 'uncertain'), 0)
        types = dict.fromkeys(('text', 'metadata'), 0)
        confidence = 0
        for row in rows:
            decision = json.loads(row['decision_json'])
            distribution[decision['attribution']] += 1
            types[row['content_type']] += 1
            confidence += decision['confidence']
        total = len(rows)
        return {'total_submissions': total, 'attribution_distribution': distribution,
                'appeal_rate': appeals[1] / total if total else 0., 'total_appeals': appeals[0],
                'appealed_submissions': appeals[1], 'average_confidence': confidence / total if total else 0.,
                'content_type_distribution': types}
