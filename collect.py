"""채용공고를 모아 data/jobs.db에 쌓고, 쌓아 둔 공고를 꺼내 준다.

.venv/bin/python collect.py               지금 바로 모으기
.venv/bin/python collect.py --schedule    매일 정해진 시각(HOURS)에 저절로 모으기 (맥 전용)
.venv/bin/python collect.py --unschedule  저절로 모으기 끄기

맥이 꺼져 있어서 정해진 시각을 놓쳤거나 저절로 모으기를 켜지 않았으면, 다음에 공고를 볼 때 먼저 모은다.
새로 모으지 못하면 마지막으로 모은 공고로 답하고, 언제 모은 것인지 함께 알려 준다.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import jobs_api
import private_jobs
import store
from jobs_api import JobsApiError, KeyProblem

HOURS = (8, 18)  # 공고를 모으는 시각. 고친 뒤에는 --schedule을 다시 실행한다
RETRY = timedelta(minutes=10)  # 방금 실패한 곳은 이만큼 지난 뒤에 다시 해 본다. 멈춘 서버를 물어볼 때마다 기다리지 않게 한다

PUBLIC = "public"
TARGETS = {PUBLIC: "공공기관", **private_jobs.COMPANIES}

LABEL = "job-prep-mcp.collect"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG_FILE = store.DATA_DIR / "collect.log"


# ---------- 모으기 ----------
def last_slot(now: datetime) -> datetime:
    """가장 최근에 지나간 수집 시각."""
    slots = [datetime.combine(now.date() - timedelta(days=ago), time(hour)) for ago in (0, 1) for hour in HOURS]
    return max(slot for slot in slots if slot <= now)


def fetch(target: str) -> list[tuple[str, str, str, dict]] | JobsApiError:
    """한 곳에서 지금 뽑는 공고 전부를 (id, 회사, 제목, 원본)으로."""
    try:
        raws = jobs_api.fetch_all() if target == PUBLIC else private_jobs.fetch(target)
        # 쌓기 전에 한 번 정리해 봐서, 읽을 수 없는 모양이면 이곳만 실패로 본다
        jobs = [jobs_api.summarize(raw) if target == PUBLIC else private_jobs.clean(target, raw, date.today()) for raw in raws]
        return [(str(job["id"]), job["company"], job["title"], raw) for job, raw in zip(jobs, raws)]
    except JobsApiError as e:
        return e
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        return JobsApiError(f"공고의 모양이 바뀌어서 읽지 못했어요 ({type(e).__name__}).")


def to_collect(runs: dict, force: bool) -> tuple[list[str], dict[str, str]]:
    """(지금 모을 곳, 방금 실패해서 이번에는 건너뛸 곳과 까닭)"""
    now = datetime.now()
    todo, skip = [], {}
    for target in TARGETS:
        run = runs.get(target)
        if not force and run and run["ok"] and datetime.fromisoformat(run["ok"]) >= last_slot(now):
            continue
        if not force and run and run["error"] and now - datetime.fromisoformat(run["tried"]) < RETRY:
            skip[target] = run["error"]
        else:
            todo.append(target)
    return todo, skip


def refresh(force: bool = False) -> dict[str, str]:
    """정해진 시각이 지났는데 아직 모으지 않은 곳만 모은다. 모으지 못한 곳과 까닭을 돌려준다."""
    with store.connect() as db:
        todo, failed = to_collect(store.last_runs(db), force)
        if not todo:
            return failed
        with store.writing(db):  # 다른 프로그램이 모으는 중이면 끝날 때까지 기다리고, 그사이 모아졌으면 다시 모으지 않는다
            todo, failed = to_collect(store.last_runs(db), force)
            at = datetime.now().isoformat()
            with ThreadPoolExecutor(len(TARGETS)) as pool:
                results = dict(zip(todo, pool.map(fetch, todo)))
            for target, found in results.items():
                if not isinstance(found, JobsApiError):
                    store.save(db, target, found, at)
                    continue
                failed[target] = str(found)
                if not isinstance(found, KeyProblem):  # 인증키는 고치자마자 다시 해 볼 수 있게 실패로 적지 않는다
                    store.save_failure(db, target, str(found), at)
    return failed


# ---------- 꺼내기 ----------
def load(source: str | None = None) -> tuple[list[dict], list[dict], dict[str, Any]]:
    """(공공 공고를 API가 준 모양 그대로, 정리한 민간 공고, 언제 모은 것인지). source는 '공공'이나 '민간', 비우면 둘 다."""
    failed = refresh()
    targets = [t for t in TARGETS if source is None or (t == PUBLIC) == (source == "공공")]
    today = f"{date.today():%Y%m%d}"
    public, private = [], []
    with store.connect() as db:
        done = {t: datetime.fromisoformat(run["ok"]) for t, run in store.last_runs(db).items() if run["ok"] and t in targets}
        for target, raw, seen in store.open_jobs(db, targets):
            if target != PUBLIC:
                private.append(private_jobs.clean(target, raw, seen.date()))
            elif (raw.get("pbancEndYmd") or today) >= today:  # 모은 뒤에 마감일이 지난 공고는 뺀다
                public.append(raw)
    public.sort(key=lambda raw: int(raw["recrutPblntSn"]), reverse=True)  # 둘 다 최근에 올라온 것부터
    private.sort(key=lambda job: job["posted"] or "", reverse=True)
    if not done:
        raise JobsApiError(next((failed[t] for t in targets if t in failed), "아직 모은 공고가 없어요."))
    about: dict[str, Any] = {"collected_at": f"{max(done.values()):%Y-%m-%d %H:%M}"}
    if missed := {TARGETS[t]: f"{done[t]:%m월 %d일 %H:%M}에 모은 자료 ({failed[t]})" if t in done else f"자료 없음 ({failed[t]})"
                  for t in targets if t in failed}:
        about["not_updated"] = missed
    return public, private, about


def saved(job_id: str) -> tuple[dict, str | None] | None:
    """쌓아 둔 공고 하나(공공은 API가 준 모양, 민간은 정리한 모양)와 마감된 것을 안 때. 마감된 공고도 찾는다."""
    refresh()
    with store.connect() as db:
        row = store.one_job(db, job_id)
    if not row:
        return None
    raw = json.loads(row["data"])
    if row["target"] == PUBLIC:
        return raw, row["closed_at"]
    if row["target"] not in TARGETS:  # 목록에서 뺀 회사
        return None
    return private_jobs.clean(row["target"], raw, datetime.fromisoformat(row["last_seen"]).date()), row["closed_at"]


def public_companies() -> list[str]:
    """공고를 올린 적이 있는 공공기관. 인터넷에 접속하지 않고 쌓아 둔 것에서만 찾는다."""
    with store.connect() as db:
        return store.companies(db, PUBLIC)


def last_collected() -> str | None:
    """마지막으로 모은 때. 화면에 보여줄 때 쓰고, 새로 모으지는 않는다."""
    with store.connect() as db:
        return max((run["ok"] for run in store.last_runs(db).values() if run["ok"]), default=None)


# ---------- 저절로 모으기 ----------
def launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def schedule() -> str:
    """맥의 예약 실행(launchd)에 등록한다. 잠자고 있던 맥은 깨어날 때 놓친 것을 한 번 실행한다."""
    if sys.platform != "darwin":
        return "저절로 모으기는 맥에서만 등록할 수 있어요. 다른 컴퓨터에서는 cron 같은 예약 기능에 이 파일을 등록해 주세요."
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [sys.executable, str(Path(__file__).resolve())],
        "StartCalendarInterval": [{"Hour": hour, "Minute": 0} for hour in HOURS],
        "StandardOutPath": str(LOG_FILE), "StandardErrorPath": str(LOG_FILE),
        "ProcessType": "Background",
    }))
    domain = f"gui/{os.getuid()}"
    launchctl("bootout", f"{domain}/{LABEL}")  # 전에 등록한 것이 있으면 바꾼다
    result = launchctl("bootstrap", domain, str(PLIST))
    if result.returncode:
        PLIST.unlink()
        return f"등록하지 못했어요: {result.stderr.strip()}"
    return f"매일 {', '.join(f'{hour}시' for hour in HOURS)}에 저절로 모을게요. 끄려면 --unschedule을 붙여 실행하세요."


def unschedule() -> str:
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    if not PLIST.exists():
        return "등록된 것이 없어요."
    PLIST.unlink()
    return "저절로 모으기를 껐어요. 이제는 공고를 볼 때 모아요."


def report(failed: dict[str, str]) -> str:
    with store.connect() as db:
        at = max(run["tried"] for run in store.last_runs(db).values()) if store.last_runs(db) else None
        total, added, closed = db.execute("SELECT SUM(total), SUM(added), SUM(closed) FROM runs WHERE at = ? AND error IS NULL", (at,)).fetchone()
    lines = [f"{datetime.now():%Y-%m-%d %H:%M} 공고 {total or 0}개 (새 공고 {added or 0}개, 마감 {closed or 0}개)"]
    return "\n".join(lines + [f"  모으지 못함 - {TARGETS[target]}: {why}" for target, why in failed.items()])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="채용공고를 모아 data/jobs.db에 쌓는다.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--schedule", action="store_true", help=f"매일 {', '.join(f'{h}시' for h in HOURS)}에 저절로 모으기 (맥 전용)")
    choice.add_argument("--unschedule", action="store_true", help="저절로 모으기 끄기")
    args = parser.parse_args()
    if args.schedule:
        print(schedule())
    elif args.unschedule:
        print(unschedule())
    else:
        try:
            print(report(refresh(force=True)))
        except JobsApiError as e:
            sys.exit(str(e))
