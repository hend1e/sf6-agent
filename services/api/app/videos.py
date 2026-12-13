import asyncio
import hashlib
import shutil
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .coaching import RULES, comparison, metric
from .demo import examples, make_demo
from .evidence import recording_report
from .expected_value import Simulation, calculate
from .review import Event
from .storage import ROOT
from .training import training_snapshot

router = APIRouter(prefix="/api/v1")
MAX_BYTES = 5 * 1024**3
MatchResult = Literal["win", "loss", "draw", "unknown"]


class Match(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=100)
    player: str = Field(min_length=1, max_length=40)
    opponent: str = Field(min_length=1, max_length=40)
    side: Literal["P1", "P2"] = "P1"
    parent_task: UUID | None = None
    match_result: MatchResult = "unknown"


class Mark(Event):
    simulation: Simulation | None = None
    note: str = Field(default="", max_length=250)
    source: Literal["motion", "manual", "demo", "hud"] = "manual"
    motion: float | None = Field(default=None, ge=0, le=255)
    bar_drop: float | None = Field(default=None, ge=0, le=1)


class Edit(BaseModel):
    revision: int = Field(ge=0)
    events: list[Mark] = Field(max_length=500)

    @model_validator(mode="after")
    def check_events(self):
        if any(e.rule_id not in RULES for e in self.events):
            raise ValueError("不支持的标记类型")
        if len({(e.frame, e.rule_id) for e in self.events}) != len(self.events):
            raise ValueError("同一帧不能重复添加同类事件")
        return self


class RecordingInfo(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    info_revision: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=100)
    player: str = Field(min_length=1, max_length=40)
    opponent: str = Field(min_length=1, max_length=40)
    archived: bool
    match_result: MatchResult | None = None


class NewTask(BaseModel):
    rule_id: str
    goal: int = Field(default=10, ge=1, le=1000)
    revision: int | None = Field(default=None, ge=0)


class Progress(BaseModel):
    reps: int = Field(ge=0, le=1000)
    progress_revision: int | None = Field(default=None, ge=0)


async def get_recording(conn, recording_id, owner_id, *, lock=False, done=False):
    row = await conn.fetchrow(
        "SELECT * FROM recordings WHERE id=$1 AND owner_id=$2" + (" FOR UPDATE" if lock else ""),
        recording_id,
        owner_id,
    )
    if not row:
        raise HTTPException(404, "没有找到录像")
    if done and row["status"] != "done":
        raise HTTPException(409, "录像尚未解析完成")
    return row


async def enqueue(pool, owner_id, match, file=None):
    recording_id = uuid4()
    directory = ROOT / str(recording_id)
    directory.mkdir()
    path = directory / "original"
    demo = file is None
    digest = hashlib.sha256()
    try:
        if match.parent_task:
            task = await pool.fetchrow(
                """SELECT t.id, t.title, t.baseline, r.source, r.content_hash FROM training t
                        JOIN recordings r ON r.id=t.recording_id WHERE t.id=$1 AND t.owner_id=$2 AND r.owner_id=$2""",
                match.parent_task,
                owner_id,
            )
            if not task:
                raise HTTPException(404, "训练任务不存在")
            if not task["baseline"]["scored"]:
                raise HTTPException(409, "请回到原录像标注决策，恢复训练基线后再复测。")
            if (task["source"] == "demo") != demo:
                raise HTTPException(422, "演示任务请用示例复测，实战任务请上传新的实战录像。")
            if demo:
                match.title = f"{task['title']}复测 · 训练样例"
        if demo:
            await asyncio.to_thread(make_demo, directory / "demo.mp4", bool(match.parent_task))
            (directory / "demo.mp4").replace(path)
            events = examples(bool(match.parent_task))
            fingerprint = None
        else:
            if file.size and file.size > MAX_BYTES:
                raise HTTPException(413, "录像不能超过 5 GiB")
            size = 0
            with path.open("wb") as output:
                while data := await file.read(1024 * 1024):
                    size += len(data)
                    if size > MAX_BYTES:
                        raise HTTPException(413, "录像不能超过 5 GiB")
                    digest.update(data)
                    await asyncio.to_thread(output.write, data)
            if not size:
                raise HTTPException(422, "录像文件为空")
            events = []
            fingerprint = digest.hexdigest()
            if match.parent_task and fingerprint == task["content_hash"]:
                raise HTTPException(409, "这是原来的录像，请录制一段新的对局用于复测。")
        await pool.execute(
            """INSERT INTO recordings
            (id,title,player,opponent,side,source,status,file_bytes,events,parent_task,content_hash,match_result,owner_id)
            VALUES ($1,$2,$3,$4,$5,$6,'queued',$7,$8,$9,$10,$11,$12)""",
            recording_id,
            match.title,
            match.player,
            match.opponent,
            match.side,
            "demo" if demo else "upload",
            path.stat().st_size,
            events,
            match.parent_task,
            fingerprint,
            match.match_result,
            owner_id,
        )
    except (Exception, asyncio.CancelledError):
        if not await pool.fetchval("SELECT EXISTS(SELECT 1 FROM recordings WHERE id=$1)", recording_id):
            shutil.rmtree(directory, ignore_errors=True)
        raise
    return {"video_id": recording_id, "status": "queued"}


