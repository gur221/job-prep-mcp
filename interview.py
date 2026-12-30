"""스펙을 채우려고 사용자에게 물어볼 질문 모음.

질문은 QUESTIONS에 적힌 순서대로 나간다. 묻는 말이나 순서를 바꾸고 싶으면 이 목록만 고치면 된다.
병역, 근무 가능 시기, 지역인재, 나이, 가점 대상은 실제 공공기관 공고 130여 건(2026-12-30)에서 자주 나온 조건이라 넣었다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jobs_api


@dataclass(frozen=True)
class Question:
    field: str  # profile.json에 저장되는 이름
    label: str
    ask: str
    why: str
    choices: tuple[str, ...] = ()
    multiple: bool = False  # 여러 개를 고를 수 있는지
    tip: str | None = None  # 물어볼 때 Claude가 지킬 것


QUESTIONS = [
    Question("desired_jobs", "희망 직무", "어떤 일을 하고 싶으세요?", "직무에 따라 필요한 스펙이 달라져요.",
             ("백엔드 개발", "프론트엔드 개발", "데이터 분석", "정보보안", "전산·시스템 운영", "아직 못 정했어요"), True,
             tip="'IT'처럼 넓게 말하면 그대로 저장하지 말고 구체적인 직무를 한 번 더 물어보기. 못 정했다고 하면 관심사를 한 번 물어 후보를 제안하기"),
    Question("degree", "학력", "최종 학력이 어떻게 되세요? 재학 중이면 졸업할 때 받을 학위로 알려주세요.", "학력 조건으로 지원할 수 있는 공고를 걸러요.",
             ("고졸", "전문학사", "학사", "석사", "박사")),
    Question("status", "현재 상태", "지금은 어떤 상태인가요?", "졸업 여부와 경력에 따라 지원할 수 있는 전형이 달라져요.",
             ("재학", "휴학", "졸업예정", "졸업", "재직", "퇴사")),
    Question("available_from", "근무 가능 시기", "언제부터 일할 수 있으세요?", "임용일부터 바로 근무할 수 있어야 하는 공고가 많아요.",
             ("바로 가능",), tip="재학, 휴학, 졸업예정이면 졸업 예정 연월도 함께 묻고 같이 저장하기"),
    Question("major", "전공", "전공이 무엇인가요? 복수전공이나 부전공도 알려주세요.", "관련 전공을 요구하는 직무가 있어요."),
    Question("gpa", "학점", "학점은 몇 점인가요? 3.8/4.5처럼 만점 기준도 같이 알려주세요.", "일부 회사는 학점 기준이 있어요."),
    Question("certificates", "자격증", "최종 취득한 자격증이 있으세요?", "필수 조건이거나 가산점을 주는 곳이 많아요.",
             ("없음",), True, tip="희망 직무에서 자주 요구하는 자격증을 선택지로 몇 개 보여주기. 필기만 합격한 것은 situation에 저장하기"),
    Question("languages", "어학", "어학 성적이 있으세요? 시험 이름과 점수, 취득한 때를 알려주세요.", "기준 점수가 있는 공고가 있고, 유효기간이 지난 성적은 못 쓰는 곳이 많아요.",
             ("없음",), tip="취득한 때를 들으면 situation에 저장하기"),
    Question("skills", "기술", "다룰 줄 아는 언어나 도구가 있으세요?", "실무에서 바로 쓸 수 있는지를 봐요.",
             ("없음",), True, tip="희망 직무에서 자주 쓰는 기술을 선택지로 6개쯤 보여주기"),
    Question("experiences", "경험", "인턴, 팀 프로젝트, 대외활동, 수상 같은 경험이 있으세요? 가장 자신 있는 것부터 하나 알려주세요.",
             "자기소개서와 면접에서 가장 많이 쓰는 재료예요.", ("없음",),
             tip="기간, 맡은 역할, 결과 중 빠진 것만 한 번 더 묻고 detail에 저장하기. 저장한 뒤에는 '더 있어요 | 이게 다예요'로 확인하고 나서 다음 질문으로 넘어가기"),
    Question("desired_regions", "희망 지역", "어느 지역에서 일하고 싶으세요?", "근무 지역에 맞는 공고부터 보여드려요.",
             ("어디든 좋아요", *jobs_api.REGIONS), True, tip="어디든 좋다고 하면 빈 목록으로 저장하기"),
    Question("school_region", "최종학교 지역", "최종학교는 어느 지역에 있나요?", "공공기관의 지역인재 전형은 최종학교가 있는 지역을 봐요.",
             tuple(jobs_api.REGIONS)),
    Question("birth_year", "출생연도", "몇 년생이세요?", "청년 전형처럼 만 34세 이하만 지원할 수 있는 공고가 있어요."),
    Question("military", "병역", "병역은 어떻게 되세요?", "병역을 마쳤거나 면제여야 하는 공고가 많아요.",
             ("군필", "면제", "복무 중", "미필", "해당 없음")),
    Question("extra_points", "가점 대상", "가점을 받을 수 있는 대상에 해당하는 게 있으세요?", "공공기관 공고 대부분이 해당자에게 가점을 줘요.",
             ("없음", "취업지원대상자(보훈)", "장애인", "저소득층", "자립준비청년", "다문화가족", "북한이탈주민"), True,
             tip="민감한 내용이니 말하고 싶지 않으면 건너뛰어도 된다고 먼저 알려주기"),
]
FIELDS = [q.field for q in QUESTIONS]


def questions_for(profile: dict) -> list[Question]:
    """이 사용자에게 해당하는 질문만 남긴다."""
    if profile.get("degree") == "고졸":
        return [q for q in QUESTIONS if q.field not in ("major", "gpa")]
    return QUESTIONS


def without_detail(profile: dict) -> list[str]:
    """이름만 있고 기간, 역할, 결과가 없는 경험."""
    return [e["title"] for e in profile.get("experiences") or [] if not e.get("detail")]


def is_open(profile: dict, field: str) -> bool:
    """아직 더 물어볼 것이 남은 항목인지."""
    return profile.get(field) is None or (field == "experiences" and bool(without_detail(profile)))


def remaining(profile: dict) -> list[Question]:
    skipped = profile.get("skipped") or []
    return [q for q in questions_for(profile) if is_open(profile, q.field) and q.field not in skipped]


def progress(profile: dict) -> dict[str, int]:
    """건너뛴 항목도 답한 것으로 센다."""
    total = len(questions_for(profile))
    return {"answered": total - len(remaining(profile)), "total": total}


def next_question(profile: dict) -> dict[str, Any] | None:
    """다음에 물어볼 것. 다 물어봤으면 None."""
    left = remaining(profile)
    if not left:
        return None
    q = left[0]
    ask, choices = q.ask, list(q.choices)
    if q.field == "experiences" and (titles := without_detail(profile)):
        ask, choices = f"'{titles[0]}'은 언제 했고, 어떤 역할을 맡아 어떤 결과를 냈나요?", []
    question = {"field": q.field, "item": q.label, "question": ask, "why": q.why, "choices": choices, "multiple": q.multiple}
    return {**question, "tip": q.tip} if q.tip else question
