"""Standalone coaching conversations, optionally grounded in a selected replay."""

import asyncio
import os
from collections import Counter
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from httpx import HTTPError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from ollama import ResponseError
from openai import APIError
from pydantic import BaseModel, ConfigDict, Field

from .agent import coach_model
from .coaching import RULES, metric, requested_rule
from .evidence import asks_daily, clip_for, daily_report, recording_report
from .videos import get_recording

router = APIRouter(prefix="/api/v1/conversations")


class Message(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    question: str = Field(min_length=1, max_length=500)
    conversation_id: UUID
    position: int = Field(ge=1)
    recording_id: UUID | None = None


@router.get("")
async def list_conversations(request: Request):
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM conversations WHERE owner_id=$1 ORDER BY updated_at DESC", request.state.user_id
    )
    return [dict(row) for row in rows]


@router.get("/{conversation_id}")
async def read_conversation(request: Request, conversation_id: UUID):
    turns = await request.app.state.pool.fetch(
        """SELECT t.* FROM conversation_turns t JOIN conversations c ON c.id=t.conversation_id
        WHERE t.conversation_id=$1 AND c.owner_id=$2 ORDER BY position""",
        conversation_id,
        request.state.user_id,
    )
    return [dict(t) for t in turns]


def asks_history(question):
    return any(
        term in question
        for term in (
            "战绩",
            "历史表现",
            "最近几局",
            "最近表现",
            "胜率",
            "最近的表现",
            "历史记录",
            "最近的复盘",
            "最近对局",
            "最近的对局",
            "历史对局",
            "最近打得",
            "最近打的",
        )
    )


async def history_answer(pool, question, owner_id):
    rows = await pool.fetch(
        """SELECT id,title,report,match_result FROM recordings
        WHERE status='done' AND archived_at IS NULL AND owner_id=$2
        AND source=CASE WHEN $1 THEN 'demo' ELSE 'upload' END
        ORDER BY created_at DESC LIMIT 10""",
        "演示" in question,
        owner_id,
    )
    demo = "演示" in question
    source = "演示" if demo else "实战"
    rule = requested_rule(question)
    items = []
    for row in rows:
        stats = row["report"]
        if rule:
            stats = next((g for g in stats["groups"] if g["rule_id"] == rule), None)
            if not stats:
                continue
        items.append(
            {
                "id": str(row["id"]),
                "title": row["title"],
                "source": source,
                "match_result": row["match_result"],
                "scored": stats["scored"],
                "mistakes": stats["mistakes"],
                "score": stats["score"],
            }
        )
    count = sum(v["scored"] for v in items)
    good = count - sum(v["mistakes"] for v in items)
    label = RULES[rule][0] if rule else "全部类型"
    if count:
        text = f"最近 {len(items)} 段{source}录像中，{label}共标注 {count} 次决策，合理 {good} 次，合理率 {round(100 * good / count)}%。"
    elif items:
        text = "这些录像还需要标注决策。打开一段录像，确认关键片段的决策质量后就能比较。"
    elif rows:
        text = f"最近的{source}录像中还没有「{label}」记录。"
    else:
        text = f"还没有{source}录像。你可以上传对局，或选择一段演示录像体验复盘。"
    outcomes = Counter(v["match_result"] for v in items)
    played = outcomes["win"] + outcomes["loss"] + outcomes["draw"]
    if played:
        text = (
            f"已记录胜负的 {played} 场中，{outcomes['win']} 胜、{outcomes['loss']} 负、{outcomes['draw']} 平，胜率 {round(100 * outcomes['win'] / played)}%。\n"
            + text
        )
    elif items and not demo:
        text += "在录像库点「…」补录对局胜负，就能统计胜率。"
    return {"mode": "rules", "answer": text, "recordings": items}


