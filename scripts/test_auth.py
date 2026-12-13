"""Integration test against a temporary Postgres database. Run inside the API container."""

import asyncio
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import asyncpg
from httpx import ASGITransport, AsyncClient


async def scenario():
    from app.auth import digest
    from app.main import app

    base = "http://test/api/v1/"
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url=base) as player,
        AsyncClient(transport=transport, base_url=base) as admin,
    ):
        pool = app.state.pool
        code = secrets.token_urlsafe(24)
        await pool.execute("INSERT INTO owner_setup(code_hash) VALUES($1)", digest(code))
        legacy = uuid4()
        await pool.execute("INSERT INTO conversations(id,title) VALUES($1,'legacy')", legacy)
        creds = {"username": "测试玩家", "password": secrets.token_urlsafe(18)}
        owner = {"username": "owner", "password": secrets.token_urlsafe(18)}
        assert (await player.get("videos")).status_code == 401
        assert (await player.post("auth/register", json=creds)).status_code == 201
        assert (await player.get("auth/accounts")).status_code == 403
        assert (await player.get("conversations")).json() == []
        assert (
            await admin.post("auth/register", json={**owner, "setup_code": "invalid"})
        ).status_code == 400
        registered = await admin.post("auth/register", json={**owner, "setup_code": code})
        assert registered.status_code == 201 and registered.json()["role"] == "admin"
        assert (await admin.get("conversations")).json()[0]["id"] == str(legacy)
        assert (await player.post("auth/activate", json={"setup_code": code})).status_code == 400
        print("Registration, admin role, one-time import and rollback passed")

        turn = {"question": "查看我的训练进度", "conversation_id": str(uuid4()), "position": 1}
        response = (await player.post("conversations/messages", json=turn)).raise_for_status().json()
        assert (await admin.get("conversations/" + turn["conversation_id"])).json() == []
        assert (await admin.post("conversations/messages", json=turn)).status_code == 409
        assert (await player.post("conversations/messages", json=turn)).json() == response

        vid = (await player.post("videos/demo")).raise_for_status().json()["video_id"]
        from app.worker import CLAIM, process

        await process(pool, await pool.fetchrow(CLAIM))
        path = "videos/" + vid
        video = (await player.get(path)).raise_for_status().json()
        assert video["status"] == "done"
        assert (
            await player.get(path + "/media/play", headers={"Range": "bytes=0-63"})
        ).status_code == 206
        assert (await player.get(path + "/export")).status_code == 200
        assert (await player.get(path + "/versions")).json() == []
        assert (await admin.get("videos")).json() == []
        assert (await admin.get(path + "/media/play")).status_code == 404
        assert (await admin.get(path + "/export")).status_code == 404
        task = (
            (await player.post(path + "/tasks", json={"rule_id": "anti_air"})).raise_for_status().json()
        )
        assert (await admin.get("tasks")).json() == []
        assert (await admin.patch("tasks/" + task["id"], json={"reps": 2})).status_code == 404
        assert (await player.patch("tasks/" + task["id"], json={"reps": 1})).status_code == 200
        assert (
            await player.post(path + "/chat", json={"quick": True, "question": "怎么练？"})
        ).status_code == 200
        assert (await admin.get(path + "/chat")).json() == []
        # Upload the generated video through the ordinary file endpoint, without demo labels.
        from app.storage import ROOT

        uploaded = await player.post(
            "videos/upload",
            files={"file": ("match.mp4", (ROOT / vid / "original").read_bytes(), "video/mp4")},
        )
        uploaded_id = uploaded.raise_for_status().json()["video_id"]
        await process(pool, await pool.fetchrow(CLAIM))
        raw = (await player.get("videos/" + uploaded_id)).raise_for_status().json()
        assert raw["status"] == "done" and raw["report"]["highlights"] and raw["report"]["score"] is None
        question = {
            "position": 1,
            "conversation_id": str(uuid4()),
            "recording_id": uploaded_id,
            "question": "帮我复盘这局",
        }
        answer = (
            (await player.post("conversations/messages", json=question))
            .raise_for_status()
            .json()["answer"]
        )
        assert (
            answer["kind"] == "preview"
            and answer["clips"]
            and all(c["recording_id"] == uploaded_id for c in answer["clips"])
        )
        daily = {"position": 1, "conversation_id": str(uuid4()), "question": "今天有哪些问题？"}
        daily_answer = (
            (await player.post("conversations/messages", json=daily)).raise_for_status().json()["answer"]
        )
        assert {c["recording_id"] for c in daily_answer["clips"]} == {uploaded_id}
        daily["conversation_id"] = str(uuid4())
        assert (await admin.post("conversations/messages", json=daily)).json()["answer"]["clips"] == []
        print("Unlabeled upload, daily selection and clip isolation passed")
        print("Conversation isolation, demo playback, exports, training and coaching passed")

        admin_list = (await admin.get("auth/accounts")).raise_for_status().json()
        target = next(row for row in admin_list if row["role"] == "player")
        endpoint = "auth/accounts/" + target["id"]
        assert (await admin.patch(endpoint, json={"enabled": False})).status_code == 200
        assert (await player.get("tasks")).status_code == 401
        assert (await player.post("auth/login", json=creds)).status_code == 403
        assert (await admin.patch(endpoint, json={"enabled": True})).status_code == 200
        assert (await player.get("tasks")).status_code == 401
        assert (await player.post("auth/login", json=creds)).status_code == 200
        assert (await player.post("auth/logout")).status_code == 200
        assert (await player.get("tasks")).status_code == 401
        print("Disable, session revocation, re-enable, login and logout passed")


async def main():
    original = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    url = urlsplit(original)
    name = "roundlab_test_" + uuid4().hex
    conn = await asyncpg.connect(original)
    try:
        await conn.execute(f'CREATE DATABASE "{name}"')
        try:
            with tempfile.TemporaryDirectory() as root:
                os.environ["RECORDINGS"] = str(Path(root))
                os.environ["DATABASE_URL"] = urlunsplit(url._replace(path="/" + name))
                await scenario()
        finally:
            await conn.execute(f'DROP DATABASE "{name}"')
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
