"""웹 채팅 화면에 회사 카드를 그리는 도구.

마감일, 지역, 링크처럼 틀리면 안 되는 것은 받아 둔 공고에서 그대로 채우고,
Claude는 공고 id와 함께 요건을 충족하는지, 왜 추천하는지처럼 읽고 판단할 것만 적는다.
화면이 있는 web.py에서만 쓰므로 MCP 서버(server.py)에는 넣지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal

import anyio
from claude_agent_sdk import ToolAnnotations, create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig
from pydantic import BaseModel, Field

import openings

SERVER = "screen"
TOOL = f"mcp__{SERVER}__show_card"


class Requirement(BaseModel):
    need: str = Field(description="공고에 적힌 요건 하나를 짧게. 예: 프로그래밍 언어 하나 이상 능숙")
    status: Literal["충족", "일부", "부족", "모름"] = Field(description=(
        "일부: 요건이 여러 가지인데 그중 몇 가지만 갖춤. 모름: 저장된 스펙이나 공고만으로는 알 수 없음. "
        "'업무를 수행할 수 있다고 인정되는 자'처럼 기준이 적혀 있지 않은 요건도 모름"))
    mine: str | None = Field(default=None, description="내 상태를 짧게. 예: Python 보유, 토익 780점, 프로젝트 없음")


class Bonus(BaseModel):
    name: str = Field(description="가점 대상과 점수. 예: 비수도권 지역인재 2%, 취업지원대상자 5~10%")
    applies: bool = Field(description="저장된 스펙으로 볼 때 사용자가 대상인 것이 분명하면 true")


class Card(BaseModel):
    job_id: str = Field(description="공고 id. 예: daangn-7562298003, 308291")
    group: Literal["지금 지원해볼 만함", "조금만 올리면 가능", "하향지원", "확인이 더 필요함", "아직 준비가 더 필요함"]
    verdict: str = Field(description="결론 한두 문장. 왜 이 그룹인지와 가장 중요한 것 하나")
    about: str = Field(description="어떤 회사이고 어떤 팀인지 한두 문장. 공고에 있거나 널리 알려진 사실만 적고 숫자는 지어내지 않기")
    work: list[str] = Field(default=[], max_length=5, description="맡을 일. 공고에 있는 것만 짧게")
    required: list[Requirement] = Field(description="필수 요건 전부. 병역이나 근무 조건처럼 걸릴 수 있는 것도 넣기. 결격사유, 국적, 정년처럼 거의 누구나 충족하는 형식 조건은 빼기. "
                                        "여러 직무를 뽑으면 사용자에게 맞는 직무의 요건만. 공고에서 확인할 수 없으면 빈 목록")
    preferred: list[Requirement] = Field(default=[], description="갖추면 유리한 스펙과 경험 전부. 대상이 정해진 가점은 여기 말고 bonuses에")
    bonuses: list[Bonus] = Field(default=[], max_length=10, description="보훈, 장애인, 지역인재, 저소득층, 기관 인턴 수료자처럼 대상이 정해진 가점")
    process: list[str] = Field(default=[], max_length=8, description="전형 단계 이름을 차례로. 예: 서류, 직무 인터뷰(라이브 코딩), 최종 합격. 공고에 없으면 빈 목록")
    todo: list[str] = Field(default=[], max_length=4, description="지원 전에 채우거나 확인할 것. 중요한 순서로 짧게")
    deadline_note: str | None = Field(default=None, description="마감 시각이나 조기 마감처럼 날짜 말고 알아야 할 것. 예: 23:59까지, 조기 마감 가능")


def build(args: dict[str, Any]) -> dict[str, Any]:
    """Claude가 적은 판단에 공고의 사실을 붙인다."""
    card = Card.model_validate(args)
    opening = openings.find(card.job_id)
    if not opening:
        raise ValueError(f"'{card.job_id}' 공고를 찾지 못했어요. 도구 결과에 나온 id를 그대로 넣어 주세요.")
    return {**card.model_dump(exclude={"job_id"}, exclude_none=True), "job": openings.brief(opening)}


def screen(shown: dict[str, dict]) -> McpSdkServerConfig:
    """카드 도구가 든 MCP 서버. 그릴 카드는 shown에 공고 id로 담아 둔다."""

    @tool(
        "show_card",
        "공고 하나를 회사 카드로 화면에 그린다. 마감일, 지역, 고용 형태, 링크는 자동으로 들어가니 적지 않는다. "
        "공고 원문을 읽고 나서 부르고, 요건은 원문을 한 줄씩 나눠 빠짐없이 적는다. 원문에 없는 것은 적지 않는다. "
        "여러 공고를 보여줄 때는 한 번에 이어서 부른다. 두 장부터는 비교 그래프가 저절로 붙는다.",
        Card.model_json_schema(),
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    async def show_card(args: dict[str, Any]) -> dict[str, Any]:
        card = await anyio.to_thread.run_sync(build, args)
        shown[args["job_id"]] = card
        return {"content": [{"type": "text", "text": "화면에 그렸어요."}]}

    return create_sdk_mcp_server(SERVER, tools=[show_card])
