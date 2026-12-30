"""취업준비 도우미 웹 채팅. 내 컴퓨터에서 나 혼자 쓴다.

실행: .venv/bin/python web.py  ->  http://127.0.0.1:8000

브라우저가 이 서버에 말을 보내면 Claude API에 전달하고, Claude가 도구를 쓰겠다고 하면
server.py(MCP 서버)를 불러 결과를 돌려준다. 도구를 server.py에 추가하면 여기서도 바로 쓸 수 있다.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
from collections import Counter
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import anthropic
import anyio
import uvicorn
from anthropic.lib.tools.mcp import async_mcp_tool
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from jobs_api import read_env

HERE = Path(__file__).parent
PORT = int(os.environ.get("PORT", 8000))
MODEL = "claude-opus-5-6"
MAX_STEPS = 15  # 질문 하나에 Claude를 부르는 최대 횟수. 요금이 끝없이 나오지 않게 막는다
PRICES = {"input": 4.0, "cache_write": 5.0, "cache_read": 0.2, "output": 20.0}  # 100만 토큰당 달러
BETAS = [
    "server-side-fallback-2026-07-01",  # 안전 필터가 잘못 막으면 다른 모델이 이어서 답한다
    "thinking-display-updates-2026-08-18",  # 도구를 쓰는 중간에 하는 말도 보여준다
]
SYSTEM = """사용자 한 명의 취업 준비를 돕는 도우미입니다. 사용자는 자기 컴퓨터의 채팅 화면에서 혼자 씁니다. 오늘은 {today}입니다.

한국어로 답하세요. 결론을 먼저 말하고, 필요한 만큼만 씁니다. 화면은 제목, 목록, 표, 굵은 글씨, 링크를 보여줄 수 있습니다.
공고를 소개할 때는 마감일과 원문 링크를 함께 적으세요.

