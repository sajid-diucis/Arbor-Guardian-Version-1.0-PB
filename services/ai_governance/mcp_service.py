"""Run the four AI-governance MCP servers as one network service.

Each FastMCP server is mounted under its own path on a single Starlette app and
served over the MCP streamable-HTTP transport, so a client on the private
Docker network can call every tool by name. The tools degrade safely when no
PostgreSQL/Redis backend is wired (timeline empty, consent ACTIVE, guardrail
lexicon), which keeps the service self-contained on the internal network.
"""
from __future__ import annotations

import os
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import uvicorn
from mcp_servers import AiGovernanceContext, create_mcp_servers
from starlette.applications import Starlette
from starlette.routing import Mount

SERVER_NAMES = (
    "wellness_timeline_mcp",
    "caregiver_brief_mcp",
    "consent_policy_mcp",
    "guardrail_mcp",
)


def build_context() -> AiGovernanceContext:
    ctx = AiGovernanceContext()
    redis_url = os.getenv("REDIS_URL", "")
    if redis_url:
        import redis.asyncio as redis

        ctx.redis_client = redis.from_url(redis_url)
    return ctx


def create_app(ctx: AiGovernanceContext | None = None) -> Any:
    context = ctx if ctx is not None else build_context()
    servers = create_mcp_servers(context)
    subapps = {}
    for name in SERVER_NAMES:
        server = servers[name]
        server.settings.stateless_http = True
        server.settings.json_response = True
        subapps[name] = server.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app: Starlette) -> Any:
        async with AsyncExitStack() as stack:
            for subapp in subapps.values():
                await stack.enter_async_context(subapp.router.lifespan_context(subapp))
            yield

    routes = [Mount(f"/{name}", app=subapps[name]) for name in SERVER_NAMES]
    return Starlette(lifespan=lifespan, routes=routes)


def main() -> None:
    port = int(os.getenv("MCP_PORT", "8110"))
    uvicorn.run(create_app(), host="0.0.0.0", port=port)  # noqa: S104


if __name__ == "__main__":
    main()
