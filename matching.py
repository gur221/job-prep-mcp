"""내 스펙과 공고의 요건을 비교하는 규칙 모음.

파일을 읽거나 쓰지 않고 계산만 한다. 글자로 확인되는 것(학력, 경력, 어학, 자격증, 기술)만 비교하고,
'서비스 운영 경험' 같은 문장은 판단하지 않는다. 그런 요건은 Claude가 공고 원문을 읽고 판단한다.
"""

from __future__ import annotations

import re
from typing import Any

# ---------- 상태 ----------
MET = "충족"
PART = "일부만"
LACK = "부족"
BLANK = "미입력"  # 부족한 게 아니라 아직 알려주지 않은 것
CHECK = "원문 확인"  # 규칙으로는 알 수 없어서 공고를 읽어 봐야 하는 것

# ---------- 스펙 비교표 ----------
DEGREES = ["고졸", "전문학사", "학사", "석사", "박사"]
OPIC = ["NL", "NM", "NH", "IL", "IM1", "IM2", "IM3", "IH", "AL"]
NUMERIC_TESTS = {"TOEIC": (10, 990), "TOEIC Speaking": (0, 200), "HSK": (1, 9)}
TESTS = [*NUMERIC_TESTS, "OPIc", "JLPT"]

# 이 차이 안쪽이면 단기간에 올릴 수 있다고 본다
SHORT_TERM_GAP = {"TOEIC": 150, "TOEIC Speaking": 30, "OPIc": 2, "JLPT": 1, "HSK": 1}
LONG_TERM_CERTS = {"공인회계사", "세무사", "공인노무사", "변리사"}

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
    """요건 하나를 사람이 읽는 문장으로."""
    kind = req["type"]
    if kind == "학력":
        return f"{req['min']} 이상"
    if kind == "경력":
        return f"경력 {req['min']}년 이상" if req.get("min") else "경력"
    if kind == "어학":
        return " 또는 ".join(f"{test} {score} 이상" for test, score in req["any_of"].items())
    return ", ".join(req["names"])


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
        elif req.get("flexible"):
            status, note = CHECK, "학위에 준하는 경험도 인정한다고 적혀 있음"

    elif kind == "경력":
        experiences = profile.get("experiences")
        held = [e["title"] for e in experiences or [] if e["kind"] == "경력"]
        mine = ", ".join(held) or "없음"
        if held:
            status, note = CHECK, "저장된 경력의 기간과 비교해 볼 것"
        elif experiences is None or profile.get("status") in ("재직", "퇴사"):
            status, mine = BLANK, None
        elif req.get("flexible"):
            status, note = CHECK, "신입도 뽑는 공고이거나 여러 조건 중 하나일 수 있음"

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
                elif any(language_rank(t, s) >= language_rank(t, req["lowest"][t]) for t, s in held.items()):
                    status, note = CHECK, "공고에 기준 점수가 여러 개 나옴. 내게 해당하는 기준을 볼 것"
                else:
                    short_term = any(gap <= SHORT_TERM_GAP[t] for t, gap in gaps.items())
            else:
                mine = "해당 시험 성적 없음"
                short_term = True
                note = "성적이 없어서 현재 실력에 따라 준비 기간이 크게 달라질 수 있음"

    elif kind == "자격증":  # 공고에 나온 것 중 하나만 있어도 충족으로 본다
        certs = profile.get("certificates")
        if certs is None:
            status = BLANK
        else:
            held = [c for c in certs if any(covers(c, name) for name in req["names"])]
            mine = ", ".join(held) or "없음"
            status = MET if held else LACK
            short_term = any(name not in LONG_TERM_CERTS for name in req["names"])

    elif kind == "기술":
        skills = profile.get("skills")
        if skills is None:
            status = BLANK
        else:
            mine_all = {normalize(s) for s in skills}
            held = [name for name in req["names"] if normalize(name) in mine_all]
            mine = ", ".join(held) or "없음"
            status = MET if len(held) == len(req["names"]) else PART if held else LACK
            short_term = True

    result = {"type": kind, "need": describe(req), "status": status, "mine": mine}
    if status == LACK:
        result["short_term"] = short_term
    if note:
        result["note"] = note
    return result


def covers(held: str, wanted: str) -> bool:
    """가진 자격증이 공고의 자격증과 같거나 그 위 등급인지. 정보처리기사가 있으면 정보처리산업기사도 충족이다."""
    held, wanted = normalize(held), normalize(wanted)
    stem = re.sub(r"(?<!산업)기사$", "", held)
    return held == wanted or (stem != held and wanted in (f"{stem}산업기사", f"{stem}기능사"))


# ---------- 지원 이력 반영 ----------
PENDING = "지원완료"
REJECTED_AT_DOCUMENT = "서류탈락"
STAGES = [PENDING, "서류합격", "면접진행", "최종합격", REJECTED_AT_DOCUMENT, "면접탈락", "최종탈락"]

# 많이 닮을수록 높은 점수. 업종이나 직무가 겹치지 않으면 비슷한 회사로 보지 않는다.
SIMILARITY = {"업종": 0.35, "직무": 0.35, "규모": 0.15, "지역": 0.15}
WEIGHT_PASSED = 1.5  # 서류를 통과해 본 회사와 비슷함
WEIGHT_PENDING = 1.0  # 결과 대기 중
WEIGHT_WEAK = 0.3  # 서류에서 떨어진 곳과 비슷함


def history_boost(application: dict, opening: dict, same_job: bool) -> tuple[float, str | None]:
    """지원했던 회사 하나와 이 공고가 얼마나 비슷한지 점수와 이유를 돌려준다."""
    same = [label for label, field in (("업종", "industry"), ("규모", "size"), ("지역", "region"))
            if overlaps(application.get(field), opening.get(field))]
    if same_job:
        same.append("직무")
    if "업종" not in same and "직무" not in same:
        return 0.0, None

    name, stage = application["company"], application["stage"]
    score, shared = sum(SIMILARITY[label] for label in same), "·".join(same)
    if stage == PENDING:
        return score * WEIGHT_PENDING, f"결과 대기 중인 {name}: {shared} 같음"
    if stage != REJECTED_AT_DOCUMENT:
        return score * WEIGHT_PASSED, f"서류를 통과했던 {name}: {shared} 같음"
    return score * WEIGHT_WEAK, f"서류에서 떨어진 {name}: {shared} 같음"
