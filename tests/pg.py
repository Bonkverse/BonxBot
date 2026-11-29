"""Shared setup for tests that use real Postgres.

Needs TEST_DATABASE_URL pointing at a database these tests may wipe; skipped
otherwise. Each test starts from an empty schema.
"""

import asyncio
import os

import asyncpg
import pytest

import db.pool

URL = os.getenv("TEST_DATABASE_URL")

TULIP, OTHER = 1009876543210987654, 222222222222222222


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)  # applies in each test module that imports it
def fresh_db():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def setup():
        conn = await asyncpg.connect(URL)
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        await conn.close()
        db.pool.db_pool = await asyncpg.create_pool(URL)

    loop.run_until_complete(setup())
    yield
    loop.run_until_complete(db.pool.db_pool.close())
    loop.close()


async def _sql(query, *args):
    async with db.pool.db_pool.acquire() as conn:
        return await conn.fetch(query, *args)
