"""The shortcuts that make extensions fast don't change what an extension or its user gets.

Run:  uv run python -m unittest tests.test_extension_speed -v

Each shortcut skips work that used to be repeated, so each has a way to go wrong: a context
made ahead of time could carry something between runs, the trimmed TypeScript compiler could
lack a part some source needs, a kept connection could outlive its run, and a cached catalog
could miss a change.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import quickjs
from aiohttp import web
from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.routers import marketplace
from bot.cogs import sdk_events
from olisar import netguard
from olisar.db.models import Base, ExtensionPackage, ExtensionState
from olisar.extensions import sdk_loader, user_registry
from olisar.sandbox import capabilities, engine, runner, transpile

REPO = Path(__file__).resolve().parents[1]
GUILD = 7


def _tool(body: str) -> str:
    return (
        "defineExtension({id:'x',tools:[{name:'t',parameters:{type:'object',properties:{}},"
        "handler: async function(args, ctx){ " + body + " }}]});"
    )


def _invoke(js: str, perform=lambda *a: None):
    return engine.invoke(js, "tool", "t", {"args": {}, "ctx": {}}, perform)


class ContextTests(unittest.TestCase):
    def test_nothing_a_run_leaves_behind_reaches_the_next(self) -> None:
        host = engine._Host()
        self.addCleanup(host.kill)
        with patch.object(engine, "_idle", [host]):
            _invoke(
                "globalThis.leak = 1; Array.prototype.leak = 2; host.leak = 3;"
                + _tool("host.log('never settled'); return 1;")
            )
            seen = _invoke(_tool(
                "return [typeof leak, typeof [].leak, typeof host.leak, __OUTBOX.length, __QUEUED];"
            ))
            self.assertEqual(engine._idle, [host])  # both ran in the one process
        self.assertEqual(seen, ["undefined", "undefined", "undefined", 0, 0])

    def test_a_failed_run_leaves_the_host_usable(self) -> None:
        with self.assertRaisesRegex(engine.SandboxError, "nope"):
            _invoke(_tool("throw new Error('nope');"))
        self.assertEqual(_invoke(_tool("return 2;")), 2)

    def test_the_memory_limit_covers_a_context_made_ahead_of_time(self) -> None:
        with self.assertRaises(engine.SandboxError):
            engine.invoke(
                _tool("var a = []; for (;;) a.push(new Array(10000).fill(1));"),
                "tool", "t", {}, lambda *a: None, memory_bytes=8 << 20,
            )

    def test_host_results_arrive_intact(self) -> None:
        for value in (None, 0, "", "é \u2028 😀 \ud800 \"quoted\" \\ ", {"a": [1, {"b": None}]}, "x" * 3_000_000):
            with self.subTest(value=str(value)[:20].encode("ascii", "replace")):
                js = _tool("var v = await host.kv.get('k'); return JSON.stringify(v);")
                self.assertEqual(json.loads(_invoke(js, lambda *a: value)), value)

    def test_a_host_error_with_a_lone_surrogate_can_be_caught(self) -> None:
        def fail(*_a):
            raise RuntimeError("bad \ud800 name")

        js = _tool("try { await host.log('x'); } catch (e) { return e.message.length; }")
        self.assertEqual(_invoke(js, fail), len("bad \ud800 name"))

    def test_a_getter_that_never_returns_is_held_to_the_cpu_limit(self) -> None:
        for name in ("__DONE", "__QUEUED", "__ERROR", "__RESULT", "__state", "__settle"):
            with self.subTest(name=name):
                host = engine._Host()
                self.addCleanup(host.kill)
                host.send({
                    "op": "invoke", "kind": "tool", "name": "t", "payload": {}, "cpu": 0.3,
                    "memory": 64 << 20, "js": _tool(
                        f"Object.defineProperty(globalThis, '{name}', {{ get() {{ for (;;) {{}} }} }});"
                        "await host.log('x'); return 1;"
                    ),
                })
                reply = host.receive(60)
                if isinstance(reply, dict) and reply.get("op") == "calls":
                    host.send({"op": "settle", "results": [[c["id"], True, "null"] for c in reply["calls"]]})
                    reply = host.receive(60)
                # The host stopped it, rather than being killed from outside or left running.
                self.assertIn(reply["op"], ("done", "error"))
                self.assertTrue(host.alive())

    def test_a_call_nobody_awaits_is_still_made(self) -> None:
        calls: list = []
        _invoke(_tool("host.log('a'); await null; host.log('b'); return 1;"), lambda *a: calls.append(a[2]))
        self.assertEqual(calls, [["a"], ["b"]])


class WaitingCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_people_with_a_modal_open_dont_hold_up_a_tool(self) -> None:
        answered = asyncio.Event()
        opened: list[int] = []

        class Bridge:
            it = None

            async def modal(self, spec):
                opened.append(1)
                await answered.wait()
                return {}

        command = (
            "defineExtension({id:'c',commands:[{name:'c',"
            "handler: async function(i){ await i.modal({title:'t'}); }}]});"
        )
        waiting = [
            asyncio.create_task(runner.run_command(
                ext_key="c", compiled_js=command, permissions=["discord.modal"], command_name="c",
                interaction_data={}, guild_id=1, session=None, discord=Bridge(),
            ))
            for _ in range(6)
        ]
        try:
            async with asyncio.timeout(60):
                while len(opened) < len(waiting):
                    await asyncio.sleep(0.01)
                ctx = SimpleNamespace(
                    cfg_guild=1, channel_id=2, user_id=3, display_name="u", session=None,
                    actions=None, is_dm=False, readable=lambda: None,
                )
                out = await runner.run_tool(
                    ext_key="x", compiled_js=_tool("return 'ok';"), permissions=[],
                    tool_name="t", args={}, ctx=ctx,
                )
            self.assertEqual(out, "ok")
            self.assertFalse(any(t.done() for t in waiting))
        finally:
            answered.set()
            await asyncio.gather(*waiting)


# Syntax that takes the compiler through its transforms, checker and emitter.
_TYPESCRIPT = r"""
import type { Thing } from "./thing";
enum Color { Red, Green = 5, Blue = Green * 2, Name = "n" }
const enum Flag { A = 1 << 0, B = 1 << 1, AB = A | B }
declare const outside: number;
namespace Geometry { export const unit = 1; export namespace Inner { export function area(r: number) { return unit * r; } } }
interface Shape<T extends object = {}> { readonly kind: string; data?: T }
type Keys<T> = { [K in keyof T as `get${string & K}`]?: T[K] extends infer U ? U : never };
abstract class Base<T> { protected abstract run(): T; constructor(public name: string, private readonly n = 1) {} }
class Impl extends Base<number> implements Shape {
  static #count = 0; #secret: string = "s"; declare ghost: string; kind = "impl" as const;
  static { Impl.#count++; }
  get secret(): string { return this.#secret; } set secret(v) { this.#secret = v; }
  accessor level = 3;
  protected run(this: Impl): number { return Impl.#count + (this as any).n!; }
  has(o: object) { return #secret in o; }
}
function logged(value: any, ctx: ClassMethodDecoratorContext) { return value; }
class Decorated { @logged method<T,>(x: T): T { return x; } }
function over(a: string): string; function over(a: number): number; function over(a: any) { return a; }
let maybe: Impl | null = null; maybe ??= new Impl("x"); maybe &&= maybe; let count = maybe?.run?.() ?? 0;
const big = 10n ** 3n, sep = 1_000_000, re = /(?<year>\d{4})/u, tpl = `a${count}b${`${sep}`}`;
const { a: renamed = 1, ...others } = { a: undefined, b: 2 } satisfies Record<string, unknown>;
async function* stream(): AsyncGenerator<number> { for await (const x of [1, 2]) yield x; }
try { over(<string>"x"); } catch { /* unbound */ } finally { label: for (;;) break label; }
export {};
/** Kept: comments and unicode — é 😀 */
defineExtension({ id: "x", tools: [{ name: "t", handler: async (args: { q: string }): Promise<string> => Color[Color.Red] + Flag.AB + Geometry.Inner.area(2) }] });
"""


class CompilerTests(unittest.TestCase):
    def test_the_trimmed_compiler_gives_what_the_whole_one_does(self) -> None:
        sources = {p.name: p.read_text(encoding="utf-8") for p in (
            *(REPO / "marketplace-extensions").glob("*.js"),
            *(REPO / "olisar" / "extensions" / "sdk_builtins").glob("*.js"),
        )}
        sources |= {
            "typescript": _TYPESCRIPT, "empty": "", "bom": "\ufeffvar a: number = 1;",
            "module": "import x from 'y'; export const z: number = x; export default class {}",
            "broken": "const x: = ;\nfunction (", "unclosed": "defineExtension({ id: 'x'",
        }
        whole: dict[str, str] = {}

        def compile_all() -> None:
            ctx = quickjs.Context()
            ctx.set_max_stack_size(16 * 1024 * 1024)
            ctx.eval(transpile._TS_PATH.read_text(encoding="utf-8"))
            for name, source in sources.items():
                ctx.eval("globalThis.__TS_IN = " + json.dumps(source) + ";")
                whole[name] = json.loads(ctx.eval(transpile._TRANSFORM))

        previous = threading.stack_size(transpile._THREAD_STACK_BYTES)
        try:
            thread = threading.Thread(target=compile_all)
            thread.start()
        finally:
            threading.stack_size(previous)
        thread.join()
        self.assertEqual(set(whole), set(sources))
        for name, source in sources.items():
            with self.subTest(source=name):
                if whole[name]["errors"]:
                    with self.assertRaises(transpile.TranspileError) as caught:
                        transpile.transpile_sync(source)
                    self.assertEqual(str(caught.exception), "; ".join(whole[name]["errors"]))
                else:
                    self.assertEqual(transpile.transpile_sync(source), whole[name]["code"])
        self.assertTrue(whole["broken"]["errors"])
        self.assertFalse(whole["typescript"]["errors"])


class FetchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.connections: set = set()

        async def answer(request: web.Request) -> web.Response:
            self.connections.add(request.transport)
            resp = web.json_response({"cookie": request.headers.get("cookie", "")})
            resp.set_cookie("seen", "1")
            return resp

        app = web.Application()
        app.router.add_get("/{tail:.*}", answer)
        self.server = web.AppRunner(app)
        await self.server.setup()
        self.addAsyncCleanup(self.server.cleanup)
        site = web.TCPSite(self.server, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self.inv = capabilities.Invocation(ext_key="x", permissions={"fetch"}, guild_id=1)

    async def fetch(self) -> dict:
        return await capabilities.dispatch(
            self.inv, "fetch", "request", [f"http://public.test:{self.port}/", {}],
        )

    async def test_a_run_reuses_its_connection_and_closes_it(self) -> None:
        lookups: list[str] = []

        async def resolve(host: str) -> str:
            lookups.append(host)
            return "127.0.0.1"

        with patch.object(netguard, "resolve_public", resolve):
            bodies = [json.loads((await self.fetch())["body"]) for _ in range(3)]
        self.assertEqual(len(self.connections), 1)
        self.assertEqual(lookups, ["public.test"] * 3)  # still vetted every time
        self.assertEqual(bodies, [{"cookie": ""}] * 3)  # no cookie carries between calls
        await self.inv.aclose()
        self.assertEqual(self.inv.transports, {})
        async with asyncio.timeout(10):
            while not next(iter(self.connections)).is_closing():
                await asyncio.sleep(0.01)

    async def test_a_name_that_turns_private_is_refused_despite_an_open_connection(self) -> None:
        async def public(host: str) -> str:
            return "127.0.0.1"

        async def private(host: str) -> str:
            raise netguard.NonPublicHost(host)

        with patch.object(netguard, "resolve_public", public):
            await self.fetch()
        with patch.object(netguard, "resolve_public", private):
            with self.assertRaisesRegex(ValueError, "isn't allowed"):
                await self.fetch()
        await self.inv.aclose()

    async def test_the_runner_closes_connections_when_a_run_fails(self) -> None:
        async def resolve(host: str) -> str:
            return "127.0.0.1"

        js = _tool(f"await host.fetch('http://public.test:{self.port}/'); throw new Error('after');")
        with patch.object(netguard, "resolve_public", resolve):
            with self.assertRaisesRegex(engine.SandboxError, "after"):
                await runner._invoke(self.inv, js, "tool", "t", {})
        self.assertEqual(len(self.connections), 1)
        await self.closed()

    async def test_connections_close_when_the_caller_is_cancelled_mid_run(self) -> None:
        second, go = asyncio.Event(), asyncio.Event()
        lookups: list[str] = []

        async def resolve(host: str) -> str:
            lookups.append(host)
            if len(lookups) == 2:
                second.set()
                await go.wait()
            return "127.0.0.1"

        url = f"http://public.test:{self.port}/"
        js = _tool(f"await host.fetch('{url}'); await host.fetch('{url}'); await host.fetch('{url}');")
        with patch.object(netguard, "resolve_public", resolve):
            task = asyncio.create_task(runner._invoke(self.inv, js, "tool", "t", {}))
            await asyncio.wait_for(second.wait(), 60)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            go.set()
            async with asyncio.timeout(60):
                while len(lookups) < 3:  # the run carries on without its caller
                    await asyncio.sleep(0.01)
            await self.closed()
        self.assertEqual(len(self.connections), 1)

    async def closed(self) -> None:
        async with asyncio.timeout(60):
            while self.inv.transports or not all(c.is_closing() for c in self.connections):
                await asyncio.sleep(0.01)


def _pkg(key: str, **kw) -> ExtensionPackage:
    manifest = {
        "id": key, "tools": [{"name": f"{key}_tool", "description": "v1"}],
        "event_handlers": kw.pop("events", []),
    }
    return ExtensionPackage(**{
        "key": key, "name": key, "kind": "user", "origin": "local", "manifest": manifest,
        "compiled_js": f"// {key}", "permissions": ["kv"], **kw,
    })


class _DB(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = create_async_engine(f"sqlite+aiosqlite:///{Path(tmp.name) / 't.db'}")
        self.addAsyncCleanup(db.dispose)
        async with db.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(db, expire_on_commit=False)

        @contextlib.asynccontextmanager
        async def scope():
            async with sessions() as session:
                yield session
                await session.commit()

        self.scope = scope
        user_registry.invalidate()
        self.addCleanup(user_registry.invalidate)


class CatalogTests(_DB):
    async def load(self) -> dict:
        with patch.object(user_registry, "_CACHE_TTL", 0):  # as if the TTL were up
            async with self.scope() as s:
                return await user_registry.load(s)

    async def test_only_what_changed_is_built_again(self) -> None:
        async with self.scope() as s:
            s.add_all([_pkg("a"), _pkg("b"), _pkg("c"), _pkg("d")])
        first = await self.load()
        self.assertEqual(list(first), ["a", "b", "c", "d"])
        async with self.scope() as s:
            row = await s.get(ExtensionPackage, "b")
            row.manifest = {**row.manifest, "tools": [{"name": "b_tool", "description": "v2"}]}
            await s.execute(update(ExtensionPackage).where(ExtensionPackage.key == "c").values(origin="imported"))
            await s.execute(delete(ExtensionPackage).where(ExtensionPackage.key == "d"))
        second = await self.load()
        self.assertEqual(list(second), ["a", "b", "c"])
        self.assertIs(second["a"], first["a"])
        self.assertEqual(second["b"].tools[0].declaration.description, "v2")
        self.assertIsNot(second["c"], first["c"])

    async def test_one_that_stops_building_is_dropped_and_comes_back(self) -> None:
        async with self.scope() as s:
            s.add_all([_pkg("a"), _pkg("b")])
        await self.load()
        real = sdk_loader.build_extension

        def build(pkg):
            if pkg.key == "b":
                raise ValueError("broken")
            return real(pkg)

        async with self.scope() as s:
            (await s.get(ExtensionPackage, "b")).version = "2.0.0"
        with patch.object(sdk_loader, "build_extension", build), self.assertLogs(user_registry.log):
            self.assertEqual(list(await self.load()), ["a"])
        self.assertEqual(list(await self.load()), ["a", "b"])


class EventTargetTests(_DB):
    async def test_an_event_reaches_only_enabled_first_party_handlers(self) -> None:
        async with self.scope() as s:
            s.add_all([
                _pkg("on", events=["memberJoin"]), _pkg("off", events=["memberJoin"]),
                _pkg("quiet"), _pkg("theirs", events=["memberJoin"], origin="imported"),
                _pkg("also", events=["memberJoin"]),
            ])
            s.add_all([
                ExtensionState(guild_id=GUILD, key=k, enabled=True) for k in ("on", "quiet", "theirs", "also")
            ])
        with patch.object(sdk_events, "session_scope", self.scope):
            self.assertEqual(await sdk_events._targets_for(GUILD, "memberJoin"), [
                ("on", "// on", ["kv"]), ("also", "// also", ["kv"]),
            ])
            self.assertEqual(await sdk_events._targets_for(GUILD, "memberLeave"), [])
            self.assertEqual(await sdk_events._targets_for(GUILD + 1, "memberJoin"), [])


class RegistryLookupTests(_DB):
    async def test_installed_asks_about_several_at_once_and_keeps_answers_apart(self) -> None:
        def ref(name: str) -> str:
            return json.dumps({"namespace": "ns", "name": name, "version": "1.0.0"})

        async with self.scope() as s:
            s.add_all([
                _pkg(k, origin="marketplace", marketplace_ref=ref(k), version="1.0.0")
                for k in ("current", "newer", "gone", "unreachable", "broken")
            ])
        together = asyncio.Event()
        asked: list[str] = []

        async def get(path: str, *_a, **_kw) -> httpx.Response:
            name = path.rsplit("/", 1)[-1]
            asked.append(name)
            if len(asked) == 5:
                together.set()
            async with asyncio.timeout(10):  # never set if they go one at a time
                await together.wait()
            if name == "unreachable":
                raise HTTPException(status_code=502, detail="down")
            if name in ("gone", "broken"):
                return httpx.Response(404 if name == "gone" else 500)
            return httpx.Response(200, json={"version": "2.0.0" if name == "newer" else "1.0.0"})

        admin = SimpleNamespace(is_allowlisted=True, discord_user_id=1)
        with patch.object(marketplace, "session_scope", self.scope), \
                patch.object(marketplace, "_registry_get", get):
            out = await marketplace.installed(admin)
        self.assertEqual(set(out), {"current", "newer", "gone"})
        self.assertFalse(out["current"]["update_available"])
        self.assertTrue(out["newer"]["update_available"])
        self.assertTrue(out["gone"]["gone"])
        async with self.scope() as s:
            self.assertEqual((await s.get(ExtensionPackage, "gone")).origin, "imported")
            self.assertEqual((await s.get(ExtensionPackage, "unreachable")).origin, "marketplace")


if __name__ == "__main__":
    unittest.main()