{instructions}"""

log = logging.getLogger("web")


class Chat:
    """대화 하나. messages는 Claude에게 보내는 기록이고, turns는 화면에 다시 그릴 기록이다.

    Claude에게 보낸 기록은 중간을 고치면 안 되므로 뒤에 붙이기만 한다. system도 대화가 끝날 때까지 그대로 둔다.
    """

    def __init__(self, instructions: str) -> None:
        self.system = SYSTEM.format(today=date.today().isoformat(), instructions=instructions)
        self.messages: list[dict] = []
        self.turns: list[dict] = []


# ---------- MCP 서버 연결 ----------
@contextlib.asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    """웹 서버가 켜져 있는 동안 server.py를 함께 띄워 둔다."""
    data_dir = os.environ.get("JOB_PREP_DATA_DIR")
    params = StdioServerParameters(
        command=sys.executable, args=[str(HERE / "server.py")], cwd=HERE,
        env={"JOB_PREP_DATA_DIR": data_dir} if data_dir else None,
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        hello = await session.initialize()
        tools = (await session.list_tools()).tools
        app.state.instructions = hello.instructions or ""
        app.state.tools = [async_mcp_tool(t, session) for t in tools]
        app.state.titles = {t.name: t.title or t.name for t in tools}
        app.state.chat = Chat(app.state.instructions)
        app.state.busy = anyio.Lock()
        print(f"\n  취업준비 도우미가 켜졌어요 (도구 {len(tools)}개): http://127.0.0.1:{PORT}\n  끄려면 Ctrl+C를 누르세요.\n", flush=True)
        yield


# ---------- Claude와 대화 ----------
def explain(error: Exception) -> str:
    """API 오류를 사용자가 무엇을 하면 되는지 알 수 있는 말로 바꾼다."""
    match error:
        case anthropic.AuthenticationError():
            return "Claude API 키가 맞지 않아요. .env 파일의 ANTHROPIC_API_KEY를 확인해 주세요."
        case anthropic.PermissionDeniedError():
            return "이 API 키로는 쓸 수 없는 기능이에요. Claude Console에서 키 권한을 확인해 주세요."
        case anthropic.RateLimitError():
            return "요청이 잠깐 몰렸어요. 조금 뒤에 다시 보내 주세요."
        case anthropic.APIStatusError() if "credit balance" in error.message:
            return "Claude API 크레딧이 부족해요. Claude Console의 결제 메뉴에서 충전해 주세요."
        case anthropic.APIStatusError():
            return f"Claude API 오류예요 ({error.type or error.status_code}): {error.message}"
        case anthropic.APIConnectionError():
            return "Claude API에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."
    if isinstance(error, TypeError) and "authentication" in str(error):  # 키가 하나도 없을 때 SDK가 내는 오류
        return "Claude API 키가 아직 없어요. .env 파일의 ANTHROPIC_API_KEY= 뒤에 키를 넣고 저장한 다음 다시 보내 주세요."
    log.error("답변 중 오류", exc_info=error)
    return "예상하지 못한 오류가 났어요. 웹 서버를 켠 터미널에서 자세한 내용을 볼 수 있어요."


def cost_of(usage: Counter) -> float:
    return sum(usage[kind] * price for kind, price in PRICES.items()) / 1_000_000


async def answer(state: Any, text: str) -> AsyncIterator[dict]:
    """질문 하나에 답하면서 화면에 보낼 일을 차례로 내보낸다.

    답이 끝까지 나왔을 때만 대화 기록에 남긴다. 도중에 멈추거나 오류가 나면 그 질문은 없던 일이 된다.
    """
    chat: Chat = state.chat
    turn: list[dict] = [{"role": "user", "content": text}]
    parts: list[dict] = []
    usage: Counter = Counter()

    def add_text(kind: str, piece: str) -> dict:
        if not parts or parts[-1]["type"] != kind:
            parts.append({"type": kind, "text": ""})
        parts[-1]["text"] += piece
        return {"type": kind, "text": piece}

    async with anthropic.AsyncAnthropic(api_key=read_env("ANTHROPIC_API_KEY") or None) as client:
        runner = client.beta.messages.tool_runner(
            model=MODEL, max_tokens=64000, system=chat.system, messages=[*chat.messages, *turn],
            tools=state.tools, stream=True, thread=False, max_iterations=MAX_STEPS,
            thinking={"type": "adaptive", "display": "updates"}, output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"}, fallbacks="default", betas=BETAS,
        )
        try:
            async for stream in runner:
                async for event in stream:
                    if event.type == "text":
                        yield add_text("text", event.text)
                    elif event.type == "thinking" and event.thinking:
                        yield add_text("progress", event.thinking)
                    elif event.type == "content_block_start" and event.content_block.type == "tool_use":
                        block = event.content_block
                        tool = {"type": "tool", "id": block.id, "title": state.titles.get(block.name, block.name), "status": "running"}
                        parts.append(tool)
                        yield dict(tool)

                message = await stream.get_final_message()
                turn.append({"role": "assistant", "content": message.content})
                usage.update({
                    "input": message.usage.input_tokens, "output": message.usage.output_tokens,
                    "cache_write": message.usage.cache_creation_input_tokens or 0,
                    "cache_read": message.usage.cache_read_input_tokens or 0,
                })
                if message.stop_reason != "tool_use":
                    continue
                results = await runner.generate_tool_call_response()  # 여기서 MCP 도구가 실행된다
                if results is None:
                    continue
                turn.append(results)
                for result in results["content"]:
                    status = "error" if result.get("is_error") else "done"
                    for part in parts:
                        if part.get("id") == result["tool_use_id"]:
                            part["status"] = status
                    yield {"type": "tool_done", "id": result["tool_use_id"], "status": status}
        finally:
            with anyio.CancelScope(shield=True):  # 사용자가 멈춰도 연결은 제대로 닫는다
                await runner.close()

    cut_tool = message.stop_reason == "max_tokens" and any(b.type == "tool_use" for b in message.content)
    if message.stop_reason == "refusal" or cut_tool:
        yield {"type": "error", "text": "답을 끝내지 못했어요. 질문을 조금 바꿔서 다시 보내 주세요."}
        return
    if message.stop_reason == "max_tokens":
        yield add_text("text", "\n\n(답이 너무 길어서 여기서 잘렸어요.)")
    if message.stop_reason == "tool_use":
        yield add_text("text", f"\n\n(도구를 {MAX_STEPS}번 넘게 써서 멈췄어요. '계속해줘'라고 보내면 이어서 할게요.)")

    done = {"cost": round(cost_of(usage), 4), "tokens": sum(usage.values())}
    chat.messages.extend(turn)
    chat.turns.append({"user": text, "parts": parts, **done})
    yield {"type": "done", **done}


# ---------- 화면과 주고받기 ----------
async def chat_api(request: Request) -> Response:
    try:
        text = (await request.json())["message"].strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        text = ""
    if not text:
        return JSONResponse({"error": "보낼 내용을 적어 주세요."}, status_code=400)
    state = request.app.state
    if state.busy.locked():
        return JSONResponse({"error": "아직 앞 질문에 답하고 있어요."}, status_code=409)

    async def events() -> AsyncIterator[str]:
        async with state.busy:
            try:
                async for event in answer(state, text):
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'text': explain(e)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


async def history_api(request: Request) -> Response:
    return JSONResponse({"turns": request.app.state.chat.turns}, headers={"Cache-Control": "no-store"})


async def new_api(request: Request) -> Response:
    state = request.app.state
    if state.busy.locked():
        return JSONResponse({"error": "아직 앞 질문에 답하고 있어요."}, status_code=409)
    state.chat = Chat(state.instructions)
    return JSONResponse({"ok": True})


async def index(request: Request) -> Response:
    return FileResponse(HERE / "web" / "index.html")


class LocalOnly:
    """다른 웹사이트가 몰래 이 서버에 요청을 보내 내 요금을 쓰거나 스펙을 바꾸지 못하게 한다."""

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
        Mount("/static", StaticFiles(directory=HERE / "web")),
    ],
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