@router.get("/rules")
async def rules():
    return [{"id": key, "label": rule[0], "drill": rule[1]} for key, rule in RULES.items()]


@router.post("/videos/upload", status_code=202)
async def upload(
    request: Request,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(max_length=100)] = "实战复盘",
    player: Annotated[str, Form(max_length=40)] = "我方",
    opponent: Annotated[str, Form(max_length=40)] = "对手",
    side: Annotated[Literal["P1", "P2"], Form()] = "P1",
    parent_task: Annotated[UUID | None, Form()] = None,
    match_result: Annotated[MatchResult, Form()] = "unknown",
):
    if not all(item.strip() for item in (title, player, opponent)):
        raise HTTPException(422, "请填写录像标题和双方角色")
    match = Match(
        title=title,
        player=player,
        opponent=opponent,
        side=side,
        parent_task=parent_task,
        match_result=match_result,
    )
    return await enqueue(request.app.state.pool, request.state.user_id, match, file)


@router.post("/videos/demo", status_code=202)
async def demo(request: Request, parent_task: UUID | None = None):
    title = "训练场 · 攻防复盘样例"
    return await enqueue(
        request.app.state.pool,
        request.state.user_id,
        Match(title=title, player="训练者", opponent="CPU", parent_task=parent_task),
    )


@router.get("/videos")
async def videos(request: Request):
    rows = await request.app.state.pool.fetch(
        """SELECT id,created_at,title,player,opponent,side,source,
                  status,progress,error,meta,report,parent_task,file_bytes,archived_at,info_revision,match_result,revision
                  FROM recordings WHERE owner_id=$1 ORDER BY created_at DESC""",
        request.state.user_id,
    )
    return [dict(r) for r in rows]


@router.get("/videos/{recording_id}")
async def detail(request: Request, recording_id: UUID):
    return await recording_detail(request.app.state.pool, recording_id, request.state.user_id)


async def recording_detail(pool, recording_id, owner_id):
    row = dict(await get_recording(pool, recording_id, owner_id))
    for key in ["content_hash", "lease_until", "attempt"]:
        row.pop(key)
    if row["status"] == "done" and "highlights" not in row["report"]:
        row["report"] = recording_report(row["events"], row["meta"])
    if row["status"] == "done" and row["parent_task"]:
        task = await pool.fetchrow("SELECT * FROM training WHERE id=$1", row["parent_task"])
        row["comparison"] = comparison(task["baseline"], row["events"], task["rule_id"])
        row["comparison"]["original"] = task["recording_id"]
    return row


@router.get("/videos/{recording_id}/export")
async def export_report(request: Request, recording_id: UUID, revision: int | None = None):
    async with (
        request.app.state.pool.acquire() as conn,
        conn.transaction(isolation="repeatable_read", readonly=True),
    ):
        row = await recording_detail(conn, recording_id, request.state.user_id)
        if row["status"] != "done":
            raise HTTPException(409, "解析完成后可以导出报告。")
        if revision is not None and row["revision"] != revision:
            raise HTTPException(409, "标记已更新，请刷新后导出。")
        turns = await conn.fetch(
            """SELECT id,created_at,question,answer FROM coach_turns
            WHERE recording_id=$1 AND revision=$2 ORDER BY created_at""",
            recording_id,
            row["revision"],
        )
        row["coach_turns"] = [dict(turn) for turn in turns]
        row["training"] = await training_snapshot(conn, row, "")
        row["simulations"] = [
            {
                "frame": e["frame"],
                "rule_id": e["rule_id"],
                **calculate(Simulation.model_validate(e["simulation"])),
            }
            for e in row["events"]
            if e.get("simulation")
        ]
        row["export_version"] = 1
        return row


