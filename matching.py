"""내 스펙과 회사 요구 스펙을 비교하는 규칙 모음.

파일을 읽거나 쓰지 않고 계산만 한다. 추천 기준을 바꾸고 싶으면 아래 상수부터 보면 된다.
"""

from __future__ import annotations

import re
from typing import Any

# ---------- 추천 그룹 ----------
STRETCH = "조금만 올리면 가능"
FIT = "지금 지원해볼 만함"
SAFE = "하향지원"
FAR = "아직 준비가 더 필요함"
UNKNOWN = "내 정보가 부족해 판단 보류"

MAX_STRETCH_GAPS = 2  # 부족한 필수 요건이 이 개수까지면 "조금만 올리면 가능"
SAFE_PREFERRED_RATIO = 2 / 3  # 우대사항을 이만큼 채우면 "하향지원"

# ---------- 상태 ----------
MET = "충족"
LACK = "부족"
BLANK = "미입력"  # 부족한 게 아니라 아직 알려주지 않은 것

# ---------- 스펙 비교표 ----------
DEGREES = ["고졸", "전문학사", "학사", "석사", "박사"]
OPIC = ["NL", "NM", "NH", "IL", "IM1", "IM2", "IM3", "IH", "AL"]
NUMERIC_TESTS = {"TOEIC": (10, 990), "TOEIC Speaking": (0, 200), "HSK": (1, 9)}
TESTS = [*NUMERIC_TESTS, "OPIc", "JLPT"]

# 이 차이 안쪽이면 단기간에 올릴 수 있다고 본다
SHORT_TERM_GAP = {"TOEIC": 150, "TOEIC Speaking": 30, "OPIc": 2, "JLPT": 1, "HSK": 1}
LONG_TERM_CERTS = {"공인회계사", "세무사", "공인노무사", "변리사"}
SHORT_TERM_EXPERIENCES = {"프로젝트", "대외활동", "봉사"}

ALIASES = {
    "컴활1급": "컴퓨터활용능력1급",
    "컴활2급": "컴퓨터활용능력2급",
    "정처기": "정보처리기사",
    "sql개발자": "sqld",
    "데이터분석준전문가": "adsp",
    "한국사1급": "한국사능력검정시험1급",
    "자바": "java",
    "파이썬": "python",
    "코틀린": "kotlin",
    "스프링": "spring",
    "springboot": "spring",
    "리액트": "react",
    "엑셀": "excel",
    "피그마": "figma",
    "포토샵": "photoshop",
    "일러스트레이터": "illustrator",
}


# 직무 이름 대신 넓은 말로 말했을 때 찾아볼 직무 분야
JOB_GROUP_HINTS = {
    "it": ("개발", "데이터"), "정보통신": ("개발", "데이터"), "전산": ("개발", "데이터"),
    "소프트웨어": ("개발",), "프로그래": ("개발",), "코딩": ("개발",), "인공지능": ("데이터",),
}


def normalize(text: str) -> str:
    """띄어쓰기, 대소문자, 흔한 줄임말 차이를 없앤다."""
    key = re.sub(r"\s+", "", text).lower()
    return ALIASES.get(key, key)


def normalize_company(name: str) -> str:
    return re.sub(r"\(주\)|㈜|주식회사|\s+", "", name).lower()


def overlaps(a: str | None, b: str | None) -> bool:
    """'서울'과 '서울 강남', '백엔드'와 '백엔드 개발'처럼 한쪽이 다른 쪽에 들어 있는지."""
    if not a or not b:
        return False
    a, b = normalize(a), normalize(b)
    return a in b or b in a


def resolve_jobs(wanted: str, positions: list[dict]) -> set[str]:
    """희망 직무에 맞는 직무 이름을 고른다. 이름이 바로 맞는 게 없을 때만 직무 분야로 넓힌다."""
    direct = {p["job"] for p in positions if overlaps(wanted, p["job"])}
    if direct:
        return direct
    groups = {g for word, names in JOB_GROUP_HINTS.items() if word in normalize(wanted) for g in names}
    return {p["job"] for p in positions if p["job_group"] in groups or overlaps(wanted, p["job_group"])}


