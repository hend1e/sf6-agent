"""Provision a single-use owner code digest from the deployment console."""

import asyncio
import sys

from .storage import connect_pool


async def main():
    code_hash = bytes.fromhex(sys.stdin.readline().strip())
    if len(code_hash) != 32:
        raise SystemExit("Expected a SHA-256 digest")
    async with await connect_pool() as pool, pool.acquire() as conn, conn.transaction():
        await conn.execute("LOCK TABLE owner_setup IN EXCLUSIVE MODE")
        if await conn.fetchval("SELECT EXISTS(SELECT 1 FROM accounts WHERE role='admin')"):
            raise SystemExit("Administrator already active")
        await conn.execute(
            """INSERT INTO owner_setup(code_hash) VALUES($1)
            ON CONFLICT(singleton) DO UPDATE SET code_hash=EXCLUDED.code_hash""",
            code_hash,
        )
    print("Owner activation ready")


if __name__ == "__main__":
    asyncio.run(main())
