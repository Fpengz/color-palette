"""SQLite storage for shade jobs and samples on this computer."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.errors import CodedError
from app.records.models import Decision, JobInput, SampleInput
from app.records.results import evaluate, missing_information, reading_lab

SCHEMA_VERSION = 1
_SCHEMA = """
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE COLLATE NOCASE,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE samples (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    number INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decision TEXT CHECK (decision IN ('accepted', 'rejected')),
    decided_by TEXT,
    decided_at TEXT,
    final_result TEXT,
    UNIQUE (job_id, number)
);
CREATE TRIGGER finalized_samples_are_immutable BEFORE UPDATE ON samples
WHEN OLD.decision IS NOT NULL BEGIN SELECT RAISE(ABORT, 'finalized sample'); END;
CREATE TRIGGER samples_are_kept BEFORE DELETE ON samples
BEGIN SELECT RAISE(ABORT, 'samples are kept'); END;
"""


def database_path() -> Path:
    folder = os.environ.get("CHROMIX_DATA")
    return (Path(folder).expanduser() if folder else Path.home() / "Chromix") / "chromix.db"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    """Open one short transaction. It commits on success and rolls back on error."""
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise CodedError("This database needs a newer version of Chromix", code="records_newer_version")
        if version == 0:
            for statement in _statements(_SCHEMA):
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        yield connection
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    finally:
        connection.close()


def _statements(script: str) -> Iterator[str]:
    """Split a script without executescript(), which would commit the transaction."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""


def _job_row(db: sqlite3.Connection, job_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise CodedError("This record no longer exists", code="record_not_found")
    return row


def _sample_row(db: sqlite3.Connection, sample_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM samples WHERE id = ?", (sample_id,)).fetchone()
    if row is None:
        raise CodedError("This record no longer exists", code="record_not_found")
    return row


def _sample(row: sqlite3.Row, job: JobInput, job_code: str) -> dict:
    content = SampleInput.model_validate_json(row["content"])
    final = row["final_result"]
    return {
        "id": row["id"],
        "number": row["number"],
        "code": f"{job_code}-{row['number']:02d}",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "decision": row["decision"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
        **content.model_dump(mode="json"),
        "missing": missing_information(job, content, row["number"]),
        # A decision keeps the numbers the colorist saw, even if the math is later revised.
        "result": json.loads(final) if final else evaluate(job, content),
    }


def _job(db: sqlite3.Connection, job_id: int) -> dict:
    row = _job_row(db, job_id)
    job = JobInput.model_validate_json(row["content"])
    samples = [
        _sample(item, job, row["code"])
        for item in db.execute("SELECT * FROM samples WHERE job_id = ? ORDER BY number", (job_id,))
    ]
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "target_lab": [round(float(value), 4) for value in reading_lab(job.target, job.conditions)],
        "locked": any(item["decision"] for item in samples),
        **job.model_dump(mode="json"),
        "samples": samples,
    }


def list_jobs() -> list[dict]:
    with _database() as db:
        ids = [row["id"] for row in db.execute("SELECT id FROM jobs ORDER BY id DESC")]
        jobs = [_job(db, job_id) for job_id in ids]
    summaries = []
    for job in jobs:
        samples = job["samples"]
        latest = samples[-1] if samples else None
        summaries.append({
            **{key: job[key] for key in ("id", "code", "customer_code", "color_name", "resin", "tolerance", "formula")},
            "created_at": job["created_at"],
            "sample_count": len(samples),
            "accepted": any(item["decision"] == "accepted" for item in samples),
            "latest_delta_e": latest["result"]["delta_e"] if latest and latest["result"] else None,
        })
    return summaries


def get_job(job_id: int) -> dict:
    with _database() as db:
        return _job(db, job_id)


def create_job(job: JobInput) -> dict:
    now = _now()
    with _database() as db:
        _require_free_code(db, job.code)
        cursor = db.execute(
            "INSERT INTO jobs (code, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (job.code, job.model_dump_json(), now, now),
        )
        return _job(db, cursor.lastrowid)


def _require_free_code(db: sqlite3.Connection, code: str, job_id: int = 0) -> None:
    if db.execute("SELECT 1 FROM jobs WHERE code = ? AND id <> ?", (code, job_id)).fetchone():
        raise CodedError(f"Job number {code} is already in use", code="job_code_taken", job=code)


def update_job(job_id: int, job: JobInput) -> dict:
    with _database() as db:
        _job_row(db, job_id)
        if db.execute("SELECT 1 FROM samples WHERE job_id = ? AND decision IS NOT NULL", (job_id,)).fetchone():
            raise CodedError("This job is locked because a sample was finalized", code="job_locked")
        _require_free_code(db, job.code, job_id)
        db.execute(
            "UPDATE jobs SET code = ?, content = ?, updated_at = ? WHERE id = ?",
            (job.code, job.model_dump_json(), _now(), job_id),
        )
        return _job(db, job_id)


def delete_job(job_id: int) -> None:
    with _database() as db:
        _job_row(db, job_id)
        if db.execute("SELECT 1 FROM samples WHERE job_id = ?", (job_id,)).fetchone():
            raise CodedError("A job with samples cannot be deleted", code="job_has_samples")
        db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))


def add_sample(job_id: int, sample: SampleInput) -> dict:
    now = _now()
    with _database() as db:
        _job_row(db, job_id)
        number = db.execute(
            "SELECT COALESCE(MAX(number), 0) + 1 FROM samples WHERE job_id = ?", (job_id,)
        ).fetchone()[0]
        db.execute(
            "INSERT INTO samples (job_id, number, content, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (job_id, number, sample.model_dump_json(), now, now),
        )
        return _job(db, job_id)


def _draft(db: sqlite3.Connection, sample_id: int) -> sqlite3.Row:
    row = _sample_row(db, sample_id)
    if row["decision"]:
        raise CodedError("This sample is finalized and cannot be changed", code="sample_locked")
    return row


def update_sample(sample_id: int, sample: SampleInput) -> dict:
    with _database() as db:
        row = _draft(db, sample_id)
        db.execute(
            "UPDATE samples SET content = ?, updated_at = ? WHERE id = ?",
            (sample.model_dump_json(), _now(), sample_id),
        )
        return _job(db, row["job_id"])


def finalize_sample(sample_id: int, decision: Decision) -> dict:
    now = _now()
    with _database() as db:
        row = _draft(db, sample_id)
        job = JobInput.model_validate_json(_job_row(db, row["job_id"])["content"])
        sample = SampleInput.model_validate_json(row["content"])
        result = evaluate(job, sample)
        if result is None or not sample.materials:
            raise CodedError("Add materials and a reading before finalizing", code="sample_incomplete")
        db.execute(
            "UPDATE samples SET decision = ?, decided_by = ?, decided_at = ?, final_result = ?, updated_at = ? "
            "WHERE id = ?",
            (decision.decision, decision.decided_by, now, json.dumps(result), now, sample_id),
        )
        return _job(db, row["job_id"])


def check() -> None:
    """Raise when the records file cannot be opened, written or trusted."""
    with _database() as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("The records file is damaged")


def backup() -> bytes:
    """Return a consistent copy of the whole database file."""
    with _database() as db:
        return db.serialize()