def language_rank(test: str, value: Any) -> float:
    """어학 성적을 크기 비교가 되는 숫자로 바꾼다. 클수록 높은 성적."""
    text = str(value).strip().upper()
    if test == "OPIc":
        text = "IM1" if text == "IM" else text
        if text not in OPIC:
            raise ValueError(f"OPIc 등급은 {', '.join(OPIC)} 중 하나여야 해요: {value}")
        return OPIC.index(text)
    if test == "JLPT":
        match = re.fullmatch(r"N?([1-5])", text)
        if not match:
            raise ValueError(f"JLPT 등급은 N1~N5 중 하나여야 해요: {value}")
        return 6 - int(match[1])
    if test in NUMERIC_TESTS:
        low, high = NUMERIC_TESTS[test]
        match = re.fullmatch(r"(\d+)\s*(점|급)?", text)
        if not match or not low <= int(match[1]) <= high:
            raise ValueError(f"{test} 성적은 {low}~{high} 사이 숫자여야 해요: {value}")
        return int(match[1])
    raise ValueError(f"지원하지 않는 어학 시험이에요: {test} (가능: {', '.join(TESTS)})")


def describe(req: dict) -> str:
    """요구 조건 하나를 사람이 읽는 문장으로."""
    kind = req["type"]
    if kind == "학력":
        return f"{req['min']} 이상"
    if kind == "학점":
        return f"학점 {req['min']}/4.5 이상"
    if kind == "전공":
        return f"관련 전공 ({', '.join(req['any_of'])})"
    if kind == "어학":
        return " 또는 ".join(f"{test} {score} 이상" for test, score in req["any_of"].items())
    if kind == "자격증":
        return " 또는 ".join(req["any_of"])
    count = req.get("min_count", 1)
    if kind == "경험":
        return f"{'/'.join(req['kinds'])} 경험 {count}개 이상"
    if kind == "기술":
        if len(req["any_of"]) == 1:
            return f"{req['any_of'][0]} 활용"
        return f"{', '.join(req['any_of'])} 중 {count}개 이상"
    raise ValueError(f"companies.json에 모르는 요건 종류가 있어요: {kind}")


def check(profile: dict, req: dict) -> dict:
    """요건 하나를 내 스펙과 비교한다. short_term은 단기간에 채울 수 있는지 여부."""
    kind = req["type"]
    status, mine, short_term, note = LACK, None, False, None

    if kind == "학력":
        mine = profile.get("degree")
        if mine is None:
            status = BLANK
        elif DEGREES.index(mine) >= DEGREES.index(req["min"]):
            status = MET

    elif kind == "전공":
        mine = profile.get("major")
        if mine is None:
            status = BLANK
        elif any(normalize(k) in normalize(mine) for k in req["any_of"]):
            status = MET

    elif kind == "학점":
        if profile.get("gpa") is None:
            status = BLANK
        else:
            converted = round(profile["gpa"] / profile["gpa_scale"] * 4.5, 2)
            mine = f"{converted}/4.5"
            if profile["gpa_scale"] != 4.5:
                mine += f" ({profile['gpa']}/{profile['gpa_scale']}을 비례 환산)"
            if converted >= req["min"]:
                status = MET

    elif kind == "어학":
        scores = profile.get("languages")
        if scores is None:
            status = BLANK
        else:
            held = {t: scores[t] for t in req["any_of"] if t in scores}
            if held:
                mine = ", ".join(f"{t} {s}" for t, s in held.items())
                gaps = {t: language_rank(t, req["any_of"][t]) - language_rank(t, s) for t, s in held.items()}
                if any(gap <= 0 for gap in gaps.values()):
                    status = MET
                else:
                    short_term = any(gap <= SHORT_TERM_GAP[t] for t, gap in gaps.items())
            else:
                mine = "해당 시험 성적 없음"
                short_term = True
                note = "성적이 없어서 현재 실력에 따라 준비 기간이 크게 달라질 수 있음"

    elif kind == "자격증":
        certs = profile.get("certificates")
        if certs is None:
            status = BLANK
        else:
            wanted = {normalize(c) for c in req["any_of"]}
            held = [c for c in certs if normalize(c) in wanted]
            mine = ", ".join(held) or "없음"
            if held:
                status = MET
            else:
                short_term = any(c not in LONG_TERM_CERTS for c in req["any_of"])

    elif kind == "경험":
        experiences = profile.get("experiences")
        if experiences is None:
            status = BLANK
        else:
            held = [e["title"] for e in experiences if e["kind"] in req["kinds"]]
            mine = ", ".join(held) or "없음"
            if len(held) >= req.get("min_count", 1):
                status = MET
            else:
                short_term = bool(SHORT_TERM_EXPERIENCES & set(req["kinds"]))

    elif kind == "기술":
        skills = profile.get("skills")
        if skills is None:
            status = BLANK
        else:
            wanted = {normalize(s) for s in req["any_of"]}
            held = [s for s in skills if normalize(s) in wanted]
            mine = ", ".join(held) or "없음"
            if len(held) >= req.get("min_count", 1):
                status = MET
            else:
                short_term = True

    result = {"type": kind, "need": describe(req), "status": status, "mine": mine}
    if status == LACK:
        result["short_term"] = short_term
        if note:
            result["note"] = note
    return result


