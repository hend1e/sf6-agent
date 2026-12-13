"""PostgreSQL queue with an expiring lease and a unique output path per attempt."""

import asyncio
import logging
import shutil
from contextlib import suppress

from .evidence import recording_report
from .media import extract_events, inspect_video, prepare_playback
from .storage import ROOT, connect_pool

logger = logging.getLogger(__name__)

CLAIM = """
WITH next_job AS (
    SELECT id FROM recordings WHERE status='queued' OR
        (status='processing' AND lease_until < now())
    ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1
)
UPDATE recordings SET status='processing', progress=5, attempt=attempt+1,
    lease_until=now()+interval '90 seconds', error=NULL
FROM next_job WHERE recordings.id=next_job.id RETURNING recordings.*
"""


async def renew(pool, job):
    while True:
        await asyncio.sleep(20)
        await pool.execute(
            """UPDATE recordings SET lease_until=now()+interval '90 seconds'
            WHERE id=$1 AND attempt=$2 AND status='processing'""",
            job["id"],
            job["attempt"],
        )


async def process(pool, job):
    directory = ROOT / str(job["id"])
    output = directory / str(job["attempt"])
    output.mkdir(exist_ok=True)
    source = directory / "original"
    key = (job["id"], job["attempt"])
    heartbeat = asyncio.create_task(renew(pool, job))
    try:
        meta = await asyncio.to_thread(inspect_video, source)
        await pool.execute(
            "UPDATE recordings SET progress=20,meta=$3 WHERE id=$1 AND attempt=$2", *key, meta
        )
        await asyncio.to_thread(prepare_playback, source, output / "play.mp4", meta)
        await pool.execute("UPDATE recordings SET progress=65 WHERE id=$1 AND attempt=$2", *key)
        events = await asyncio.to_thread(
            extract_events, output / "play.mp4", meta, output / "poster.jpg", job["side"]
        )
        if job["source"] == "demo":
            events = job["events"]
        async with pool.acquire() as conn, conn.transaction():
            if job["parent_task"]:
                # The source edit and the first completed retest must agree on the baseline.
                await conn.execute(
                    """SELECT r.id FROM recordings r JOIN training t ON t.recording_id=r.id
                    WHERE t.id=$1 FOR UPDATE OF r""",
                    job["parent_task"],
                )
                baseline = await conn.fetchval(
                    "SELECT baseline FROM training WHERE id=$1",
                    job["parent_task"],
                )
                if not baseline or not baseline["scored"]:
                    raise ValueError("原录像的训练基线已失效，请补回同类决策标记后重新解析。")
            status = await conn.execute(
                """UPDATE recordings SET status='done',progress=100,events=$3,
                report=$4,lease_until=NULL WHERE id=$1 AND attempt=$2 AND status='processing'""",
                *key,
                events,
                recording_report(events, meta),
            )
        if status == "UPDATE 0":
            shutil.rmtree(output, ignore_errors=True)
        else:
            # Only the committed attempt is served. Discard partial outputs from expired leases.
            for attempt in range(1, job["attempt"]):
                shutil.rmtree(directory / str(attempt), ignore_errors=True)
    except Exception as error:
        logger.exception("Processing failed for %s", job["id"])
        message = (
            str(error) if isinstance(error, ValueError) else "解析中断，请重试或换用 H.264 MP4 录像。"
        )
        failed = await pool.execute(
            """UPDATE recordings SET status='failed',error=$3,lease_until=NULL
                          WHERE id=$1 AND attempt=$2 AND status='processing'""",
            *key,
            message[:300],
        )
        if failed == "UPDATE 1":
            shutil.rmtree(output, ignore_errors=True)
    finally:
        heartbeat.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat


async def main():
    pool = await connect_pool()
    async with pool:
        while True:
            job = await pool.fetchrow(CLAIM)
            if job:
                await process(pool, job)
            else:
                await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