async def progress_summary(pool, owner_id):
    rows = await pool.fetch(
        """SELECT t.title,t.goal,t.reps,t.rule_id,r.source,t.baseline,
        (SELECT report->'groups' FROM recordings WHERE parent_task=t.id AND status='done'
        ORDER BY created_at DESC LIMIT 1) AS groups
        FROM training t LEFT JOIN recordings r ON t.recording_id=r.id
        WHERE t.owner_id=$1 ORDER BY t.created_at DESC LIMIT 10""",
        owner_id,
    )
    lines = []
    for row in rows:
        label = "演示 · " if row["source"] == "demo" else ""
        line = f"{label}{row['title']}　{row['reps']} / {row['goal']} 次"
        group = next((g for g in row["groups"] or [] if g["rule_id"] == row["rule_id"]), None)
        if group and group["scored"] and row["baseline"]["scored"]:
            line += f"　合理率 {row['baseline']['score']}% → {group['score']}%"
        lines.append(line)
    return {
        "mode": "rules",
        "answer": "\n".join(lines) or "还没有训练任务。可以告诉我你想练什么。",
        "show_tasks": True,
    }


async def general_answer(generation, question, recent):
    rule = requested_rule(question)
    planning = any(
        w in question
        for w in (
            "训练计划",
            "练习计划",
            "怎么练",
            "练什么",
            "安排训练",
            "如何练",
            "怎么训练",
            "制定计划",
            "训练方案",
            "练一下",
        )
    )
    if planning and not rule:
        for row in recent:
            rule = requested_rule(row["question"]) or row["answer"].get("plan", {}).get("rule_id")
            if rule:
                break
        rule = rule or "anti_air"
    prompt = """你是 Roundlab 的街霸6私人教练。用自然简洁的中文和玩家交流，直接回答，最多250字。
可以闲聊，回答角色、操作、对局思路等问题。缺少关键信息时追问。用纯文本。
没有附带录像，禁止编造用户战绩、行为、帧数或具体复盘。需要看录像时请用户点上传录像或从录像库选择。
不要声称已经创建或修改计划。"""
    if rule:
        prompt += f"可参考已有的{RULES[rule][0]}练习：{RULES[rule][1]}"
    if planning:
        prompt += "这次给出具体练习步骤和验收目标，每组练10次。"
    messages = [SystemMessage(content=prompt)]
    for row in reversed(recent):
        messages.extend(
            [HumanMessage(content=row["question"][:220]), AIMessage(content=row["reply"][:350])]
        )
    messages.append(HumanMessage(content=question))
    try:
        async with asyncio.timeout(65), generation:
            result = await coach_model().ainvoke(messages)
        text = result.text.strip().replace("**", "")
        if not text:
            raise ValueError("empty reply")
        answer = {"answer": text, "mode": os.getenv("LLM_PROVIDER", "deepseek")}
    except (APIError, HTTPError, ResponseError, OSError, RuntimeError, ValueError, KeyError):
        answer = {
            "mode": "rules",
            "fallback_reason": "模型暂时不可用",
            "answer": RULES[rule][1]
            if rule
            else "可以上传录像提取关键片段，或查询最近的训练进度。稍后可重新提问。",
        }
    if planning:
        title, drill = RULES[rule]
        answer["plan"] = {"rule_id": rule, "title": title, "instruction": drill, "goal": 10}
    return answer


def check_position(existing, message):
    if (
        existing
        and existing["question"] == message.question
        and existing["recording_id"] == message.recording_id
    ):
        return {key: value for key, value in existing.items() if key != "reply"}
    raise HTTPException(409, "对话已更新，请重新打开这段对话。")