def evaluate(profile: dict, position: dict) -> dict:
    """직무 하나의 필수·우대 요건을 모두 비교하고 추천 그룹을 정한다."""
    required = [check(profile, r) for r in position["required"]]
    preferred = [check(profile, r) for r in position["preferred"]]

    lacking = [c for c in required if c["status"] == LACK]
    preferred_met = sum(c["status"] == MET for c in preferred)
    ratio = preferred_met / len(preferred) if preferred else 0.0

    if len(lacking) > MAX_STRETCH_GAPS or any(not c["short_term"] for c in lacking):
        category = FAR
    elif any(c["status"] == BLANK for c in required):
        category = UNKNOWN
    elif lacking:
        category = STRETCH
    elif preferred and ratio >= SAFE_PREFERRED_RATIO:
        category = SAFE
    else:
        category = FIT

    return {
        "category": category,
        "required": required,
        "preferred": preferred,
        "preferred_met": f"{preferred_met}/{len(preferred)}",
        "preferred_ratio": ratio,
    }


# ---------- 지원 이력 반영 ----------
PENDING = "지원완료"
REJECTED_AT_DOCUMENT = "서류탈락"
STAGES = [PENDING, "서류합격", "면접진행", "최종합격", REJECTED_AT_DOCUMENT, "면접탈락", "최종탈락"]

# 많이 닮을수록 높은 점수. 업종이나 직무가 겹치지 않으면 비슷한 회사로 보지 않는다.
SIMILARITY = {"업종": 0.35, "직무": 0.35, "규모": 0.15, "지역": 0.15}
SAME_JOB_GROUP = 0.2
WEIGHT_PASSED = 1.5  # 서류를 통과해 본 회사와 비슷함
WEIGHT_PENDING = 1.0  # 결과 대기 중이거나, 서류 탈락한 곳보다 요구 수준이 조금 낮음
WEIGHT_WEAK = 0.5  # 서류 탈락한 곳과 비슷하지만 요구 수준을 비교할 수 없거나 많이 낮음


def history_boost(application: dict, company: dict, position: dict) -> tuple[float, str | None]:
    """지원했던 회사 하나와 추천 후보가 얼마나 비슷한지 점수와 이유를 돌려준다."""
    same, score = [], 0.0
    if overlaps(application.get("industry"), company["industry"]):
        same.append("업종")
        score += SIMILARITY["업종"]
    if overlaps(application.get("job"), position["job"]):
        same.append("직무")
        score += SIMILARITY["직무"]
    elif application.get("job_group") == position["job_group"]:
        same.append("직무 분야")
        score += SAME_JOB_GROUP
    if not same:
        return 0.0, None
    if application.get("size") == company["size"]:
        same.append("규모")
        score += SIMILARITY["규모"]
    if overlaps(application.get("region"), company["region"]):
        same.append("지역")
        score += SIMILARITY["지역"]

    name, stage, shared = application["company"], application["stage"], "·".join(same)
    if stage == PENDING:
        return score * WEIGHT_PENDING, f"결과 대기 중인 {name}: {shared} 같음"
    if stage != REJECTED_AT_DOCUMENT:
        return score * WEIGHT_PASSED, f"서류를 통과했던 {name}: {shared} 같음"

    level = application.get("level")
    if level is None:
        return score * WEIGHT_WEAK, f"서류에서 떨어진 {name}: {shared} 같음 (요구 수준은 비교 불가)"
    drop = level - position["level"]
    if drop <= 0:
        return 0.0, None
    weight = WEIGHT_PENDING if drop <= 2 else WEIGHT_WEAK
    return score * weight, f"서류에서 떨어진 {name}: {shared} 같고 요구 수준은 더 낮음"
