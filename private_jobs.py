"""민간기업이 자기 채용 사이트에 올린 공고를 가져온다.

여기 있는 회사들은 Greenhouse라는 채용 서비스를 쓰고, 그 공고를 누구나 읽을 수 있는 API로 공개한다. 인증키가 필요 없다.
API 설명: https://developers.greenhouse.io/job-board.html
회사를 더하려면 COMPANIES에 한 줄 적는다. 채용 페이지 주소가 job-boards.greenhouse.io/이름 이면 그 이름을 쓴다.
"""

from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

import httpx2

from jobs_api import JobsApiError, days_left, read_cache, shorten, write_cache
from matching import normalize, overlaps

BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"
TIMEOUT = 20
PREVIEW = 500

COMPANIES = {
    "coupang": "쿠팡", "daangn": "당근", "krafton": "크래프톤", "furiosaai": "퓨리오사AI", "moloco": "몰로코",
    "sendbird": "센드버드", "riotgames": "라이엇게임즈", "databricks": "데이터브릭스", "datadog": "데이터독",
    "appier": "애피어", "mongodb": "몽고DB", "cloudflare": "클라우드플레어",
}
# 업종과 규모. 지원했던 회사와 비슷한 곳을 찾을 때 쓴다. 적지 않아도 공고는 나온다
ABOUT = {
    "쿠팡": ("이커머스", "대기업"), "당근": ("IT서비스", "스타트업"), "크래프톤": ("게임", "대기업"),
    "퓨리오사AI": ("반도체", "스타트업"), "몰로코": ("광고", "외국계"), "센드버드": ("IT서비스", "외국계"),
    "라이엇게임즈": ("게임", "외국계"), "데이터브릭스": ("IT서비스", "외국계"), "데이터독": ("IT서비스", "외국계"),
    "애피어": ("광고", "외국계"), "몽고DB": ("IT서비스", "외국계"), "클라우드플레어": ("IT서비스", "외국계"),
}

IN_KOREA = re.compile(r"korea|seoul|서울|pangyo|판교", re.I)
TEST_POSTING = re.compile(r"\btest\b", re.I)  # 회사가 시험 삼아 올려 둔 공고

# 희망 직무에 왼쪽 말이 들어 있으면 공고 제목에서 오른쪽을 찾는다
JOB_WORDS = {
    ("백엔드", "서버", "backend"): r"back.?end|server|서버|백엔드",
    ("프론트", "웹개발", "frontend"): r"front.?end|프론트|\bweb\b",
    ("앱개발", "모바일", "안드로이드", "ios"): r"android|\bios\b|mobile|모바일",
    ("데이터",): r"\bdata\b|데이터|analyst|analytics",
    ("인공지능", "머신러닝", "ai"): r"machine learning|\bml\b|\bai\b|\bllm\b|머신러닝|인공지능|algorithm",
    ("보안",): r"secur|보안",
    ("전산", "시스템", "인프라", "네트워크", "클라우드"): r"infra|\bsre\b|reliability|devops|system|network|platform|cloud|\bit\b|인프라|시스템|네트워크|전산",
    ("기획", "pm"): r"product manager|product owner|program manager|\bpm\b|\bpo\b|기획",
    ("디자인",): r"designer|디자이너|디자인",
    ("마케팅",): r"marketing|마케팅|마케터",
    ("영업", "세일즈"): r"\bsales\b|account (executive|manager)|영업|세일즈",
    ("인사", "채용"): r"\bhr\b|recruit|people|인사|채용",
    ("품질", "qa"): r"\bqa\b|quality|test automation|품질",
    ("회계", "재무"): r"account(ing|ant)|financ|회계|재무",
}
ANY_DEVELOPER = r"software|engineer|developer|개발|엔지니어"  # 위에 없고 'IT', '개발'처럼 넓게 말했을 때
DEVELOPER_HINTS = ("it", "개발", "소프트웨어", "프로그래", "엔지니어")

