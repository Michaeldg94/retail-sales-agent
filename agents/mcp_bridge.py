"""The bridge: one small door between any agent framework and the MCP server.

Why it exists. The server speaks the July 2026 revision of MCP through the official Python
package (`mcp` 2.3). On 11 December 2026 LangChain's older adapter still required the earlier
version of that package, and smolagents' connector had not been updated since 2025. So this
module uses the official client directly, and hands the agents the same three things:

    bridge.tools        the tools the server offers (name, description, JSON schema of arguments)
    bridge.call(...)    run one tool, get back its text and whether it is an error
    bridge.dictionary   the data dictionary, which the server offers as a resource

The server is started as a separate program and spoken to over its standard input and output
(the "stdio" transport), exactly as Claude Code does it.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from pathlib import Path

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
DICTIONARY_URI = "retail://sales/dictionary"


class Bridge:
    """A connection to the retail-sales server that plain (non-async) code can use.

    `setup` is one of 'tools', 'dictionary', 'skill'. With 'tools' the server starts in its
    bare mode: one line of instructions and no data dictionary.
    """

    def __init__(self, setup: str = "skill", log: Path | None = None) -> None:
        environment = {**os.environ, "RETAIL_LOG": str(log or ROOT / "runs" / "calls.jsonl")}
        if setup == "tools":
            environment["RETAIL_PLAIN"] = "1"
        self._parameters = StdioServerParameters(
            command=sys.executable, args=["-m", "retail.server"], env=environment, cwd=str(ROOT))
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=60)
        if self._error:
            raise RuntimeError(
                "The MCP server did not start. Its own message is printed above. Most often the gate "
                "is closed: run  .venv/bin/python -m retail.pipeline  and read its last line.") from None
        self.tools = self._do(self._client.list_tools()).tools
        self.instructions = self._client.instructions or ""
        self.dictionary = None
        if setup != "tools":
            self.dictionary = self._do(self._client.read_resource(DICTIONARY_URI)).contents[0].text

    # The client lives in one background task from start to finish: the MCP package requires
    # a connection to be closed by the task that opened it.
    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except BaseException as error:  # noqa: BLE001
            self._error = error
            self._ready.set()

    async def _serve(self) -> None:
        self._stop = asyncio.Event()
        async with Client(self._parameters) as client:
            self._client = client
            self._ready.set()
            await self._stop.wait()

    def _do(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(timeout=120)

    def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        """Run one tool. Returns what the model should read, and whether it is an error."""
        result = self._do(self._client.call_tool(name, arguments or {}))
        text = "\n".join(part.text for part in result.content if getattr(part, "type", "") == "text")
        return text, bool(result.is_error)

    def close(self) -> None:
        if self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(timeout=10)

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
