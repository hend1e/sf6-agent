import asyncio
import os
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from httpx import HTTPError
from ollama import ResponseError
from openai import APIError, APIStatusError
from pydantic import BaseModel, ConfigDict, Field

from .agent import ReviewLimit, run_review
from .auth import authenticate
from .auth import router as auth_router
from .coaching import RULES, asks_unlucky, ground_answer, local_answer, requested_rule
from .conversations import Message, respond
from .conversations import router as conversations_router
from .evidence import preview_answer
from .expected_value import asks_ev, explain_simulation
from .expected_value import router as ev_router
from .review import Event, Evidence, ReviewRequest
from .storage import SCHEMA, connect_pool
from .training import asks_progress, progress_answer, training_snapshot
from .videos import get_recording, router


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with await connect_pool() as pool:
        await pool.execute(SCHEMA)
        app.state.pool = pool
        app.state.generation = asyncio.Semaphore(1)
        yield


app = FastAPI(title="SF6 Agent", version="0.2.0", lifespan=lifespan)
app.middleware("http")(authenticate)
app.include_router(auth_router)
app.include_router(router)
app.include_router(ev_router)
app.include_router(conversations_router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/v1/auth/"):
        # Returning the default validation payload can echo a submitted password.
        error = exc.errors()[0]
        message = "请检查账号信息。"
        if error["type"] == "value_error":
            message = error["msg"].removeprefix("Value error, ")
        return JSONResponse({"detail": message}, status_code=422)
    return await request_validation_exception_handler(request, exc)


def configured():
    return os.getenv("LLM_PROVIDER") == "ollama" or bool(os.getenv("LLM_API_KEY", "").strip())


@app.get("/health")
async def health():
    version = await app.state.pool.fetchval("SELECT extversion FROM pg_extension WHERE extname='vector'")
    return {
        "pgvector": version,
        "model": os.getenv("LLM_MODEL"),
        "provider": os.getenv("LLM_PROVIDER"),
        "model_configured": configured(),
    }


async def generate(request, timeout=100, training=None):
    if not configured():
        raise HTTPException(503, "请配置模型服务")
    try:
        async with asyncio.timeout(timeout), app.state.generation:
            return await run_review(request, training)
    except ReviewLimit:
        raise HTTPException(502, "已达 6 轮上限，未获得有效报告") from None
    except TimeoutError:
        raise HTTPException(504, "教练响应超时") from None
    except APIStatusError as exc:
        if exc.status_code == 402:
            raise HTTPException(402, "模型服务账户余额不足") from None
        raise HTTPException(502, f"模型服务返回 {exc.status_code}") from None
    except (APIError, OSError, ValueError, HTTPError, ResponseError, RuntimeError) as exc:
        raise HTTPException(502, f"模型请求失败 {type(exc).__name__}") from None


@app.post("/api/v1/reviews", summary="根据结构化事件复盘，默认示例为合成数据")
async def review(request: ReviewRequest, http: Request):
    result = await generate(request)
    if all(e["rule_id"] in RULES for e in result["evidence"]):
        result = ground_answer(result)
    run_id = uuid4()
    await app.state.pool.execute(
        "INSERT INTO agent_runs(id, request, result, owner_id) VALUES ($1, $2, $3, $4)",
        run_id,
        request.model_dump(),
        result,
        http.state.user_id,
    )
    return {"run_id": run_id, **result}


@app.get("/api/v1/reviews/{run_id}", summary="读取报告与工具调用记录")
async def read_review(run_id: UUID, request: Request):
    result = await app.state.pool.fetchval(
        "SELECT result FROM agent_runs WHERE id=$1 AND owner_id=$2", run_id, request.state.user_id
    )
    if result is None:
        raise HTTPException(404, "没有该复盘记录")
    return {"run_id": run_id, **result}


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    quick: bool = False
    focus: Evidence | None = None
    reply_to: UUID | None = None
    revision: int | None = None


@app.get("/api/v1/videos/{recording_id}/chat")
async def history(recording_id: UUID, request: Request):
    rows = await app.state.pool.fetch(
        """SELECT c.* FROM coach_turns c JOIN recordings r
        ON r.id=c.recording_id WHERE c.recording_id=$1 AND c.revision=r.revision AND r.owner_id=$2
        ORDER BY c.created_at""",
        recording_id,
        request.state.user_id,
    )
    return [dict(row) for row in rows]


@app.post("/api/v1/videos/{recording_id}/chat")
async def chat(recording_id: UUID, body: Question, request: Request):
    pool = app.state.pool
    row = await get_recording(pool, recording_id, request.state.user_id, done=True)
    question_text, answer, training = await analyze_recording(row, body)
    async with pool.acquire() as conn, conn.transaction():
        current = await get_recording(conn, recording_id, request.state.user_id, lock=True)
        if current["revision"] != row["revision"]:
            raise HTTPException(409, "复盘标记更新了，请重新提问。")
        if training is not None and training != await training_snapshot(conn, current, body.question):
            raise HTTPException(409, "训练或复测记录刚刚更新，请重新提问。")
        turn = await conn.fetchrow(
            """INSERT INTO coach_turns(id,recording_id,question,answer,revision)
            VALUES($1,$2,$3,$4,$5) RETURNING *""",
            uuid4(),
            recording_id,
            question_text,
            answer,
            row["revision"],
        )
    return dict(turn)


@app.post("/api/v1/conversations/messages")
async def send_message(message: Message, request: Request):
    async def review_video(row, recent):
        body = Question(question=message.question)
        _, answer, _ = await analyze_recording(row, body, recent)
        return answer

    return await respond(
        app.state.pool, app.state.generation, message, review_video, request.state.user_id
    )


async def analyze_recording(row, body: Question, recent=None):
    pool = app.state.pool
    recording_id = row["id"]
    if body.revision is not None and body.revision != row["revision"]:
        raise HTTPException(409, "标记已更新，请刷新复盘后再提问。")
    events = row["events"]
    question_text = body.question
    parent = None
    if body.reply_to:
        parent = await pool.fetchrow(
            """SELECT question, answer FROM coach_turns
            WHERE id=$1 AND recording_id=$2 AND revision=$3""",
            body.reply_to,
            recording_id,
            row["revision"],
        )
        if not parent:
            raise HTTPException(409, "引用的回答已失效，请选择当前版本中的回答。")
        refs = {(e["frame"], e["rule_id"]) for e in parent["answer"]["evidence"]}
        if refs:
            events = [e for e in events if (e["frame"], e["rule_id"]) in refs]
    if body.focus:
        events = [
            event
            for event in events
            if event["frame"] == body.focus.frame and event["rule_id"] == body.focus.rule_id
        ]
        if not events:
            raise HTTPException(422, "所选关键帧已失效，请重新选择。")
        question_text = f"第 {body.focus.frame} 帧 · {body.question}"
    answer = None
    reason = None
    training = None
    if asks_ev(body.question):
        answer = explain_simulation(events)
    elif not body.focus and asks_progress(body.question):
        training = await training_snapshot(pool, row, body.question)
        rules = {plan["rule_id"] for plan in training if plan["delta"] is not None}
        events = [event for event in events if event["rule_id"] in rules]
    elif not body.focus and (rule := requested_rule(body.question)):
        events = [e for e in events if e["rule_id"] == rule]
    elif (
        not (parent or body.focus)
        and row["report"]["mistakes"]
        and any(
            word in body.question
            for word in ("最该练", "优先练", "最需要", "先练", "训练计划", "复盘这局", "练什么")
        )
    ):
        priority = row["report"]["groups"][0]["rule_id"]
        events = [e for e in events if e["rule_id"] == priority and e["decision"] == "mistake"]
    labeled = [e for e in events if e["decision"] != "unknown"]
    if training is None and not body.focus and asks_unlucky(body.question):
        labeled = [e for e in labeled if e["decision"] == "good" and e["outcome"] == "failure"]
    if answer is None and not body.quick and labeled:
        if recent is None:
            recent = await pool.fetch(
                """SELECT question,answer->>'answer' AS reply FROM coach_turns
            WHERE recording_id=$1 AND revision=$2 ORDER BY created_at DESC LIMIT 2""",
                recording_id,
                row["revision"],
            )
        if parent:
            recent = [{"question": parent["question"], "reply": parent["answer"]["answer"]}]
        context = "\n".join(
            f"问 {turn['question'][:80]} 答 {turn['reply'][:100]}" for turn in reversed(recent)
        )
        question = (
            f"此前对话\n{context}\n当前问题\n{question_text}"
            if recent and not body.focus and training is None
            else question_text
        )
        request = ReviewRequest(
            question=question,
            events=[Event.model_validate({k: e[k] for k in Event.model_fields}) for e in labeled],
        )
        try:
            answer = await generate(request, timeout=65, training=training)
        except HTTPException as exc:
            reason = exc.detail
    if answer is None and training is None and not any(e["decision"] != "unknown" for e in events):
        candidates = events if events or body.focus or parent else row["events"]
        visual = [
            e for e in candidates if e["decision"] == "unknown" and e.get("source") in ("hud", "motion")
        ]
        if visual:
            answer = preview_answer(row, visual)
            if not events:
                answer["answer"] = (
                    "这局还没有对应类型的标记，下面是可以先核对的画面线索。" + answer["answer"]
                )
        elif not row["events"]:
            answer = local_answer(body.question, [])
            answer["answer"] = row["report"]["summary"]
    if training is not None:
        answer = progress_answer(training, answer)
        answer["training"] = training
    elif answer is None:
        answer = local_answer(body.question, events)
    elif answer["mode"] != "rules":
        answer = ground_answer(answer)
    if reason:
        answer["fallback_reason"] = reason
    if body.focus:
        answer["focus"] = body.focus.model_dump()
    if parent:
        answer["reply_to"] = str(body.reply_to)
        answer["quoted_question"] = parent["question"]
    return question_text, answer, training
