"""지금 열려 있는 공공·민간 공고를 한 모양으로 모으고, 내 스펙에 맞을 만한 것부터 줄 세운다.

공고 글에서 학력, 경력, 어학 점수, 자격증, 기술 이름처럼 글자로 확인되는 것만 뽑아 비교한다.
'펌웨어 개발 경험' 같은 문장은 판단하지 않고 원문을 함께 넘겨서 Claude가 읽고 판단하게 한다.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import jobs_api
import matching as m
import private_jobs
from jobs_api import JobsApiError

PUBLIC, PRIVATE = "공공", "민간"
PER_COMPANY = 2  # 한 회사가 추천을 다 차지하지 않게 회사마다 보여줄 최대 개수
CUT_MARK = jobs_api.CUT_MARK

# ---------- 희망 직무와 공공 공고 맞추기 ----------
# 희망 직무에 왼쪽 말이 들어 있으면 공고 제목과 자격 글에서 오른쪽을 찾는다
IT = r"(?<![A-Za-z])(?:IT|ICT)(?![A-Za-z])"
PUBLIC_WORDS = {
    ("데이터",): r"데이터",
    ("전산", "시스템", "인프라", "네트워크", "클라우드", "백엔드", "프론트", "웹개발", "앱개발", "개발자", "소프트웨어", "프로그래", "it"):
        rf"전산(?!회계|세무|화|\s*활용|자료|응용)|정보시스템|정보화|소프트웨어|{IT}",
    ("보안",): r"정보보안|(?<!개인)정보보호(?!법)|개인정보\s*보호(?!법)|보안관제|사이버\s*(?:보안|안전|위협|침해)",
    ("인공지능", "머신러닝", "ai"): r"인공지능|(?<![A-Za-z])AI(?![A-Za-z])|머신러닝",
    ("품질", "qa"): r"품질",
}
JOB_ENDING = re.compile(r"\s*(담당자?|관리자?|업무|직무|직)$")

# ---------- 글에서 뽑아낼 것 ----------
PUBLIC_DEGREES = {"중졸이하": "고졸", "고졸": "고졸", "대졸(2~3년)": "전문학사", "대졸(4년)": "학사", "석사": "석사", "박사": "박사"}
AS_DEGREE = r"(?=\s*(?:or\b|/|degree|in\b|학위))"  # MS Office의 MS나 Business Analyst(BA)를 학위로 읽지 않게
DEGREE_WORDS = {
    "전문학사": r"전문학사|전문대|초대졸",
    "학사": rf"(?<!전문)학사|(?<!초)대졸|4년제|(?<!전문)대학교?\s*졸업|bachelor|\bB\.?[SA]\b\.?{AS_DEGREE}",
    "석사": rf"석사|master[’']?s|\bM\.?S\b\.?{AS_DEGREE}|\bMBA\b",
    "박사": r"박사|ph\.?\s?d",
}
FLEXIBLE = re.compile(r"준하는|동등|equivalent|or related experience", re.I)
# 신입에게는 어려운 자리라는 신호
LEADER = re.compile(r"교수|본부장|부장|원장|센터장|단장|실장|처장|감사|이사장|임원|박사\s*후")
VETERAN = re.compile(r"extensive|proven (experience|track)|풍부한", re.I)
TEMPORARY = re.compile(r"일용|단기|대체|육아휴직|아르바이트")
TALENT_POOL = re.compile(r"talent (network|pool|community)|인재\s*풀|인재\s*등록|채용\s*관심|expression of interest", re.I)
ATTACHED = re.compile(r"(붙임|첨부|공고문|직무기술서|직무설명서).{0,15}(참조|참고|확인)")
PUBLIC_YEARS = re.compile(r"(\d{1,2})\s*년\s*(?:이상|\(공고일)|(?:경력|근무).{0,6}?(\d{1,2})\s*년")

CERTIFICATES = re.compile(
    r"[가-힣]{2,12}(?:기술사|산업기사|기사|기능장|기능사)(?![가-힣]*\s*(?:자격|경력)?\s*제외)|SQL[DP]\b|ADsP|\bADP\b|CISSP|CISA\b|CISM\b|CPPG|ISMS-P|"
    r"CCNA|CCNP|AWS SAA|\bPMP\b|개인정보관리사|네트워크관리사|리눅스마스터|사회조사분석사|컴퓨터활용능력\s*[12]급|한국사능력검정시험")
NOT_CERTIFICATES = {"산업기사", "운전기사", "관련기사", "국가기술사"}
LANGUAGES = {
    "TOEIC": r"(?:TOEIC|토익)(?!\s*(?:speaking|스피킹|S))[^\n\d]{0,12}(\d{3})",
    "TOEIC Speaking": r"(?:TOEIC\s*Speaking|토익\s*스피킹)[^\n\d]{0,12}(\d{3})",
    "OPIc": r"OPIC[^\n]{0,10}?(AL|IH|IM[123]?|IL)\b",
    "JLPT": r"JLPT[^\n\d]{0,6}N?([1-5])",
    "HSK": r"HSK[^\n\d]{0,6}([1-6])",
}
SKILLS = {
    "Python": r"python|파이썬", "SQL": r"\bsql\b", "Java": r"\bjava\b|자바(?!스크립트)", "Kotlin": r"kotlin|코틀린",
    "JavaScript": r"javascript|자바스크립트", "TypeScript": r"typescript|타입스크립트", "React": r"\breact\b|리액트",
    "Node.js": r"node\.?js", "Go": r"(?-i:\bGo\b(?!\s*-?\s*to\b)|\bGolang\b)", "Rust": r"\brust\b", "C++": r"\bC\+\+", "C": r"(?-i:\bC(?=/C\+\+| 언어|언어)|\bin C\b(?!\+|#))",
    "C#": r"\bC#", "Scala": r"\bscala\b", "R": r"(?-i:(?<=[,/(] )R(?=[,/) ])|(?<=[,/(])R(?=[,/)]))", "Spring": r"\bspring\b|스프링",
    "Django": r"django", "FastAPI": r"fastapi", "Linux": r"linux|리눅스(?!마스터)", "AWS": r"\baws\b(?!\s*SAA)", "Azure": r"\bazure\b",
    "GCP": r"\bgcp\b|google cloud", "Docker": r"docker|도커", "Kubernetes": r"kubernetes|쿠버네티스|\bk8s\b", "Terraform": r"terraform",
    "Kafka": r"kafka|카프카", "Spark": r"\bspark\b", "Airflow": r"airflow", "Hadoop": r"hadoop|하둡", "Snowflake": r"snowflake",
    "BigQuery": r"bigquery", "MySQL": r"mysql", "PostgreSQL": r"postgres", "Oracle": r"\boracle\b|오라클", "Redis": r"\bredis\b",
    "Tableau": r"tableau|태블로", "Power BI": r"power\s?bi", "Looker": r"looker", "Excel": r"\bexcel\b|엑셀", "PyTorch": r"pytorch|파이토치",
    "TensorFlow": r"tensorflow|텐서플로", "Pandas": r"pandas|판다스", "Git": r"\bgit\b", "Jenkins": r"jenkins", "Figma": r"figma|피그마",
    "Photoshop": r"photoshop|포토샵", "Illustrator": r"illustrator|일러스트레이터", "SAP": r"\bSAP\b", "MATLAB": r"matlab", "Unity": r"\bunity\b|유니티",
}


# ---------- 공고를 한 모양으로 ----------
def from_public(raw: dict) -> dict:
    job = jobs_api.summarize(raw, None)
    degrees = [d.strip() for d in (job.get("degree") or "").split(",")]
    needed = [m.DEGREES.index(PUBLIC_DEGREES[d]) for d in degrees if d in PUBLIC_DEGREES]
    required = job.get("qualification") or ""
    return {
        "source": PUBLIC, "id": str(job["id"]), "company": job["company"], "title": job["title"], "industry": "공공", "size": "공기업",
        "region": job.get("region"), "career": job.get("career"), "hire_type": job.get("hire_type"), "degree": job.get("degree"), "headcount": job.get("headcount"),
        "deadline": job.get("deadline"), "days_left": job.get("days_left"), "url": job["url"],
        "fields": [f.strip() for f in (job.get("field") or "").split(",")],
        "min_degree": m.DEGREES[min(needed)] if needed and "학력무관" not in degrees else None,
        "required": required, "preferred": job.get("preferred") or "",
        "see_attachment": len(required) < 150 or bool(ATTACHED.search(required)),
    }


def from_private(job: dict) -> dict:
    place = job["location"]
    region = "서울" if re.search(r"seoul|서울", place, re.I) else "경기" if re.search(r"pangyo|판교|hwaseong", place, re.I) else None
    industry, size = private_jobs.ABOUT.get(job["company"], (None, None))
    return {
        "source": PRIVATE, "id": job["id"], "company": job["company"], "title": job["title"], "industry": industry, "size": size,
        "region": region, "career": job["career"], "min_years": job["min_years"], "hire_type": job["employment"],
        "deadline": job["deadline"], "days_left": jobs_api.days_left(job["deadline"]), "url": job["url"],
        # 자격 요건 제목을 못 찾은 공고는 글 전체를 요건으로 본다
        "required": job["required"] or job["text"], "preferred": job["preferred"], "see_attachment": False,
    }


def load(source: str | None = None) -> tuple[list[dict], list[str]]:
    """(지금 열려 있는 공고, 가져오지 못한 곳). 한쪽이 안 되면 되는 쪽만 돌려준다."""
    found, failed, errors = [], [], []
    if source != PRIVATE:
        try:
            found += [from_public(raw) for raw in jobs_api.load_all()]
        except JobsApiError as e:
            errors.append(e)
            failed.append(f"공공기관 전체: {e}")
    if source != PUBLIC:
        try:
            jobs, missing = private_jobs.load_all()
            found += [from_private(j) for j in jobs if not TALENT_POOL.search(j["title"])]
            failed += missing
        except JobsApiError as e:
            errors.append(e)
            failed.append(f"민간기업 전체: {e}")
    if errors and not found:
        raise errors[0]
    # 민간은 글에 적힌 날이 지났어도 사이트에 남아 있으면 기간을 늘린 것일 수 있어서 빼지 않는다
    return [o for o in found if o["source"] == PRIVATE or (o["days_left"] or 0) >= 0], failed


def find(job_id: str) -> dict | None:
    """공고 하나. 공공은 숫자, 민간은 'daangn-…' 모양의 id다."""
    return next((o for o in load(PUBLIC if job_id.isdigit() else PRIVATE)[0] if o["id"] == job_id), None)


# ---------- 희망 직무와 얼마나 맞는지 ----------
class Wanted:
    """희망 직무를 공고에서 찾을 말로 바꿔 둔 것."""

    def __init__(self, jobs: list[str]) -> None:
        self.jobs = jobs
        self.fields = set(jobs_api.fields_for_jobs(jobs))
        self.private = private_jobs.title_pattern(jobs)
        words, titles = [], []
        for job in jobs:
            name = m.normalize(job)
            known = [p for hints, p in PUBLIC_WORDS.items() if any(h in name for h in hints)]
            words += known
            # 표에 없는 직무('인사' 등)는 자격 글의 '인사규정' 같은 말에도 걸려서 제목에서만 찾는다
            titles += known or [re.escape(JOB_ENDING.sub("", job.strip()) or job)]
        self.text = "|".join(dict.fromkeys(words)) or None
        self.title = "|".join(dict.fromkeys(titles)) or None

    def score(self, opening: dict) -> float:
        """0이면 관련 없음. 제목에 직무가 있으면 가장 높다."""
        if not self.jobs:
            return 1.0
        if opening["source"] == PRIVATE:
            return 3.0 if re.search(self.private, opening["title"], re.I) else 0.0
        if re.search(self.title, opening["title"], re.I):
            return 3.0
        in_field = bool(self.fields & set(opening["fields"]))
        in_text = bool(self.text and re.search(self.text, opening["required"]))
        if in_field:
            return 2.5 if in_text else 1.5 if len(opening["fields"]) <= 2 else 1.0
        return 1.5 if in_text else 0.0


def focus(text: str, pattern: str | None, length: int) -> tuple[str, bool]:
    """(보여줄 글, 줄였는지). 여러 분야를 한 번에 뽑는 긴 공고에서는 희망 직무가 나오는 부분만 골라낸다."""
    if len(text) <= length:
        return text, False
    lines, picked = text.split("\n"), []
    for i, line in enumerate(lines):
        if not pattern or not re.search(pattern, line) or i in picked:
            continue
        picked.append(i)
        mark = line.strip()[0]  # 같은 기호로 시작하는 줄이나 빈 줄이 나오면 다음 분야로 본다
        for j in range(i + 1, min(i + 8, len(lines))):
            if not lines[j].strip() or lines[j].strip()[0] == mark:
                break
            picked.append(j)
    if not picked:
        return text[:length] + CUT_MARK, True
    found = "\n".join(lines[i] for i in sorted(set(picked)))
    return "(희망 직무가 나오는 부분만)\n" + (found if len(found) <= length else found[:length] + CUT_MARK), True


# ---------- 내 스펙과 비교 ----------
def names_in(text: str, table: dict[str, str]) -> list[str]:
    return [name for name, pattern in table.items() if re.search(pattern, text, re.I)]


def requirements(opening: dict, text: str) -> list[dict]:
    """글에서 뽑은 필수 요건. text는 희망 직무 부분만 고른 글이다."""
    found: list[dict] = []
    if opening["source"] == PUBLIC:
        if opening["min_degree"]:
            found.append({"type": "학력", "min": opening["min_degree"]})
        years = [int(a or b) for a, b in PUBLIC_YEARS.findall(text)]
        if opening["career"] == "경력":
            found.append({"type": "경력", "min": min(years, default=None)})
        elif years and re.search(r"경력|근무", text):
            found.append({"type": "경력", "min": min(years), "flexible": True})
    else:
        lines = [line for line in opening["required"].split("\n") if names_in(line, DEGREE_WORDS)]
        if lines:
            level = min(m.DEGREES.index(d) for line in lines for d in names_in(line, DEGREE_WORDS))
            found.append({"type": "학력", "min": m.DEGREES[level], "flexible": any(FLEXIBLE.search(line) for line in lines)})
        if opening["career"] == private_jobs.EXPERIENCED:
            # '2년 이상 또는 그에 준하는 역량'처럼 적은 공고는 신입도 도전해 볼 수 있어서 바로 빼지 않는다
            years = opening["min_years"] or 0
            flexible = 0 < years <= 3 and any(FLEXIBLE.search(x) for x in opening["required"].split("\n") if private_jobs.YEARS.search(x))
            found.append({"type": "경력", "min": opening["min_years"], "flexible": flexible})
        elif opening["min_years"]:
            found.append({"type": "경력", "min": opening["min_years"], "flexible": True})
    return found + mentioned(text)


def is_score(test: str, value: str) -> bool:
    try:
        return m.language_rank(test, value) >= 0
    except ValueError:  # 점수가 아닌 숫자
        return False


def mentioned(text: str) -> list[dict]:
    """글에 이름이 나온 어학 시험, 자격증, 기술."""
    found: list[dict] = []
    highest, lowest = {}, {}  # '일반 700점, 보훈 500점'처럼 기준이 여럿이면 높은 쪽과 비교하고, 그 사이면 원문을 보게 한다
    for test, pattern in LANGUAGES.items():
        scores = sorted((s for s in re.findall(pattern, text, re.I) if is_score(test, s)), key=lambda s: m.language_rank(test, s))
        if scores:
            lowest[test], highest[test] = scores[0], scores[-1]
    if highest:
        found.append({"type": "어학", "any_of": highest, "lowest": lowest})
    certificates = [c for c in dict.fromkeys(CERTIFICATES.findall(text)) if c not in NOT_CERTIFICATES]
    if certificates:
        found.append({"type": "자격증", "names": certificates})
    if skills := names_in(text, SKILLS):
        found.append({"type": "기술", "names": skills})
    return found


def compare(profile: dict, opening: dict, text: str) -> list[dict]:
    required = [{"where": "필수", **m.check(profile, r)} for r in requirements(opening, text)]
    preferred = [{"where": "우대", **m.check(profile, r)} for r in mentioned(opening["preferred"])]
    return required + preferred


def blocked_by(checks: list[dict]) -> str | None:
    """지금 채울 수 없어서 추천에서 빼야 하는 까닭."""
    return next((c["type"] for c in checks if c["type"] in ("학력", "경력") and c["status"] == m.LACK), None)


def points(profile: dict, opening: dict, checks: list[dict], relevance: float) -> float:
    """추천 순서를 정하는 점수. 높을수록 먼저 보여준다."""
    value = {m.MET: 1.0, m.PART: 0.6, m.LACK: 0.0}
    known = [value.get(c["status"], 0.5) for c in checks if c["type"] in ("어학", "자격증", "기술")]
    total = relevance + 1.5 * (sum(known) / len(known) if known else 0.4)
    if any(m.overlaps(r, opening["region"]) for r in profile.get("desired_regions") or []):
        total += 0.7
    if {"정규직", "무기계약직", "청년인턴(채용형)"} & set((opening["hire_type"] or "").split(",")):
        total += 0.5
    if TEMPORARY.search(opening["title"]):
        total -= 0.7

    has_career = any(e["kind"] == "경력" for e in profile.get("experiences") or [])
    if not has_career:
        if "신입" in (opening["career"] or ""):
            total += 0.7
        if any(c["type"] == "경력" for c in checks) or LEADER.search(opening["title"]) or VETERAN.search(opening["required"]):
            total -= 1.2
    return total


# ---------- 보여줄 모양 ----------
def brief(opening: dict) -> dict[str, Any]:
    keys = ("id", "company", "title", "source", "industry", "size", "region", "career", "min_years", "hire_type", "degree", "headcount",
            "deadline", "days_left", "url")
    return {k: opening[k] for k in keys if opening.get(k) is not None}


def with_text(opening: dict, text: str, cut: bool, checks: list[dict], length: int) -> dict[str, Any]:
    item = {**brief(opening), "required": text, "preferred": jobs_api.shorten(opening["preferred"], length), "checks": checks}
    if cut:
        item["truncated"] = True
    if opening["see_attachment"]:
        item["see_attachment"] = True
    return {k: v for k, v in item.items() if v is not None}


def recommend(profile: dict, applications: list[dict], jobs: list[str], region: str | None, source: str | None, limit: int) -> dict[str, Any]:
    """희망 직무에 맞고 학력과 경력으로 막히지 않는 공고를 공공과 민간에서 limit개씩."""
    openings, failed = load(source)
    wanted = Wanted(jobs)
    history = [(a, Wanted([a["job"]])) for a in applications]
    applied = {m.normalize_company(a["company"]) for a in applications}

    ranked: dict[str, list] = {PUBLIC: [], PRIVATE: []}
    left_out = {"학력": 0, "경력": 0}
    skipped, total = set(), 0
    for opening in openings:
        relevance = wanted.score(opening)
        if not relevance or (region and not m.overlaps(region, opening["region"])):
            continue
        total += 1
        if m.normalize_company(opening["company"]) in applied:
            skipped.add(opening["company"])
            continue
        text, cut = focus(opening["required"], wanted.text if opening["source"] == PUBLIC else None, 700)
        checks = compare(profile, opening, text if opening["source"] == PUBLIC else opening["required"])
        if reason := blocked_by(checks):
            left_out[reason] += 1
            continue
        item = with_text(opening, text, cut, checks, 350)
        boost, why = max((m.history_boost(a, opening, w.score(opening) >= 2.5) for a, w in history), key=lambda x: x[0], default=(0.0, None))
        if why:
            item["similar_to_history"] = why
        ranked[opening["source"]].append((points(profile, opening, checks, relevance) + boost, item))

    result: dict[str, Any] = {"searched_total": total, "left_out": left_out, "already_applied": sorted(skipped), "failed_companies": failed}
    result["more_in_company"] = more = {}  # 회사마다 PER_COMPANY개만 보여주므로 남은 개수를 알려준다
    for name, key in ((PUBLIC, "public"), (PRIVATE, "private")):
        chosen, per_company = [], {}
        for _, item in sorted(ranked[name], key=lambda x: -x[0]):
            per_company[item["company"]] = per_company.get(item["company"], 0) + 1
            if per_company[item["company"]] <= PER_COMPANY and len(chosen) < limit:
                chosen.append(item)
        result[key] = chosen
        more |= {c: per_company[c] - PER_COMPANY for c in dict.fromkeys(i["company"] for i in chosen) if per_company[c] > PER_COMPANY}
        result[f"{key}_total"] = len(ranked[name])
    return result


def of_company(company: str) -> tuple[list[dict], list[str]]:
    """이 회사가 지금 뽑는 공고. '쿠팡', 'coupang', '건강보험공단'처럼 일부만 적어도 찾는다."""
    openings, failed = load()
    key = m.normalize_company(company)
    exact = [o for o in openings if m.normalize_company(o["company"]) == key]
    return exact or [o for o in openings if key in m.normalize_company(o["company"]) or m.normalize_company(o["company"]) in key
                     or (o["source"] == PRIVATE and o["id"].rsplit("-", 1)[0] == key)], failed


def known_company(name: str) -> dict[str, str] | None:
    """지원 기록에 업종과 규모를 채울 때 쓴다. 인터넷에 접속하지 않고 받아 둔 것에서만 찾는다."""
    key = m.normalize_company(name)
    for company, (industry, size) in private_jobs.ABOUT.items():
        if m.normalize_company(company) == key:
            return {"industry": industry, "size": size}
    saved = jobs_api.read_cache("public_jobs.json", date.today().isoformat()) or []
    if any(m.normalize_company(raw.get("instNm") or "") == key for raw in saved):
        return {"industry": "공공", "size": "공기업"}
    return None
