"""Create the database schema and seed default config for the target guild.

Run with:  uv run python -m scripts.init_db

Idempotent: safe to run repeatedly. We use direct ``create_all`` + vec0 DDL
rather than Alembic migrations during early development, while the schema is
still churning. Alembic gets wired in once the schema settles (Phase 8).
"""

from __future__ import annotations

import asyncio
import json
import os

from olisar.config import settings
from olisar.db.engine import current_db_path, get_engine, session_scope
from olisar.db.models import (
    Base,
)
from olisar.guild_setup import ensure_guild_defaults
from olisar.memory.vectors import (
    create_fts_tables,
    create_vector_tables,
    partition_vector_tables,
    sync_message_codes,
)


def _default_literal(column) -> str:
    default = column.default
    value = None
    if default is not None and getattr(default, "is_scalar", False):
        value = default.arg
    elif default is not None and getattr(default, "is_callable", False):
        # e.g. default=list / dict / lambda: [...] — evaluate to seed the literal.
        for call in (lambda: default.arg(), lambda: default.arg(None)):
            try:
                value = call()
                break
            except Exception:
                value = None
    coltype = str(column.type).upper()
    if coltype.startswith("JSON"):
        # JSON columns need a *valid-JSON* default — '' would break json.loads on
        # every load (the cause of the role-list migration bug).
        try:
            return "'" + json.dumps(value).replace("'", "''") + "'"
        except (TypeError, ValueError):
            return "'null'"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return "0" if coltype.startswith(("INT", "FLOAT", "NUM", "BOOL")) else "''"


def _existing_columns(sync_conn) -> dict[str, set[str]]:
    """Every table's column names, read in one query. SQLAlchemy's inspector asks table by
    table and parses the DDL of each, which was most of the cost of a start with nothing to
    migrate."""
    tables: dict[str, set[str]] = {}
    for table, column in sync_conn.exec_driver_sql(
        "SELECT m.name, c.name FROM sqlite_master m JOIN pragma_table_info(m.name) c "
        "WHERE m.type = 'table' AND m.sql NOT LIKE 'CREATE VIRTUAL%'"
    ):
        tables.setdefault(table, set()).add(column)
    return tables


def _add_missing_columns(sync_conn) -> None:
    """Lightweight migration: ALTER TABLE ADD COLUMN for any model column not yet
    present (SQLite supports ADD COLUMN). Evolves the schema across phases without
    dropping data — Alembic gets adopted once the schema settles (Phase 8)."""
    tables = _existing_columns(sync_conn)
    for table in Base.metadata.sorted_tables:
        existing = tables.get(table.name)
        if existing is None:
            continue
        for column in table.columns:
            if column.name in existing:
                continue
            coltype = column.type.compile(dialect=sync_conn.dialect)
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {coltype}'
            if not column.nullable:
                ddl += f" DEFAULT {_default_literal(column)}"
            sync_conn.exec_driver_sql(ddl)
            print(f"  + migrated: added column {table.name}.{column.name}")


# Indexes the models no longer declare because a newer one covers them. Nothing else
# removes an index from a database that already has it.
_SUPERSEDED_INDEXES = (
    "ix_message_channel_id",  # channel_id leads ix_message_channel_created
    "ix_message_author_id",  # author_id leads ix_message_author_guild
    "ix_message_embedded",  # ix_message_unembedded, and so on: only the rows still to do
    "ix_message_summarized",
    "ix_message_fact_mined",
    "ix_search_message_channel_id",  # ix_search_message_channel_history
    "ix_search_message_guild_id",  # guild_id leads ix_search_message_guild_channel
    "ix_search_message_author_id",  # author_id leads ix_search_message_author_guild
    "ix_search_message_created_at",
    "ix_user_profile_guild_id",  # ix_user_profile_impression_due
)


def _add_missing_indexes(sync_conn) -> None:
    """create_all builds a table's indexes only when it creates the table, so an index
    added to an existing table's model is created here (CREATE INDEX IF NOT EXISTS),
    and the ones it replaced are dropped."""
    from sqlalchemy.schema import CreateIndex

    names: dict[str, set[str]] = {}  # each table's index names
    for kind, name, table in sync_conn.exec_driver_sql(
        "SELECT type, name, tbl_name FROM sqlite_master WHERE type IN ('table', 'index')"
    ):
        names.setdefault(table, set())
        if kind == "index":
            names[table].add(name)
    for table in Base.metadata.sorted_tables:
        existing = names.get(table.name)
        if existing is None:
            continue
        for index in table.indexes:
            if index.name in existing:
                continue
            sync_conn.execute(CreateIndex(index, if_not_exists=True))
            print(f"  + migrated: added index {index.name}")
    for name in _SUPERSEDED_INDEXES:
        sync_conn.exec_driver_sql(f'DROP INDEX IF EXISTS "{name}"')


def _mark_bot_rows_mined(sync_conn) -> None:
    """Bot messages are stored as already glossary-mined (the miner reads only people);
    rows stored before that sat unmined for good. Mark them the same. Once done, this only
    touches the few unmined rows left, through the fact_mined index."""
    sync_conn.exec_driver_sql(
        "UPDATE message SET fact_mined = 1 WHERE fact_mined = 0 AND author_is_bot = 1"
    )


