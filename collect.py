"""채용공고를 모아 data/jobs.db에 쌓고, 쌓아 둔 공고를 꺼내 준다.

모아 달라고 할 때만 모은다. 채팅에서 말하거나(collect_jobs 도구), 화면의 '새로 모으기'를 누르거나, 아래처럼 실행한다.
한 번도 모으지 않은 곳만 공고를 처음 볼 때 모은다. 새로 모으지 못하면 쌓아 둔 공고를 그대로 쓰고 언제 것인지 알려 준다.

.venv/bin/python collect.py               지금 모으기
.venv/bin/python collect.py --schedule    매일 정해진 시각(HOURS)에 저절로 모으기 켜기 (맥 전용, 처음에는 꺼져 있음)
.venv/bin/python collect.py --unschedule  저절로 모으기 끄기
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any

import jobs_api
import private_jobs
import store
from jobs_api import JobsApiError

HOURS = (8, 18)  # 저절로 모으기를 켰을 때 모으는 시각. 고친 뒤에는 --schedule을 다시 실행한다

PUBLIC = "public"
TARGETS = {PUBLIC: "공공기관", **private_jobs.COMPANIES}

LABEL = "job-prep-mcp.collect"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG_FILE = store.DATA_DIR / "collect.log"


# ---------- 모으기 ----------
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


def gather(everything: bool) -> None:
    """공고를 모아 쌓는다. everything이 False면 한 번도 모으지 못한 곳만 모은다."""
    def todo() -> list[str]:
        runs = store.last_runs(db)
        return [t for t in TARGETS if everything or t not in runs or not runs[t]["ok"]]

    with store.connect() as db:
        if not todo():
            return
        with store.writing(db):  # 다른 프로그램이 모으는 중이면 끝날 때까지 기다렸다가, 그사이 모아졌는지 다시 본다
            targets, at = todo(), datetime.now().isoformat()
            with ThreadPoolExecutor(len(TARGETS)) as pool:
                results = dict(zip(targets, pool.map(fetch, targets)))
            for target, found in results.items():
                if isinstance(found, JobsApiError):
                    store.save_failure(db, target, str(found), at)
                else:
                    store.save(db, target, found, at)


def collect_now() -> dict[str, Any]:
    """지금 전부 새로 모으고, 얼마나 바뀌었는지 돌려준다."""
    gather(everything=True)
    with store.connect() as db:
        runs = store.last_runs(db)
        at = max(run["tried"] for run in runs.values())
        counts = db.execute("SELECT SUM(total) AS total, SUM(added) AS added, SUM(closed) AS closed FROM runs WHERE at = ?", (at,)).fetchone()
    if not any(run["ok"] == at for run in runs.values()):
        kept = "전에 모은 공고를 그대로 쓸게요. " if any(run["ok"] for run in runs.values()) else ""
        raise JobsApiError(f"공고를 새로 모으지 못했어요. {kept}까닭: {runs[PUBLIC]['error']}")
    return {**{key: counts[key] or 0 for key in counts.keys()}, **about(runs, list(TARGETS))}


# ---------- 꺼내기 ----------
def about(runs: dict, targets: list[str]) -> dict[str, Any]:
    """이 자료를 언제 모았는지. 마지막에 모으지 못한 곳이 있으면 그것도."""
    done = {t: datetime.fromisoformat(runs[t]["ok"]) for t in targets if t in runs and runs[t]["ok"]}
    result: dict[str, Any] = {"collected_at": f"{max(done.values()):%Y-%m-%d %H:%M}"} if done else {}
    if days := (date.today() - max(done.values()).date()).days if done else 0:
        result["days_old"] = days
    if missed := {TARGETS[t]: f"{done[t]:%m월 %d일 %H:%M}에 모은 자료 ({runs[t]['error']})" if t in done else f"자료 없음 ({runs[t]['error']})"
                  for t in targets if t in runs and runs[t]["error"]}:
        result["not_updated"] = missed
    return result


def load(source: str | None = None) -> tuple[list[dict], list[dict], dict[str, Any]]:
    """(공공 공고를 API가 준 모양 그대로, 정리한 민간 공고, 언제 모은 것인지). source는 '공공'이나 '민간', 비우면 둘 다."""
    gather(everything=False)
    targets = [t for t in TARGETS if source is None or (t == PUBLIC) == (source == "공공")]
    today = f"{date.today():%Y%m%d}"
    public, private = [], []
    with store.connect() as db:
        runs = store.last_runs(db)
        for target, raw, seen in store.open_jobs(db, targets):
            if target != PUBLIC:
                private.append(private_jobs.clean(target, raw, seen.date()))
            elif (raw.get("pbancEndYmd") or today) >= today:  # 모은 뒤에 마감일이 지난 공고는 뺀다
                public.append(raw)
    if not any(runs[t]["ok"] for t in targets):
        raise JobsApiError(runs[targets[0]]["error"])
    public.sort(key=lambda raw: int(raw["recrutPblntSn"]), reverse=True)  # 둘 다 최근에 올라온 것부터
    private.sort(key=lambda job: job["posted"] or "", reverse=True)
    return public, private, about(runs, targets)


def saved(job_id: str) -> tuple[dict, str | None] | None:
    """쌓아 둔 공고 하나(공공은 API가 준 모양, 민간은 정리한 모양)와 마감된 것을 안 때. 마감된 공고도 찾는다."""
    gather(everything=False)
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
    return "저절로 모으기를 껐어요. 이제는 모아 달라고 할 때만 모아요."


def report(result: dict[str, Any]) -> str:
    lines = [f"{result['collected_at']} 공고 {result['total']}개 (새 공고 {result['added']}개, 마감 {result['closed']}개)"]
    return "\n".join(lines + [f"  모으지 못함 - {name}: {why}" for name, why in result.get("not_updated", {}).items()])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="채용공고를 모아 data/jobs.db에 쌓는다.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--schedule", action="store_true", help=f"매일 {', '.join(f'{h}시' for h in HOURS)}에 저절로 모으기 켜기 (맥 전용)")
    choice.add_argument("--unschedule", action="store_true", help="저절로 모으기 끄기")
    args = parser.parse_args()
    if args.schedule:
        print(schedule())
    elif args.unschedule:
        print(unschedule())
    else:
        try:
            print(report(collect_now()))
        except JobsApiError as e:
            sys.exit(str(e))