@router.patch("/videos/{recording_id}")
async def update_info(request: Request, recording_id: UUID, body: RecordingInfo):
    pool = request.app.state.pool
    row = await pool.fetchrow(
        """UPDATE recordings SET title=$3,player=$4,opponent=$5,
        archived_at=CASE WHEN $6 THEN coalesce(archived_at,now()) ELSE NULL END,
        match_result=coalesce($7,match_result),info_revision=info_revision+1 WHERE id=$1 AND info_revision=$2 AND owner_id=$8 RETURNING id""",
        recording_id,
        body.info_revision,
        body.title,
        body.player,
        body.opponent,
        body.archived,
        body.match_result,
        request.state.user_id,
    )
    if not row:
        await get_recording(pool, recording_id, request.state.user_id)
        raise HTTPException(409, "录像信息已在其他窗口更新，请刷新后重试。")
    return await detail(request, recording_id)


@router.post("/videos/{recording_id}/retry", status_code=202)
async def retry(request: Request, recording_id: UUID):
    status = await request.app.state.pool.execute(
        """UPDATE recordings SET status='queued',progress=0,error=NULL
        WHERE id=$1 AND status='failed' AND owner_id=$2""",
        recording_id,
        request.state.user_id,
    )
    if status == "UPDATE 0":
        raise HTTPException(409, "只能重试解析失败的录像")
    return {"status": "queued"}


@router.get("/videos/{recording_id}/media/{kind}")
async def playback(request: Request, recording_id: UUID, kind: Literal["play", "poster"]):
    row = await get_recording(request.app.state.pool, recording_id, request.state.user_id, done=True)
    path = (
        ROOT / str(recording_id) / str(row["attempt"]) / ("play.mp4" if kind == "play" else "poster.jpg")
    )
    if not path.is_file():
        raise HTTPException(404, "播放文件不存在")
    return FileResponse(path)


@router.put("/videos/{recording_id}/events")
async def edit(request: Request, recording_id: UUID, update: Edit):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        row = await get_recording(conn, recording_id, request.state.user_id, lock=True, done=True)
        if row["revision"] != update.revision:
            raise HTTPException(409, "标记已在其他窗口更新，请刷新后重试。")
        if any(e.frame >= row["meta"]["frames"] for e in update.events):
            raise HTTPException(422, "帧号超出录像范围")
        events = []
        for mark in sorted(update.events, key=lambda e: e.frame):
            item = mark.model_dump(exclude_none=True)
            if item not in row["events"]:
                item["source"] = "manual"
                item.pop("motion", None)
                item.pop("bar_drop", None)
            events.append(item)
        if events != row["events"]:
            await store_events(conn, row, events)
    return await detail(request, recording_id)


async def store_events(conn, row, events):
    recording_id = row["id"]
    await conn.execute(
        """INSERT INTO recording_versions(recording_id,revision,events,report)
        VALUES ($1,$2,$3,$4)""",
        recording_id,
        row["revision"],
        row["events"],
        row["report"],
    )
    await conn.execute(
        """UPDATE recordings SET events=$2,report=$3,revision=revision+1
                          WHERE id=$1""",
        recording_id,
        events,
        recording_report(events, row["meta"]),
    )
    # Keep the baseline aligned with corrections until the first retest finishes.
    plans = await conn.fetch(
        """SELECT id,rule_id,baseline FROM training WHERE recording_id=$1
        AND NOT EXISTS (SELECT 1 FROM recordings WHERE parent_task=training.id AND status='done')
        FOR UPDATE""",
        recording_id,
    )
    for plan in plans:
        baseline = metric(events, plan["rule_id"])
        if baseline != plan["baseline"]:
            await conn.execute("UPDATE training SET baseline=$2 WHERE id=$1", plan["id"], baseline)


@router.get("/videos/{recording_id}/versions")
async def versions(request: Request, recording_id: UUID):
    rows = await request.app.state.pool.fetch(
        """SELECT v.revision, v.saved_at, v.report->'total' AS total, v.report->'score' AS score,
        (SELECT count(*) FROM coach_turns c WHERE c.recording_id=v.recording_id
        AND c.revision=v.revision) AS turns FROM recording_versions v
        JOIN recordings r ON r.id=v.recording_id WHERE v.recording_id=$1 AND r.owner_id=$2 ORDER BY v.revision DESC""",
        recording_id,
        request.state.user_id,
    )
    return [dict(row) for row in rows]


class Restore(BaseModel):
    revision: int = Field(ge=0)