def _drop_repk_tables(sync_conn) -> None:
    """SQLite can't ALTER a primary key, so a table whose PK changed must be dropped
    and recreated by create_all. extension_state went global -> per-guild
    (key) -> (guild_id, key); dropping it just resets which extensions are on."""
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(sync_conn)
    if inspector.has_table("extension_state"):
        cols = {c["name"] for c in inspector.get_columns("extension_state")}
        if "guild_id" not in cols:
            sync_conn.exec_driver_sql("DROP TABLE extension_state")
            print("  + migrated: recreated extension_state with a per-guild key")


async def create_schema() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(_drop_repk_tables)
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_missing_columns)
        await conn.run_sync(_add_missing_indexes)
        await conn.run_sync(_mark_bot_rows_mined)
        await create_vector_tables(conn, settings.embed_dim)
        await create_fts_tables(conn)
    # Vector tables from before they were partitioned by guild are rebuilt in committed
    # batches, which can't happen inside the transaction above.
    await asyncio.to_thread(partition_vector_tables, current_db_path())
    await asyncio.to_thread(sync_message_codes, current_db_path())


async def migrate_model_default() -> int:
    """Move guilds off defaults that are gone: the old auto-updating default onto the
    pinned model, and any model that left the chain onto its replacement.

    ``default_model`` used to default to ``gemini-flash-latest``, so every install
    carries that value whether or not anyone chose it — pinning the column default
    alone would leave existing guilds on the alias forever, which is precisely where
    the problem was. Only rows *equal to the old default* move: anyone who picked a
    different model (including the alias, deliberately, after this ships) keeps it.

    A retired model (``models.RETIRED``) moves whoever is on it: Google is turning it off,
    so keeping it would leave the server's chain starting on a model that's going away.

    Idempotent; returns how many rows changed so the caller can log it.
    """
    from sqlalchemy import update

    from olisar.db.models import GuildConfig
    from olisar.gemini.models import DEFAULT_CHAT_MODEL, LEGACY_DEFAULT_CHAT_MODEL, RETIRED

    moves = {LEGACY_DEFAULT_CHAT_MODEL: DEFAULT_CHAT_MODEL, **RETIRED}
    changed = 0
    async with session_scope() as session:
        for old, new in moves.items():
            result = await session.execute(
                update(GuildConfig)
                .where(GuildConfig.default_model == old)
                .values(default_model=new)
            )
            changed += int(result.rowcount or 0)
    return changed


async def migrate_to_auto() -> int:
    """Move servers still on the seeded default model to Automatic (``AUTO``), once.

    Before model routing, ``default_model`` was seeded with DEFAULT_CHAT_MODEL, so nearly
    every server carries it without anyone having chosen it. Automatic replies exactly as
    that model does while routing is off, which it is by default on a free key, so this
    changes nothing there; with billing on it's what lets routing start. A server pinned to
    any other model keeps it.

    Runs once, marked by ``AppConfig.routing_migrated``: an operator who picks
    DEFAULT_CHAT_MODEL deliberately afterwards keeps it, which re-running on every start
    would undo. Returns how many rows moved.
    """
    from sqlalchemy import update

    from olisar.db.models import AppConfig, GuildConfig
    from olisar.gemini.models import AUTO, DEFAULT_CHAT_MODEL

    async with session_scope() as session:
        row = await session.get(AppConfig, 1)
        if row is not None and row.routing_migrated:
            return 0
        if row is None:
            row = AppConfig(id=1)
            session.add(row)
        row.routing_migrated = True
        # Automatic starts on GEMINI_CHAT_MODEL. Where that's been set to something else,
        # the stored default was what replies started on, so moving it would change them.
        if settings.gemini_chat_model != DEFAULT_CHAT_MODEL:
            return 0
        result = await session.execute(
            update(GuildConfig)
            .where(GuildConfig.default_model == DEFAULT_CHAT_MODEL)
            .values(default_model=AUTO)
        )
        return int(result.rowcount or 0)


async def seed_defaults() -> None:
    guild_id = settings.target_guild_id
    if not guild_id:
        print("⚠  TARGET_GUILD_ID is unset; the bot seeds each guild it joins on startup.")
        return
    # Runs before the bot has connected, so it can't know what the bot is called: the
    # persona starts as Olisar, and the bot's first visit renames it if nobody has edited
    # it by then (olisar/guild_setup.py).
    async with session_scope() as session:
        await ensure_guild_defaults(session, guild_id)
    print(f"✓ seeded defaults for guild {guild_id}")


async def seed_builtins() -> None:
    """Seed/refresh the built-in SDK extensions (dice/calculator/concise/welcome)."""
    from olisar.extensions.sdk_builtins import seed

    async with session_scope() as session:
        await seed(session)
    print("✓ seeded built-in extensions")


async def main() -> None:
    os.makedirs(os.path.dirname(settings.database_path) or ".", exist_ok=True)
    await create_schema()
    print(f"✓ schema ready at {settings.database_path}")
    await seed_defaults()
    await seed_builtins()
    await get_engine().dispose()
    print("✓ done")


if __name__ == "__main__":
    asyncio.run(main())