async def respond(pool, generation, message, review_video, owner_id):
    daily = asks_daily(message.question)
    if daily:
        message = message.model_copy(update={"recording_id": None})
    cid = message.conversation_id
    recent = await pool.fetch(
        """SELECT t.*,answer->>'answer' AS reply FROM conversation_turns t
        JOIN conversations c ON c.id=t.conversation_id
        WHERE conversation_id=$1 AND c.owner_id=$2 ORDER BY position DESC LIMIT 4""",
        cid,
        owner_id,
    )
    previous = recent[0]["position"] if recent else 0
    if previous + 1 != message.position:
        return check_position(
            next((t for t in recent if t["position"] == message.position), None), message
        )
    question = message.question
    recording_id = message.recording_id
    revision = None
    if recording_id:
        row = await get_recording(pool, recording_id, owner_id, done=True)
        revision = row["revision"]
        context = [r for r in recent if r["recording_id"] == recording_id and r["revision"] == revision][
            :2
        ]
        answer = await review_video(row, context)
        report = row["report"]
        if "highlights" not in report:
            report = recording_report(row["events"], row["meta"])
        answer["report"] = {k: report[k] for k in ("scored", "total", "score", "mistakes", "summary")}
        by_ref = {(e["frame"], e["rule_id"]): e for e in row["events"]}
        answer["clips"] = [clip_for(row, by_ref[e["frame"], e["rule_id"]]) for e in answer["evidence"]]
        answer["title"] = row["title"]
        answer["source"] = row["source"]
    elif daily:
        rows = await pool.fetch(
            """SELECT id,title,revision,meta,report,events FROM recordings
            WHERE owner_id=$1 AND source='upload' AND archived_at IS NULL AND status='done'
            AND created_at >= (date_trunc('day',now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai')
            AND created_at <= now() ORDER BY created_at DESC""",
            owner_id,
        )
        answer = daily_report(rows)
    elif asks_history(question):
        answer = await history_answer(pool, question, owner_id)
    elif any(
        w in question
        for w in (
            "训练进度",
            "复测",
            "打卡",
            "训练进展",
            "有进步",
            "我的进度",
            "训练前",
            "练得",
            "我的训练计划",
        )
    ):
        answer = await progress_summary(pool, owner_id)
    else:
        answer = await general_answer(generation, question, [r for r in recent if not r["recording_id"]])
    async with pool.acquire() as conn, conn.transaction():
        if recording_id:
            current = await get_recording(conn, recording_id, owner_id, lock=True)
            if current["revision"] != revision:
                raise HTTPException(409, "录像标记已更新，请重新发送。")
        if message.position == 1:
            await conn.execute(
                "INSERT INTO conversations(id,title,owner_id) VALUES($1,$2,$3) ON CONFLICT DO NOTHING",
                cid,
                question[:48],
                owner_id,
            )
        saved = await conn.fetchval(
            """UPDATE conversations SET turn_count=turn_count+1, updated_at=now()
            WHERE id=$1 AND turn_count=$2 AND owner_id=$3 RETURNING turn_count""",
            cid,
            previous,
            owner_id,
        )
        if not saved:
            existing = await conn.fetchrow(
                """SELECT t.* FROM conversation_turns t JOIN conversations c ON c.id=t.conversation_id
                WHERE conversation_id=$1 AND position=$2 AND c.owner_id=$3""",
                cid,
                message.position,
                owner_id,
            )
            return check_position(existing, message)
        turn = await conn.fetchrow(
            """INSERT INTO conversation_turns(id,conversation_id,position,question,answer,recording_id,revision)
            VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING *""",
            uuid4(),
            cid,
            saved,
            question,
            answer,
            recording_id,
            revision,
        )
    return dict(turn)


@router.post("/messages/{turn_id}/task")
async def save_plan(request: Request, turn_id: UUID):
    pool = request.app.state.pool
    plan = await pool.fetchval(
        """SELECT t.answer->'plan' FROM conversation_turns t
        JOIN conversations c ON c.id=t.conversation_id WHERE t.id=$1 AND c.owner_id=$2""",
        turn_id,
        request.state.user_id,
    )
    if not plan:
        raise HTTPException(404, "这条回答没有训练计划")
    task = await pool.fetchrow(
        """INSERT INTO training(id,origin_message,rule_id,title,instruction,goal,baseline,owner_id)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(origin_message)
        DO UPDATE SET origin_message=EXCLUDED.origin_message RETURNING *""",
        uuid4(),
        turn_id,
        plan["rule_id"],
        plan["title"],
        plan["instruction"],
        plan["goal"],
        metric([]),
        request.state.user_id,
    )
    return dict(task)
