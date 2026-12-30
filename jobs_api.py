"""공공데이터포털 '공공기관 채용정보 조회서비스'에서 실제 채용공고를 가져온다.

API 설명: https://www.data.go.kr/data/15125273/openapi.do
코드 값은 같은 페이지의 '코드 정의서 v1.2'에서 옮겨 적었다.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx2

from matching import DEGREES, normalize, overlaps

BASE_URL = "https://apis.data.go.kr/1051000/recruitment"
PAGE_URL = "https://job.alio.go.kr/recruitview.do?idx={}"
# API가 주는 첨부파일 주소는 메인 화면으로 넘어가서, 같은 파일 번호로 잡알리오 주소를 만든다
FILE_URL = "https://www.alio.go.kr/download/download.json?fileNo={}"
ENV_FILE = Path(__file__).parent / ".env"
CACHE_DIR = Path(__file__).parent / "data" / "cache"
CACHE_SECONDS = 3600  # 물어볼 때마다 전부 다시 받지 않게 한 시간 동안은 받아 둔 것을 쓴다
KEY_NAME = "DATA_GO_KR_KEY"
TIMEOUT = 15
ROWS = 1000  # 전체 공고를 받을 때 한 번에 가져올 개수
PREVIEW = 700  # 목록에서 지원자격 같은 긴 글을 이 길이까지만 보여준다
CUT_MARK = " …(뒤에 더 있음)"

# 이 라이브러리들은 요청 주소를 로그에 남기는데, 주소에 인증키가 들어 있어서 끈다
for name in ("httpx2", "httpcore2"):
    logging.getLogger(name).setLevel(logging.WARNING)

# ---------- 코드표 ----------
# 전남광주(R3027)는 코드 정의서에 없지만 실제 공고에 쓰인다. 광주와 전남 공고가 대부분 이 코드로 올라온다
REGIONS = {
    "서울": "R3010", "인천": "R3011", "대전": "R3012", "대구": "R3013", "부산": "R3014", "광주": "R3015,R3027",
    "울산": "R3016", "경기": "R3017", "강원": "R3018", "충남": "R3019", "충북": "R3020", "경북": "R3021",
    "경남": "R3022", "전남": "R3023,R3027", "전북": "R3024", "제주": "R3025", "세종": "R3026", "해외": "R3030",
}
FIELDS = {name: f"R6000{i:02d}" for i, name in enumerate([
    "사업관리", "경영.회계.사무", "금융.보험", "교육.자연.사회과학", "법률.경찰.소방.교도.국방", "보건.의료",
    "사회복지.종교", "문화.예술.디자인.방송", "운전.운송", "영업판매", "경비.청소", "이용.숙박.여행.오락.스포츠",
    "음식서비스", "건설", "기계", "재료", "화학", "섬유.의복", "전기.전자", "정보통신", "식품가공",
    "인쇄.목재.가구.공예", "환경.에너지.안전", "농림어업", "연구",
], start=1)}
CAREERS = {"신입": ("R2010", "R2030"), "경력": ("R2020", "R2030")}  # R2030은 신입+경력
# 내 학력으로 지원할 수 있는 조건: 학력무관(R7010), 중졸이하(R7020)와 내 학력 이하 전부
DEGREE_CODES = {d: ["R7010", "R7020", *(f"R70{n}0" for n in range(3, 4 + i))] for i, d in enumerate(DEGREES)}

# 희망 직무에 이 말이 들어 있으면 해당 분야로 본다
FIELD_HINTS = {
    "정보통신": ["it", "정보통신", "백엔드", "프론트엔드", "웹개발", "앱개발", "개발자", "소프트웨어", "데이터", "전산", "보안", "네트워크", "인공지능"],
    "경영.회계.사무": ["인사", "회계", "마케팅", "기획", "총무", "사무"],
    "금융.보험": ["금융", "보험"],
    "문화.예술.디자인.방송": ["디자인", "콘텐츠", "방송"],
    "영업판매": ["영업", "판매"],
}


class JobsApiError(Exception):
    """사용자에게 그대로 보여줘도 되는 오류. 인증키는 절대 담지 않는다."""


def read_env(name: str) -> str:
    """환경 변수에서, 없으면 .env 파일에서 값을 읽는다."""
    value = os.environ.get(name, "")
    if not value and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            key, _, text = line.partition("=")
            if key.strip() == name:
                value = text
    return value.strip().strip("'\"")


def load_key() -> str:
    key = read_env(KEY_NAME)
    if not key:
        raise JobsApiError(f".env 파일의 {KEY_NAME}= 뒤에 공공데이터포털 인증키를 넣어 주세요. 키를 채팅에 붙여 넣지는 마세요.")
    return unquote(key)  # 'Encoding' 키를 넣어도 두 번 인코딩되지 않게 원래 모양으로 되돌린다


def call(path: str, params: dict) -> dict:
    params = {"serviceKey": load_key(), "resultType": "json", **{k: v for k, v in params.items() if v}}
    try:
        response = httpx2.get(f"{BASE_URL}/{path}", params=params, timeout=TIMEOUT)
    except httpx2.TimeoutException:
        raise JobsApiError("채용정보 서버가 제때 응답하지 않았어요. 잠시 뒤에 다시 시도해 주세요.") from None
    except httpx2.HTTPError as e:  # 오류 글에 인증키가 든 주소가 섞일 수 있어 종류만 알린다
        raise JobsApiError(f"채용정보 서버에 연결하지 못했어요 ({type(e).__name__}).") from None
    try:
        body = response.json()
    except ValueError:
        raise JobsApiError(f"채용정보 서버가 알 수 없는 응답을 보냈어요 (HTTP {response.status_code}).") from None

    header = body.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader")
    if header:
        message = header.get("returnAuthMsg") or header.get("errMsg")
        hint = " 키를 방금 받았다면 등록될 때까지 기다렸다가 다시 시도해 주세요." if header.get("returnReasonCode") == "30" else ""
        raise JobsApiError(f"인증키 오류: {message}.{hint}")
    if str(body.get("resultCode")) not in ("200", "0", "00"):
        raise JobsApiError(f"채용정보 조회 실패: {body.get('resultMsg')} (코드 {body.get('resultCode')}, HTTP {response.status_code})")
    return body


# ---------- 받아 둔 공고 ----------
def read_cache(name: str, key: Any) -> list[dict] | None:
    """한 시간 안에 받아 둔 공고. key가 그때와 다르면(예: 회사 목록을 고쳤으면) 쓰지 않는다."""
    try:
        saved = json.loads((CACHE_DIR / name).read_text(encoding="utf-8"))
        return saved["jobs"] if saved["key"] == key and time.time() - saved["saved_at"] < CACHE_SECONDS else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_cache(name: str, key: Any, jobs: list[dict]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temp = CACHE_DIR / f"{name}.{os.getpid()}.tmp"
    temp.write_text(json.dumps({"saved_at": time.time(), "key": key, "jobs": jobs}, ensure_ascii=False), encoding="utf-8")
    temp.replace(CACHE_DIR / name)


# ---------- 검색 조건 ----------
def find_codes(table: dict[str, str], text: str) -> dict[str, str]:
    return {name: code for name, code in table.items() if overlaps(text, name)}


def fields_for_jobs(jobs: list[str]) -> list[str]:
    """희망 직무('IT', '백엔드 개발')를 공고의 직무 분야('정보통신')로 바꾼다. '기계 설계'처럼 분야 이름이 들어 있으면 그 분야도 고른다."""
    return [field for field in FIELDS
            if any(hint in normalize(job) for job in jobs for hint in [*FIELD_HINTS.get(field, []), *field.split(".")])]


# ---------- 응답 정리 ----------
def to_date(text: str | None) -> str | None:
    try:
        return datetime.strptime(text or "", "%Y%m%d").date().isoformat()
    except ValueError:
        return text or None


def days_left(deadline: str | None) -> int | None:
    try:
        return (date.fromisoformat(deadline or "") - date.today()).days
    except ValueError:
        return None


def shorten(text: str | None, length: int | None) -> str | None:
    text = (text or "").replace("\r\n", "\n").strip()
    if text in (".", "-"):  # 내용이 없을 때 점만 찍어 둔 공고가 있다
        return None
    if length and len(text) > length:
        return text[:length] + CUT_MARK
    return text or None


def join_preferred(raw: dict) -> str:
    """우대사항은 두 항목으로 나뉘어 오는데, 한쪽이 다른 쪽을 그대로 담고 있으면 긴 쪽만 쓴다."""
    a, b = raw.get("prefCondCn") or "", raw.get("prefCn") or ""
    if normalize(b) in normalize(a):
        return a
    return b if normalize(a) in normalize(b) else f"{a}\n{b}"


def summarize(raw: dict, length: int | None = PREVIEW) -> dict:
    url = (raw.get("srcUrl") or "").strip()
    deadline = to_date(raw.get("pbancEndYmd"))
    item = {
        "id": raw.get("recrutPblntSn"), "company": raw.get("instNm"), "title": raw.get("recrutPbancTtl"),
        "career": raw.get("recrutSeNm"), "hire_type": raw.get("hireTypeNmLst"), "degree": raw.get("acbgCondNmLst"),
        "field": raw.get("ncsCdNmLst"), "region": raw.get("workRgnNmLst"), "headcount": raw.get("recrutNope"),
        "opens": to_date(raw.get("pbancBgngYmd")), "deadline": deadline, "days_left": days_left(deadline),
        "qualification": shorten(raw.get("aplyQlfcCn"), length),
        "preferred": shorten(join_preferred(raw), length),
        "url": url if url.startswith("http") else PAGE_URL.format(raw.get("recrutPblntSn")),
    }
    if any((item[k] or "").endswith(CUT_MARK) for k in ("qualification", "preferred")):
        item["truncated"] = True
    return {k: v for k, v in item.items() if v is not None}


def search(fields: list[str], regions: list[str], degree: str | None, career: str | None,
           keyword: str | None, page: int, limit: int) -> dict[str, Any]:
    params = {
        "ongoingYn": "Y", "recrutPbancTtl": keyword,
        "ncsCdLst": ",".join(FIELDS[f] for f in fields),
        "workRgnLst": ",".join(REGIONS[r] for r in regions),
        "acbgCondLst": ",".join(DEGREE_CODES[degree]) if degree else None,
    }
    if not career:
        body = call("list", {**params, "pageNo": page, "numOfRows": limit})
        return {"total": body.get("totalCount", 0), "jobs": [summarize(x) for x in body.get("result") or []]}

    # 채용구분은 한 번에 하나만 검색되므로 따로 불러 최신순으로 합친 뒤 필요한 페이지만 잘라낸다
    bodies = [call("list", {**params, "recrutSe": code, "pageNo": 1, "numOfRows": page * limit}) for code in CAREERS[career]]
    rows = sorted((x for b in bodies for x in b.get("result") or []), key=lambda x: x["recrutPblntSn"], reverse=True)
    return {
        "total": sum(b.get("totalCount", 0) for b in bodies),
        "jobs": [summarize(x) for x in rows[(page - 1) * limit:page * limit]],
    }


def load_all() -> list[dict]:
    """지금 접수 중인 공고 전부를 API가 준 모양 그대로."""
    today = date.today().isoformat()  # 날짜가 바뀌면 마감된 공고가 섞이므로 새로 받는다
    if (saved := read_cache("public_jobs.json", today)) is not None:
        return saved
    rows: list[dict] = []
    while True:
        body = call("list", {"ongoingYn": "Y", "pageNo": len(rows) // ROWS + 1, "numOfRows": ROWS})
        rows += (found := body.get("result") or [])
        if len(found) < ROWS or len(rows) >= body.get("totalCount", 0):
            break
    write_cache("public_jobs.json", today, rows)
    return rows


def detail(job_id: int) -> dict[str, Any]:
    raw = call("detail", {"sn": job_id}).get("result")
    if not raw:
        raise JobsApiError(f"{job_id}번 공고를 찾지 못했어요. search_real_jobs 결과의 id를 넣어 주세요.")
    extra = {
        "disqualification": shorten(raw.get("disqlfcRsn"), None),
        "process": shorten(raw.get("scrnprcdrMthdExpln"), None),
        "files": [{"name": f.get("atchFileNm"), "url": FILE_URL.format(f.get("recrutAtchFileNo"))} for f in raw.get("files") or []],
    }
    return {**summarize(raw, None), **{k: v for k, v in extra.items() if v}}