@router.post("/videos/{recording_id}/versions/{version}/restore")
async def restore(request: Request, recording_id: UUID, version: int, body: Restore):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        row = await get_recording(conn, recording_id, request.state.user_id, lock=True, done=True)
        if row["revision"] != body.revision:
            raise HTTPException(409, "标记已更新，请刷新复盘后再恢复。")
        events = await conn.fetchval(
            "SELECT events FROM recording_versions WHERE recording_id=$1 AND revision=$2",
            recording_id,
            version,
        )
        if events is None:
            raise HTTPException(404, "没有对应的历史版本。")
        await store_events(conn, row, events)
        turns = await conn.fetch(
            "SELECT * FROM coach_turns WHERE recording_id=$1 AND revision=$2",
            recording_id,
            version,
        )
        restored_ids = {str(t["id"]): uuid4() for t in turns}
        for turn in turns:
            answer = turn["answer"]
            if answer.get("reply_to") in restored_ids:
                answer["reply_to"] = str(restored_ids[answer["reply_to"]])
        await conn.executemany(
            """INSERT INTO coach_turns(id,recording_id,question,answer,revision,created_at)
            VALUES($1,$2,$3,$4,$5,$6)""",
            [
                (
                    restored_ids[str(t["id"])],
                    recording_id,
                    t["question"],
                    t["answer"],
                    row["revision"] + 1,
                    t["created_at"],
                )
                for t in turns
            ],
        )
    return await detail(request, recording_id)


@router.post("/videos/{recording_id}/tasks")
async def create_task(request: Request, recording_id: UUID, body: NewTask):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        row = await get_recording(conn, recording_id, request.state.user_id, lock=True, done=True)
        if body.revision is not None and row["revision"] != body.revision:
            raise HTTPException(409, "标记已更新，请重新分析录像后加入训练。")
        stats = metric(row["events"], body.rule_id)
        if not stats["scored"]:
            raise HTTPException(422, "请先判断至少一处决策，再建立训练基线。")
        title, drill = RULES[body.rule_id]
        task = await conn.fetchrow(
            """INSERT INTO training (id,recording_id,rule_id,goal,title,instruction,baseline,owner_id)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(recording_id,rule_id)
            DO UPDATE SET rule_id=EXCLUDED.rule_id RETURNING *""",
            uuid4(),
            recording_id,
            body.rule_id,
            body.goal,
            title,
            drill,
            stats,
            request.state.user_id,
        )
        return dict(task)


@router.get("/tasks")
async def tasks(request: Request):
    rows = await request.app.state.pool.fetch(
        """SELECT t.*,r.title AS video_title,r.source,r.player,r.opponent,r.side,
        (SELECT id FROM recordings WHERE parent_task=t.id AND status!='failed' ORDER BY created_at DESC LIMIT 1) AS retest_id
        FROM training t LEFT JOIN recordings r ON r.id=t.recording_id WHERE t.owner_id=$1 ORDER BY t.created_at DESC""",
        request.state.user_id,
    )
    summaries = await request.app.state.pool.fetch(
        """
        SELECT id, parent_task, created_at, report->'groups' AS groups FROM recordings
        WHERE parent_task IS NOT NULL AND status='done' AND owner_id=$1 ORDER BY created_at
    """,
        request.state.user_id,
    )
    by_task = {row["id"]: {**row, "history": []} for row in rows}
    for item in summaries:
        plan = by_task.get(item["parent_task"])
        if not plan:
            continue
        group = next((g for g in item["groups"] if g["rule_id"] == plan["rule_id"]), None)
        plan["history"].append(
            {
                "id": item["id"],
                "created_at": item["created_at"],
                "score": group["score"] if group else None,
                "scored": group["scored"] if group else 0,
            }
        )
    return list(by_task.values())


@router.patch("/tasks/{task_id}")
async def progress(request: Request, task_id: UUID, body: Progress):
    row = await request.app.state.pool.fetchrow(
        """UPDATE training SET reps=$2,progress_revision=progress_revision+1,
        completed_at=CASE WHEN $2=goal THEN coalesce(completed_at,now()) ELSE NULL END
        WHERE id=$1 AND $2<=goal AND ($3::int IS NULL OR $3=progress_revision) AND owner_id=$4 RETURNING *""",
        task_id,
        body.reps,
        body.progress_revision,
        request.state.user_id,
    )
    if not row:
        goal = await request.app.state.pool.fetchval(
            "SELECT goal FROM training WHERE id=$1 AND owner_id=$2", task_id, request.state.user_id
        )
        if goal is None:
            raise HTTPException(404, "训练任务不存在")
        if body.reps > goal:
            raise HTTPException(422, "训练次数超出目标")
        raise HTTPException(409, "训练次数已在其他窗口更新，请查看最新进度后重试。")
    return dict(row)
