"""Turn a stored ``ExtensionPackage`` into a runtime ``Extension``.

The package's declarative manifest gives us the tool/command schemas and seeds; the
handlers are thin closures that run the package's compiled JS in the sandbox. The
result is an ordinary ``Extension``, so it merges into the same catalog the built-in
Python extensions use and flows through the unchanged pipeline.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlalchemy import select

from olisar import sandbox
from olisar.db.models import KBSource, KBSourceType, KBStatus
from olisar.extensions import manifest_types, tool_names
from olisar.extensions.base import Extension, ExtensionTool
from olisar.lazy import lazy
from olisar.memory.facts import upsert_facts

if TYPE_CHECKING:
    from google.genai import types
    from sqlalchemy.ext.asyncio import AsyncSession

    from olisar.db.models import ExtensionPackage
else:
    types = lazy("google.genai.types")

log = logging.getLogger("olisar.extensions.sdk_loader")

_JSON_TYPES = frozenset({"string", "number", "integer", "boolean", "array", "object"})


def schema_from_jsonschema(js: dict | None) -> types.Schema:
    """Convert a JSON-schema fragment (as authored in the SDK) into a Gemini
    ``types.Schema``. Mirrors the ``_str``/``_obj`` helpers used by the core tools."""
    js = js or {}
    name = str(js.get("type", "object")).lower()
    t = types.Type[name.upper()] if name in _JSON_TYPES else types.Type.OBJECT
    kwargs: dict = {"type": t}
    if js.get("description"):
        kwargs["description"] = str(js["description"])
    if t == types.Type.OBJECT:
        props = js.get("properties") or {}
        kwargs["properties"] = {k: schema_from_jsonschema(v) for k, v in props.items()}
        if js.get("required"):
            kwargs["required"] = [str(x) for x in js["required"]]
    if t == types.Type.ARRAY and js.get("items"):
        kwargs["items"] = schema_from_jsonschema(js["items"])
    if js.get("enum"):
        kwargs["enum"] = [str(x) for x in js["enum"]]
    return types.Schema(**kwargs)


def _make_tool_handler(key: str, compiled_js: str, perms: list[str], tool_name: str, trusted: bool):
    async def handler(args: dict, ctx) -> str:
        return await sandbox.run_tool(
            ext_key=key, compiled_js=compiled_js, permissions=perms,
            tool_name=tool_name, args=args, ctx=ctx, trusted=trusted,
        )
    return handler


async def _apply_seeds(session: "AsyncSession", guild_id: int, seeds: dict) -> None:
    """Apply the manifest's declarative seeds idempotently (so no-code extensions can
    seed too). Mirrors star_citizen._seed_kb."""
    for src in seeds.get("kbSources") or seeds.get("kb_sources") or []:
        uri = str(src.get("uri") or "").strip()
        if not uri:
            continue
        existing = await session.scalar(
            select(KBSource).where(KBSource.guild_id == guild_id, KBSource.uri == uri)
        )
        if existing is not None:
            continue
        kind = str(src.get("type") or "url").lower()
        session.add(KBSource(
            guild_id=guild_id,
            type=KBSourceType.website if kind == "website" else KBSourceType.url,
            uri=uri, title=str(src.get("title") or uri)[:200], status=KBStatus.pending,
        ))
    glossary = seeds.get("glossary") or []
    if glossary:
        await upsert_facts(
            session, guild_id=guild_id, channel_id=None,
            items=[{"subject": g.get("subject"), "fact": g.get("fact")} for g in glossary],
        )


def _make_on_enable(key: str, compiled_js: str, perms: list[str], seeds: dict, has_js: bool, trusted: bool):
    async def on_enable(session: "AsyncSession", guild_id: int) -> None:
        await _apply_seeds(session, guild_id, seeds)
        if has_js:
            await sandbox.run_on_enable(
                ext_key=key, compiled_js=compiled_js, permissions=perms,
                session=session, guild_id=guild_id, trusted=trusted,
            )
    return on_enable


def _tools(pkg: "ExtensionPackage", manifest: dict, perms: list[str], trusted: bool) -> tuple:
    """The package's tools. One stored before manifests were checked may be malformed;
    that tool is left out (manifest_types.report_stored says so) rather than the whole
    extension, which the operator still has to see to turn off or delete."""
    out = []
    for t in manifest_types.objects_in(manifest.get("tools")):
        name = t.get("name")
        # A tool under a core tool's name never loads (see tool_names).
        if not isinstance(name, str) or not name or not tool_names.usable(pkg.key, name):
            continue
        try:
            declaration = types.FunctionDeclaration(
                name=name, description=manifest_types.text(t.get("description")),
                parameters=schema_from_jsonschema(t.get("parameters")),
            )
        except Exception:  # noqa: BLE001 - parameters that aren't a JSON schema
            continue
        out.append(ExtensionTool(
            declaration=declaration,
            handler=_make_tool_handler(pkg.key, pkg.compiled_js, perms, name, trusted),
        ))
    return tuple(out)


def build_extension(pkg: "ExtensionPackage") -> Extension:
    """Build a runtime Extension from a stored package (no JS runs here — just
    closures + schema conversion)."""
    manifest_types.report_stored(pkg.key, pkg.manifest)
    manifest = pkg.manifest if isinstance(pkg.manifest, dict) else {}
    perms = list(pkg.permissions or [])
    # First-party (built-in / locally-authored) extensions are trusted with host secrets;
    # imported/marketplace ones are not (see capabilities._secret).
    trusted = (getattr(pkg, "origin", None) or "local") == "local"
    seeds = manifest.get("seeds") if isinstance(manifest.get("seeds"), dict) else {}
    has_js = bool(manifest.get("has_on_enable"))
    needs_enable = has_js or bool(seeds.get("kbSources") or seeds.get("kb_sources") or seeds.get("glossary"))
    note = manifest.get("system_note")
    return Extension(
        key=pkg.key,
        name=manifest_types.text(pkg.name) or manifest_types.text(manifest.get("name")) or pkg.key,
        description=manifest_types.text(pkg.description) or manifest_types.text(manifest.get("description")),
        category=manifest_types.text(pkg.category) or manifest_types.text(manifest.get("category")) or "General",
        # Only the operator's own code may switch itself on in every server. Someone else's
        # starts off until a server's admin turns it on, whatever its manifest asks.
        default_enabled=trusted and bool(manifest.get("default_enabled")),
        tools=_tools(pkg, manifest, perms, trusted),
        # Folded into the system prompt, so only ever text the extension actually wrote.
        system_note=note if isinstance(note, str) else "",
        on_enable=_make_on_enable(pkg.key, pkg.compiled_js, perms, seeds, has_js, trusted) if needs_enable else None,
    )
