from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.session import ClientSession


@dataclass(frozen=True)
class McpConfig:
    command: str
    args: list[str]


class McpToolGateway:
    def __init__(self, cfg: McpConfig):
        self._cfg = cfg
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self) -> "McpToolGateway":
        await self._ensure_open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._stack is None:
            return
        await self._stack.aclose()
        self._stack = None
        self._session = None

    async def _ensure_open(self) -> None:
        if self._session is not None:
            return

        params = StdioServerParameters(command=self._cfg.command, args=self._cfg.args)
        stack = AsyncExitStack()
        read, write = await stack.enter_async_context(stdio_client(params))
        session = ClientSession(read, write)
        session = await stack.enter_async_context(session)
        await session.initialize()

        self._stack = stack
        self._session = session

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        await self._ensure_open()
        assert self._session is not None

        res = await self._session.call_tool(name, arguments)

        # MCP returns a content list; FastMCP commonly serializes dict results as JSON text.
        text_chunks: list[str] = []
        for item in getattr(res, "content", []) or []:
            if getattr(item, "type", None) == "text":
                text_chunks.append(getattr(item, "text", ""))
        text = "\n".join([t for t in text_chunks if t]).strip()

        if text:
            import json

            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
                return {"result": parsed}
            except Exception:  # noqa: BLE001
                return {"result_text": text}

        try:
            dumped = res.model_dump()  # type: ignore[attr-defined]
            return dumped if isinstance(dumped, dict) else {"result": dumped}
        except Exception:  # noqa: BLE001
            return {"result": str(res)}


def run_sync_call(cfg: McpConfig, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    async def _run() -> dict[str, Any]:
        async with McpToolGateway(cfg) as gw:
            return await gw.call_tool(tool_name, args)

    return asyncio.run(_run())
