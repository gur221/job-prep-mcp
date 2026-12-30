"""모은 공고를 쌓아 두는 데이터베이스(data/jobs.db). SQLite라서 따로 설치할 것 없이 파일 하나로 쓴다.

공고를 모으는 일은 collect.py가 하고, 여기서는 넣고 꺼내기만 한다.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from jobs_api import JobsApiError

DATA_DIR = Path(os.environ.get("JOB_PREP_DATA_DIR", Path(__file__).parent / "data"))
DB_FILE = DATA_DIR / "jobs.db"
WAIT = 90  # 다른 프로그램이 공고를 모으는 중이면 이만큼(초)까지 기다린다

SCHEMA = """
PRAGMA journal_mode = WAL;           -- 공고를 모으는 동안에도 다른 프로그램이 읽을 수 있게 한다
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,    -- 공공은 '308291', 민간은 'daangn-7562298003'
    target      TEXT NOT NULL,       -- 모은 곳. 'public' 또는 private_jobs.COMPANIES의 이름
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    data        TEXT NOT NULL,       -- API가 준 모양 그대로(JSON). 정리하는 규칙을 고치면 지난 공고에도 적용된다
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    closed_at   TEXT                 -- 목록에서 사라진 것을 안 때. 비어 있으면 아직 열려 있다
);
CREATE INDEX IF NOT EXISTS jobs_open ON jobs (target, closed_at);
CREATE TABLE IF NOT EXISTS runs (    -- 모은 기록
    target  TEXT NOT NULL,
    at      TEXT NOT NULL,
    total   INTEGER,
    added   INTEGER,
    closed  INTEGER,
    error   TEXT                     -- 비어 있으면 잘 모은 것
);
CREATE INDEX IF NOT EXISTS runs_target ON runs (target, at);
PRAGMA user_version = 1;
COMMIT;
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(DB_FILE, timeout=WAIT, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.executescript(SCHEMA)
            yield db
        finally:
            db.close()
    except sqlite3.Error as e:
        raise JobsApiError(f"공고를 쌓아 둔 {DB_FILE.name} 파일을 쓸 수 없어요 ({e}).") from None


@contextmanager
def writing(db: sqlite3.Connection) -> Iterator[None]:
    """한 번에 한 프로그램만 쓴다. 도중에 꺼지거나 오류가 나면 시작하기 전으로 돌아간다."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


# ---------- 넣기 ----------
def save(db: sqlite3.Connection, target: str, jobs: list[tuple[str, str, str, dict]], at: str) -> None:
    """한 곳에서 지금 뽑는 공고 전부(id, 회사, 제목, 원본)를 넣는다. 전에 있다가 사라진 공고는 지우지 않고 마감으로 표시한다."""
    before = {row["id"] for row in db.execute("SELECT id FROM jobs WHERE target = ?", (target,))}
    db.executemany(
        "INSERT INTO jobs (id, target, company, title, data, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET company = excluded.company, title = excluded.title, data = excluded.data, "
        "last_seen = excluded.last_seen, closed_at = NULL",  # 마감됐다가 다시 올라온 공고는 다시 연다
        [(job_id, target, company, title, json.dumps(raw, ensure_ascii=False), at, at) for job_id, company, title, raw in jobs])
    closed = db.execute("UPDATE jobs SET closed_at = ? WHERE target = ? AND closed_at IS NULL AND last_seen <> ?", (at, target, at)).rowcount
    now = {job[0] for job in jobs}
    db.execute("INSERT INTO runs (target, at, total, added, closed) VALUES (?, ?, ?, ?, ?)", (target, at, len(now), len(now - before), closed))


def save_failure(db: sqlite3.Connection, target: str, error: str, at: str) -> None:
    db.execute("INSERT INTO runs (target, at, error) VALUES (?, ?, ?)", (target, at, error))


# ---------- 꺼내기 ----------
def last_runs(db: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """모은 곳마다 마지막으로 잘 모은 때(ok), 마지막으로 해 본 때(tried)와 그때의 오류(error)."""
    rows = db.execute(
        "SELECT target, MAX(at) AS tried, error, "  # SQLite는 MAX(at)이 나온 줄의 error를 준다
        "(SELECT MAX(at) FROM runs AS good WHERE good.target = runs.target AND good.error IS NULL) AS ok FROM runs GROUP BY target")
    return {row["target"]: row for row in rows}


def open_jobs(db: sqlite3.Connection, targets: list[str]) -> Iterator[tuple[str, dict, datetime]]:
    """(모은 곳, 원본, 마지막으로 본 때). 목록에 아직 있는 공고만."""
    marks = ", ".join("?" * len(targets))
    for row in db.execute(f"SELECT target, data, last_seen FROM jobs WHERE closed_at IS NULL AND target IN ({marks}) ORDER BY rowid", targets):
        yield row["target"], json.loads(row["data"]), datetime.fromisoformat(row["last_seen"])


def one_job(db: sqlite3.Connection, job_id: str) -> sqlite3.Row | None:
    """마감된 공고도 찾는다."""
    return db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def companies(db: sqlite3.Connection, target: str) -> list[str]:
    """한 번이라도 공고를 올린 적이 있는 회사."""
    return [row["company"] for row in db.execute("SELECT DISTINCT company FROM jobs WHERE target = ?", (target,))]
