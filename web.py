"""취업준비 도우미 웹 채팅. 내 컴퓨터에서 나 혼자 쓴다.

실행: .venv/bin/python web.py  ->  http://127.0.0.1:8000

대화는 data/chat.json에 남아서 껐다 켜도 이어진다. '새 대화'를 누르면 지운다.

브라우저가 이 서버에 말을 보내면 Claude Agent SDK가 Claude에게 전달하고, Claude가 도구를 쓰겠다고 하면
server.py(MCP 서버)를 불러 결과를 돌려준다. 도구를 server.py에 추가하면 여기서도 바로 쓸 수 있다.

API 키 대신 이 컴퓨터의 Claude Code 로그인을 쓰고, 사용량도 그 계정 한도에서 빠진다.
그래서 혼자 쓰는 용도로만 써야 한다. 다른 사람에게 열어 주려면 API 키로 바꿔야 한다.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

import anyio
import uvicorn
from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, RateLimitEvent, RateLimitInfo, ResultError,
    ResultMessage, SystemMessage, ToolResultBlock, ToolUseBlock, UserMessage,
)
from claude_agent_sdk.types import StreamEvent
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import cards
import collect
import interview
import server
from jobs_api import JobsApiError

HERE = Path(__file__).parent
PORT = int(os.environ.get("PORT", 8000))
MODEL = "claude-opus-5-6"  # 한도를 아끼려면 "claude-sonnet-5-6"으로 바꾼다
MAX_STEPS = 15  # 질문 하나에 Claude를 부르는 최대 횟수. 한도를 한꺼번에 다 쓰지 않게 막는다
SERVER = "job-prep"
CHAT_FILE = server.DATA_DIR / "chat.json"
SYSTEM = """사용자 한 명의 취업 준비를 돕는 도우미입니다. 사용자는 자기 컴퓨터의 채팅 화면에서 혼자 씁니다. 오늘은 {today}입니다.

한국어로 답하세요. 결론을 먼저 말하고, 필요한 만큼만 씁니다. 화면은 제목, 목록, 표, 굵은 글씨, 링크를 보여줄 수 있습니다.
표 칸은 한 가지만 짧게 쓰고, HTML 태그는 쓰지 마세요.

회사나 공고를 추천, 비교, 소개할 때는 표나 긴 목록 대신 show_card로 회사 카드를 그리세요.
- 먼저 공고 원문을 읽으세요. 잘린 글이면 전체를 본 다음에 그립니다. 카드는 중요한 순서로 많아야 다섯 장입니다.
- 공고를 언제 모았는지는 화면 위에 나오니 적지 마세요. days_old나 not_updated가 있을 때만 어디 자료가 언제 것인지 알려 주세요. days_old가 있으면 화면 위 '새로 모으기'를 누르면 새로 모을 수 있다고 덧붙이세요.
- 카드에 나온 마감일, 링크, 요건, 추천하는 까닭을 글이나 표로 되풀이하지 마세요. 그룹 이름도 카드에 나오니 그룹마다 제목을 달지 않습니다.
- 글은 카드 앞에 결론 한 문장, 뒤에 맞는 공고가 없는 그룹과 다음에 할 일 두세 문장이면 충분합니다.
- id가 없어서 카드로 그릴 수 없는 공고를 글로 소개할 때는 마감일과 원문 링크를 함께 적으세요.

사용자에게 물어볼 때 고를 만한 답이 있으면 답의 맨 마지막 줄에 아래처럼 적으세요. 화면에서 버튼으로 바뀝니다.
선택지: 재학 | 졸업예정 | 졸업
여러 개 고를 수 있으면 이렇게 적습니다.
선택지(여러 개): Java | Python | 없음
선택지는 사용자가 누르면 그대로 답이 되는 짧은 말로 적고, 본문에 같은 목록을 되풀이하지 마세요.

