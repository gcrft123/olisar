"""New test databases, made by copying one that the real schema code built.

Building the schema takes far longer than most tests, and nearly every database test starts
with an empty one. The first test in a process builds it the way the bot does. Later tests
get the same bytes, and nothing is kept between processes, so a schema change always shows up.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine

from olisar.config import settings
from olisar.db import engine as db_engine
from olisar.db.models import Base

_built: dict[tuple[str, int], bytes] = {}


def _keep(key: tuple[str, int], path: Path) -> None:
    """Remember the closed database at ``path``, unless part of it is still in its -wal file."""
    if not Path(f"{path}-wal").exists():
        _built[key] = path.read_bytes()


async def create_schema() -> None:
    """``scripts.init_db.create_schema`` for this process's database. One that already exists
    goes through the real thing, as it does when the bot starts."""
    from scripts import init_db

    path = Path(db_engine.current_db_path())
    key = ("bot", settings.embed_dim)
    if path.exists():
        await init_db.create_schema()
    elif key in _built:
        path.write_bytes(_built[key])
    else:
        await init_db.create_schema()
        await db_engine.reset_engine(str(path))
        _keep(key, path)


async def create_tables(engine: AsyncEngine) -> None:
    """``Base.metadata.create_all`` for ``engine``. Only a database file that doesn't exist yet
    is copied; any other kind is built."""
    name = engine.url.database
    path = Path(name or "")
    new = name not in (None, "", ":memory:") and not path.exists()
    key = ("tables", len(Base.metadata.tables))
    if new and key in _built:
        path.write_bytes(_built[key])
        return
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    if new:
        await engine.dispose()
        _keep(key, path)
