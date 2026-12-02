"""Durable state and transactional approval boundary. No model access to approvals."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY, asset TEXT NOT NULL, description TEXT NOT NULL,
                    status TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
                    result TEXT, proposal TEXT, proposal_hash TEXT, approved_hash TEXT,
                    error TEXT, metrics TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT NOT NULL,
                    created TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    id TEXT PRIMARY KEY, incident_id TEXT NOT NULL UNIQUE,
                    created TEXT NOT NULL, proposal_hash TEXT NOT NULL, payload TEXT NOT NULL
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def create(self, asset, description):
        incident_id = "INC-" + uuid.uuid4().hex[:10].upper()
        with self.connect() as db:
            db.execute("INSERT INTO incidents(id,asset,description,status,created,updated) VALUES(?,?,?,?,?,?)",
                       (incident_id, asset, description, "queued", now(), now()))
        self.event(incident_id, "intake", {"asset": asset, "description": description})
        return incident_id

    def event(self, incident_id, kind, payload):
        with self.connect() as db:
            db.execute("INSERT INTO events(incident_id,created,kind,payload) VALUES(?,?,?,?)",
                       (incident_id, now(), kind, json.dumps(payload)))

    def update(self, incident_id, **values):
        allowed = {"status", "result", "proposal", "proposal_hash", "approved_hash", "error", "metrics"}
        if not values or not set(values) <= allowed:
            raise ValueError("Invalid state fields")
        values["updated"] = now()
        with self.connect() as db:
            db.execute("UPDATE incidents SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?",
                       [json.dumps(v) if isinstance(v, (dict, list)) else v for v in values.values()] + [incident_id])

    def get(self, incident_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if row is None:
                raise KeyError(incident_id)
            result = dict(row)
            for key in ("result", "proposal", "metrics"):
                result[key] = json.loads(result[key]) if result[key] else None
            result["events"] = [{**dict(e), "payload": json.loads(e["payload"])} for e in db.execute(
                "SELECT * FROM events WHERE incident_id=? ORDER BY seq", (incident_id,))]
            ticket = db.execute("SELECT * FROM tickets WHERE incident_id=?", (incident_id,)).fetchone()
            result["ticket"] = {**dict(ticket), "payload": json.loads(ticket["payload"])} if ticket else None
            return result

    def list(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT id,asset,description,status,created,updated FROM incidents ORDER BY created DESC LIMIT 100")]

    def history(self, asset, exclude=None):
        with self.connect() as db:
            rows = db.execute("""SELECT id,description,status,created,result FROM incidents
                                 WHERE asset=? AND id!=? AND result IS NOT NULL
                                 ORDER BY created DESC LIMIT 5""", (asset, exclude or "")).fetchall()
        # Keep recall bounded independently of the size of raw investigation traces.
        history = []
        for row in rows:
            result = json.loads(row["result"])
            history.append({"id": row["id"], "description": row["description"][:500],
                            "status": row["status"], "created": row["created"],
                            "result": {"summary": str(result.get("summary", ""))[:1000],
                                       "findings": [{"claim": str(f.get("claim", ""))[:300], "source_id": f.get("source_id")}
                                                    for f in result.get("findings", [])[:2]]},
                            "projection": "Summary and first two findings; full trace retained in incident record"})
        return history

    def revise(self, incident_id, expected_hash, title, description):
        """An edit always revokes approval. Already executed tickets are immutable."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            if row["status"] not in ("pending_approval", "approved", "rejected") or row["proposal_hash"] != expected_hash:
                raise Conflict("Proposal changed or cannot be edited in this state")
            proposal = json.loads(row["proposal"])
            proposal.update(title=title, description=description)
            db.execute("""UPDATE incidents SET proposal=?,proposal_hash=?,approved_hash=NULL,
                          status='pending_approval',updated=? WHERE id=?""",
                       (json.dumps(proposal), digest(proposal), now(), incident_id))
        self.event(incident_id, "approval_invalidated", {"reason": "Proposal edited; fresh approval required"})

    def decide(self, incident_id, expected_hash, approve):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            if row["status"] != "pending_approval" or row["proposal_hash"] != expected_hash:
                raise Conflict("Decision is stale or incident is not awaiting approval")
            db.execute("UPDATE incidents SET status=?,approved_hash=?,updated=? WHERE id=?",
                       ("approved" if approve else "rejected", expected_hash if approve else None, now(), incident_id))
        self.event(incident_id, "human_decision", {"approved": approve, "proposal_hash": expected_hash})

    def execute(self, incident_id):
        """Check and create in one SQLite write transaction; retries are idempotent."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            existing = db.execute("SELECT id FROM tickets WHERE incident_id=?", (incident_id,)).fetchone()
            if existing:
                return existing["id"]
            if row["status"] != "approved" or not row["proposal"]:
                raise Conflict("Human approval required: no ticket was created")
            proposal = json.loads(row["proposal"])
            if digest(proposal) != row["approved_hash"] or row["proposal_hash"] != row["approved_hash"]:
                raise Conflict("Approval does not match current ticket contents")
            ticket_id = "TKT-" + uuid.uuid4().hex[:8].upper()
            db.execute("INSERT INTO tickets VALUES(?,?,?,?,?)",
                       (ticket_id, incident_id, now(), digest(proposal), json.dumps(proposal)))
            db.execute("UPDATE incidents SET status='ticket_created',updated=? WHERE id=?", (now(), incident_id))
        self.event(incident_id, "ticket_created", {"ticket_id": ticket_id, "proposal_hash": digest(proposal)})
        return ticket_id