# ---------- 신입이 지원할 수 있는지 ----------
ENTRY, EXPERIENCED, UNCLEAR = "신입 가능", "경력", "확인 필요"
ENTRY_TITLE = re.compile(r"신입|인턴|\bintern(ship)?\b|new ?grad|junior|주니어|entry.?level", re.I)
ENTRY_TEXT = re.compile(r"신입(?!\s*일 경우)|경력\s*무관|entry.?level|new ?grad", re.I)
SENIOR_TITLE = re.compile(r"senior|\bsr\b|경력직|staff|principal|\blead\b|\bhead\b|director|\bvp\b|vice president|시니어|총괄|디렉터|팀장|리드|책임자", re.I)
YEARS = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:년?\s*[~\-–]\s*\d{1,2}\s*년|년\s*(?:이상|차|내외|정도|\+)"
    r"|(?:[~\-–]\s*\d{1,2}\s*)?\+?\s*(?:or more\s+)?(?:years?|yrs)\b)", re.I)

DEADLINE = re.compile(r"(?:(\d{4})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일(?:(?!입사|\d\s*월)[^\n]){0,25}?(?:까지|마감)")

# ---------- 공고 글에서 자격 요건과 우대 사항 찾기 ----------
REQUIRED = re.compile(r"자격\s*요건|지원\s*자격|지원\s*요건|필수\s*요건|이런 분(과|을)|qualifications|requirements|who you are|look(ing)? for|you (need to )?have|you bring|will have$|be this person", re.I)
PREFERRED = re.compile(r"우대|더 좋아요|preferred|desired|nice to have|bonus|plus", re.I)
OTHER = re.compile(r"전형|근무|고용|채용 절차|참고|혜택|복지|유의|개인정보|benefits|process|recruitment|details|about|equal opportunity|privacy|why join|합류", re.I)