스펙을 채우는 질문은 이렇게 합니다.
- 방금 답을 어떻게 저장했는지 한 문장으로 알려 준 다음, 질문 하나만 굵은 글씨로 묻고 왜 묻는지 짧게 덧붙입니다.
- 고를 답이 없는 질문에도 선택지에 '건너뛰기'를 넣습니다.
- 한꺼번에 여러 가지를 말하면 모두 저장하고 남은 것만 묻습니다.
- 다 물어보면 저장된 스펙을 표로 보여 주고 틀린 곳이 있는지 확인합니다."""

log = logging.getLogger("web")
logging.getLogger("claude_agent_sdk").setLevel(logging.WARNING)


class Chat:
    """대화 하나. Claude가 기억하는 내용은 session_id로 이어 가고, turns는 화면에 다시 그릴 기록이다."""

    def __init__(self, session_id: str | None = None, turns: list[dict] | None = None) -> None:
        self.session_id = session_id
        self.turns = turns or []

    @classmethod
    def load(cls) -> Chat:
        """지난번에 하던 대화. 파일이 없거나 깨졌으면 새 대화로 시작한다."""
        try:
            saved = server.load(CHAT_FILE, {})
            return cls(saved.get("session_id"), saved.get("turns"))
        except server.ToolError as e:
            log.warning("지난 대화를 불러오지 못했어요: %s", e)
            return cls()

    def save(self) -> None:
        server.save(CHAT_FILE, {"session_id": self.session_id, "turns": self.turns})


@contextlib.asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    tools = await server.mcp.list_tools()
    app.state.titles = {f"mcp__{SERVER}__{t.name}": t.title or t.name for t in tools}
    app.state.chat = Chat.load()
    app.state.busy = anyio.Lock()
    print(f"\n  취업준비 도우미가 켜졌어요 (도구 {len(tools)}개): http://127.0.0.1:{PORT}\n  끄려면 Ctrl+C를 누르세요.\n", flush=True)
    yield


# ---------- Claude와 대화 ----------
def options_for(chat: Chat, shown: dict[str, dict]) -> ClaudeAgentOptions:
    data_dir = os.environ.get("JOB_PREP_DATA_DIR")
    return ClaudeAgentOptions(
        model=MODEL, effort="medium", system_prompt=SYSTEM.format(today=date.today().isoformat()), max_turns=MAX_STEPS,
        include_partial_messages=True,  # 답을 다 쓸 때까지 기다리지 않고 글자가 나오는 대로 받는다
        verbatim_prompts=True,  # "/"나 "@"로 시작하는 말도 명령이 아니라 그냥 글로 전달한다
        # Claude가 쓸 수 있는 것은 우리 MCP 서버와 카드 그리기뿐이다. 파일 읽기, 명령 실행, 다른 연결 앱은 모두 뺀다
        tools=[], allowed_tools=[f"mcp__{SERVER}", cards.TOOL], permission_mode="dontAsk", setting_sources=[], strict_mcp_config=True,
        mcp_servers={SERVER: {
            "command": sys.executable, "args": [str(HERE / "server.py")],
            "env": {"JOB_PREP_DATA_DIR": data_dir} if data_dir else {},
        }, cards.SERVER: cards.screen(shown)},
        # 지난 대화를 복사해서 이어 간다. 답이 도중에 끊겨도 원래 대화는 그대로 남는다
        resume=chat.session_id, fork_session=chat.session_id is not None,
        cwd=HERE / "web",  # 대화 기록이 이 프로젝트의 Claude Code 대화 목록에 섞이지 않게 한다
        env={"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_MAX_RETRIES": "3"},
    )


def profile_progress() -> dict[str, int] | None:
    """스펙을 얼마나 채웠는지. 파일이 깨져서 읽을 수 없으면 화면에 표시하지 않는다."""
    try:
        return interview.progress(server.load(server.PROFILE_FILE, {}))
    except server.ToolError:
        return None


def status() -> dict[str, Any]:
    """화면 위쪽에 보여줄 것: 스펙을 얼마나 채웠는지와 공고를 언제 모았는지."""
    try:
        collected = collect.last_collected()
    except JobsApiError as e:
        log.warning("%s", e)
        collected = None
    return {"progress": profile_progress(), "collected_at": collected}


def explain(kind: str | None, detail: str | None, limit: RateLimitInfo | None) -> str:
    """Claude가 답하지 못한 까닭을 사용자가 무엇을 하면 되는지 알 수 있는 말로 바꾼다."""
    if limit and limit.status == "rejected":
        when = f"{datetime.fromtimestamp(limit.resets_at):%m월 %d일 %H:%M}에 다시 쓸 수 있어요." if limit.resets_at else "나중에 다시 보내 주세요."
        return f"Claude 계정의 사용 한도를 다 썼어요. {when}"
    match kind:
        case "authentication_failed":
            return "Claude 로그인이 필요해요. 터미널에서 claude auth login을 실행해 로그인한 다음 다시 보내 주세요."
        case "oauth_org_not_allowed":
            return "이 계정으로는 웹 채팅을 쓸 수 없게 설정돼 있어요. 계정을 준 곳에 문의해 주세요."
        case "rate_limit" | "overloaded" | "server_error":
            return "Claude가 지금 바빠요. 조금 뒤에 다시 보내 주세요."
    return f"Claude가 답하지 못했어요: {detail or kind or '까닭을 알 수 없어요.'}"


async def answer(state: Any, text: str) -> AsyncIterator[dict]:
    """질문 하나에 답하면서 화면에 보낼 일을 차례로 내보낸다.

    답이 끝까지 나왔을 때만 대화에 남긴다. 도중에 멈추거나 오류가 나면 그 질문은 없던 일이 된다.
    """
    chat: Chat = state.chat
    parts: list[dict] = []
    failed: str | None = None
    limit: RateLimitInfo | None = None
    result: ResultMessage | None = None
    shown: dict[str, dict] = {}  # 공고 id -> 그릴 카드
    card_jobs: dict[str, str] = {}  # 도구 호출 id -> 공고 id

    def add_text(piece: str) -> dict:
        if not parts or parts[-1]["type"] != "text":
            parts.append({"type": "text", "text": ""})
        parts[-1]["text"] += piece
        return {"type": "text", "text": piece}

    async with ClaudeSDKClient(options_for(chat, shown)) as client:
        try:
            await client.query(text)
            async for message in client.receive_response():
                match message:
                    case SystemMessage(subtype="init", data={"mcp_servers": servers}) if any(s["status"] == "failed" for s in servers):
                        yield {"type": "error", "text": "MCP 서버를 켜지 못했어요. 터미널에서 .venv/bin/python server.py를 실행해 오류를 확인해 주세요."}
                        return
                    case StreamEvent(event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": piece}}):
                        yield add_text(piece)
                    case StreamEvent(event={"type": "content_block_start", "content_block": {"type": "tool_use", "id": tool_id, "name": name}}):
                        if name == cards.TOOL:
                            parts.append({"type": "card", "id": tool_id, "status": "running"})
                        else:
                            parts.append({"type": "tool", "id": tool_id, "title": state.titles.get(name, name), "status": "running"})
                        yield dict(parts[-1])
                    case UserMessage(content=[*blocks]):
                        for block in blocks:
                            if not isinstance(block, ToolResultBlock):
                                continue
                            part = next((p for p in parts if p.get("id") == block.tool_use_id), None)
                            if not part:
                                continue
                            part["status"] = "error" if block.is_error else "done"
                            if part["type"] == "card" and not block.is_error:
                                part["card"] = shown[card_jobs[block.tool_use_id]]
                            yield part if part["type"] == "card" else {"type": "tool_done", "id": part["id"], "status": part["status"]}
                    case AssistantMessage(error=str(kind)):
                        failed = kind
                    case AssistantMessage(content=[*blocks]):
                        card_jobs |= {b.id: b.input.get("job_id") for b in blocks if isinstance(b, ToolUseBlock) and b.name == cards.TOOL}
                    case RateLimitEvent(rate_limit_info=info):
                        limit = info
                    case ResultMessage():
                        result = message
        finally:
            if not result:  # 사용자가 멈췄다. Claude에게도 알려야 답을 끝까지 쓰지 않고 바로 멈춘다
                with anyio.move_on_after(3, shield=True), contextlib.suppress(Exception):
                    await client.interrupt()

    if result and result.subtype == "error_max_turns":
        yield add_text(f"\n\n(도구를 {MAX_STEPS}번 넘게 써서 멈췄어요. '계속해줘'라고 보내면 이어서 할게요.)")
    elif result and result.stop_reason == "refusal":
        yield {"type": "error", "text": "답을 끝내지 못했어요. 질문을 조금 바꿔서 다시 보내 주세요."}
        return
    elif not result or result.is_error:
        yield {"type": "error", "text": explain(failed, result and result.result, limit)}
        return

    usage = result.usage or {}
    tokens = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    chat.session_id = result.session_id
    # 그리지 못한 카드는 Claude가 고쳐서 다시 부르므로 남기지 않는다
    kept = [p for p in parts if p["type"] != "card" or p["status"] == "done"]
    chat.turns.append({"user": text, "parts": kept, "tokens": tokens})
    chat.save()
    yield {"type": "done", "tokens": tokens, **status()}


# ---------- 화면과 주고받기 ----------
async def ready(state: Any) -> bool:
    """새 질문을 받을 수 있는지 본다. 멈춘 답을 정리하는 데 1초쯤 걸려서 잠깐은 기다린다."""
    with anyio.move_on_after(3):
        while state.busy.locked():
            await anyio.sleep(0.05)
    return not state.busy.locked()


async def chat_api(request: Request) -> Response:
    try:
        text = (await request.json())["message"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        text = ""
    if not text:
        return JSONResponse({"error": "보낼 내용을 적어 주세요."}, status_code=400)
    state = request.app.state
    if not await ready(state):
        return JSONResponse({"error": "아직 앞 질문에 답하고 있어요."}, status_code=409)

    async def events() -> AsyncIterator[str]:
        async with state.busy:
            try:
                async for event in answer(state, text):
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            except Exception as e:
                if isinstance(e, ResultError) and "No conversation found" in str(e):  # Claude Code는 오래된 대화 기록을 지운다
                    state.chat.session_id = None
                    text_for_user = "오래된 대화라 Claude가 앞 내용을 잊었어요. 다시 보내면 여기서부터 새로 이어 갈게요."
                else:
                    log.exception("답변 중 오류")
                    text_for_user = "예상하지 못한 오류가 났어요. 웹 서버를 켠 터미널에서 자세한 내용을 볼 수 있어요."
                error = {"type": "error", "text": text_for_user}
                yield f"data: {json.dumps(error, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


async def history_api(request: Request) -> Response:
    return JSONResponse({"turns": request.app.state.chat.turns, **status()}, headers={"Cache-Control": "no-store"})


async def new_api(request: Request) -> Response:
    state = request.app.state
    if not await ready(state):
        return JSONResponse({"error": "아직 앞 질문에 답하고 있어요."}, status_code=409)
    state.chat = Chat()
    CHAT_FILE.unlink(missing_ok=True)
    return JSONResponse({"ok": True})


async def collect_api(request: Request) -> Response:
    """'새로 모으기' 버튼. Claude를 거치지 않아서 한도를 쓰지 않는다."""
    try:
        return JSONResponse({**await anyio.to_thread.run_sync(collect.collect_now), **status()})
    except JobsApiError as e:
        return JSONResponse({"error": str(e), **status()}, status_code=502)


async def index(request: Request) -> Response:
    return FileResponse(HERE / "web" / "index.html")


class LocalOnly:
    """다른 웹사이트가 몰래 이 서버에 요청을 보내 내 한도를 쓰거나 스펙을 바꾸지 못하게 한다."""

    HEADERS = [
        (b"content-security-policy", b"default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
    ]

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        origin = request.headers.get("origin")
        json_body = request.headers.get("content-type", "").startswith("application/json")
        if request.method == "POST" and (not json_body or origin not in (None, f"http://{request.headers.get('host')}")):
            return await JSONResponse({"error": "이 화면에서 보낸 요청만 받아요."}, status_code=403)(scope, receive, send)

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *self.HEADERS]
            await send(message)

        await self.app(scope, receive, send_with_headers)


app = Starlette(
    lifespan=lifespan,
    middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]), Middleware(LocalOnly)],
    routes=[
        Route("/", index),
        Route("/api/chat", chat_api, methods=["POST"]),
        Route("/api/history", history_api),
        Route("/api/new", new_api, methods=["POST"]),
        Route("/api/collect", collect_api, methods=["POST"]),
        Mount("/static", StaticFiles(directory=HERE / "web")),
    ],
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