def to_text(content: str) -> str:
    """HTML로 된 공고를 줄바꿈이 있는 글로 바꾼다."""
    text = html.unescape(content or "")
    text = re.sub(r"(?i)<li[^>]*>", "\n- ", text)
    text = re.sub(r"(?i)</?(p|div|h\d|ul|ol|br|tr|li)\b[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    return re.sub(r"\s*\n\s*", "\n", text).strip().replace("\n-\n", "\n- ")


def sections(text: str) -> tuple[str, str]:
    """(자격 요건, 우대 사항). 제목 줄을 찾지 못하면 빈 글이다."""
    found: dict[str, list[str]] = {"required": [], "preferred": []}
    now = None
    for line in text.split("\n"):
        if len(line) < 60 and not line.startswith(("-", "•", "ㆍ", "·", "*", "※")):
            if PREFERRED.search(line):
                now = "preferred"
                continue
            if REQUIRED.search(line):
                now = "required"
                continue
            if OTHER.search(line):
                now = None
        if now:
            found[now].append(line)
    return "\n".join(found["required"]), "\n".join(found["preferred"])


def judge_career(title: str, required: str, text: str, stated: str | None) -> tuple[str, int | None]:
    """신입이 지원할 수 있는지와, 적혀 있는 최소 경력 햇수."""
    years = min((int(y) for y in YEARS.findall(f"{title}\n{required}")), default=None)
    if stated == "경력":
        return EXPERIENCED, years
    if stated:  # 회사가 '신입' 또는 '신입/경력'이라고 표시했지만 글에는 몇 년 이상이라고 적은 공고가 있다
        return (UNCLEAR if (years or 0) >= 2 else ENTRY), years
    if "신입" in title:
        return ENTRY, years
    if years:
        return EXPERIENCED, years
    if ENTRY_TITLE.search(title) or ENTRY_TEXT.search(text) or years == 0:
        return ENTRY, years
    return (EXPERIENCED if SENIOR_TITLE.search(title) else UNCLEAR), years


def find_deadline(text: str, today: date) -> str | None:
    """마감일 칸은 비어 있고 글에만 '1월 10일까지'처럼 적은 공고가 있다.

    연도가 없으면 오늘과 가까운 앞날로 본다. 예전에 올린 공고를 고쳐 쓰는 회사가 있어서 올린 날로는 알 수 없다.
    """
    if not (match := DEADLINE.search(text)):
        return None
    year, month, day = (int(x) if x else None for x in match.groups())
    try:
        if year:
            return date(year, month, day).isoformat()
        found = date(today.year, month, day)
        return (found if (today - found).days <= 30 else date(today.year + 1, month, day)).isoformat()
    except ValueError:  # 13월 같은 오타
        return None


def clean(company: str, raw: dict) -> dict | None:
    """API가 준 공고 하나를 정리한다. 한국 근무가 아니면 None."""
    place = raw["location"]["name"]
    offices = ", ".join(o["name"] for o in raw.get("offices") or [] if o.get("name"))
    if TEST_POSTING.search(place) or not IN_KOREA.search(f"{place} {offices}"):
        return None
    extra = {m["name"]: m["value"] for m in raw.get("metadata") or [] if isinstance(m["value"], str)}
    title, text = raw["title"].strip(), to_text(raw.get("content", ""))
    required, preferred = sections(text)
    career, years = judge_career(title, required, text, extra.get("Prior Experience"))
    return {
        "id": f"{company}-{raw['id']}", "company": COMPANIES[company], "title": title,
        "location": place if IN_KOREA.search(place) else offices, "career": career, "min_years": years,
        "employment": extra.get("Employment Type"), "posted": (raw.get("first_published") or "")[:10] or None,
        "deadline": (raw.get("application_deadline") or "")[:10] or find_deadline(text, date.today()), "url": raw["absolute_url"],
        "required": required, "preferred": preferred, "text": text,
    }


def fetch(company: str) -> list[dict] | None:
    try:
        response = httpx2.get(BOARD_URL.format(company), params={"content": "true"}, timeout=TIMEOUT)
        response.raise_for_status()
        return [job for raw in response.json()["jobs"] if (job := clean(company, raw))]
    except (httpx2.HTTPError, ValueError, KeyError):
        return None


def load_all() -> tuple[list[dict], list[str]]:
    """(모든 회사의 한국 공고, 가져오지 못한 회사)"""
    if (saved := read_cache("private_jobs.json", list(COMPANIES))) is not None:
        return saved, []
    with ThreadPoolExecutor(6) as pool:
        results = dict(zip(COMPANIES, pool.map(fetch, COMPANIES)))
    jobs = [job for found in results.values() for job in found or []]
    failed = [COMPANIES[c] for c, found in results.items() if found is None]
    if len(failed) == len(COMPANIES):
        raise JobsApiError("민간기업 채용 사이트에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.")
    if not failed:
        write_cache("private_jobs.json", list(COMPANIES), jobs)
    return jobs, failed


def title_pattern(jobs: list[str]) -> str | None:
    """희망 직무를 공고 제목에서 찾을 말로 바꾼다."""
    patterns = []
    for job in jobs:
        name = normalize(job)
        found = [pattern for hints, pattern in JOB_WORDS.items() if any(hint in name for hint in hints)]
        if not found:
            found = [ANY_DEVELOPER if any(hint in name for hint in DEVELOPER_HINTS) else re.escape(job)]
        patterns += found
    return "|".join(dict.fromkeys(patterns)) or None


def summarize(job: dict) -> dict[str, Any]:
    return {
        **{k: v for k, v in job.items() if k not in ("text", "required", "preferred") and v is not None},
        "days_left": days_left(job["deadline"]),
        "required": shorten(job["required"], PREVIEW), "preferred": shorten(job["preferred"], PREVIEW),
    }


def search(jobs: list[str], company: str | None, career: str | None, keyword: str | None, page: int, limit: int) -> dict[str, Any]:
    found, failed = load_all()
    if company:
        found = [j for j in found if overlaps(company, j["company"]) or overlaps(company, j["id"].split("-")[0])]
    if pattern := title_pattern(jobs):
        found = [j for j in found if re.search(pattern, j["title"], re.I)]
    if keyword:
        found = [j for j in found if normalize(keyword) in normalize(j["title"] + j["text"])]
    counts = {c: sum(j["career"] == c for j in found) for c in (ENTRY, UNCLEAR, EXPERIENCED)}
    if career == "신입":
        found = [j for j in found if j["career"] != EXPERIENCED]
    elif career == "경력":
        found = [j for j in found if j["career"] != ENTRY]
    found.sort(key=lambda j: j["posted"] or "", reverse=True)
    if career == "신입":  # 신입이라고 적힌 공고를 먼저 보여준다
        found.sort(key=lambda j: j["career"] != ENTRY)
    start = (page - 1) * limit
    return {
        "total": len(found), "by_career": counts, "has_more": start + limit < len(found),
        "jobs": [summarize(j) for j in found[start:start + limit]], "failed_companies": failed,
    }


def detail(job_id: str) -> dict[str, Any]:
    job = next((j for j in load_all()[0] if j["id"] == job_id), None)
    if not job:
        raise JobsApiError(f"'{job_id}' 공고를 찾지 못했어요. 마감됐거나 번호가 틀렸을 수 있어요.")
    return {k: v for k, v in job.items() if k not in ("required", "preferred")} | {"days_left": days_left(job["deadline"])}
