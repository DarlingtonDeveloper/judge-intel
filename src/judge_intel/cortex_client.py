"""Async HTTP client for Cortex REST API — MCP server version.

Lightweight client for the MCP tool implementations. Does not include
ID map tracking (that's only needed during pipeline ingestion).
"""

import json
import os
import re
from typing import Any

import httpx

CORTEX_URL = os.environ.get("CORTEX_URL", "http://localhost:9091")

# ── Metadata preamble handling ────────────────────────────────────────────────
META_PATTERN = re.compile(r"^<!--META:(.*?):META-->\n?", re.DOTALL)


def extract_metadata(body: str) -> tuple[dict, str]:
    """Extract metadata block from a node body."""
    m = META_PATTERN.match(body)
    if m:
        try:
            meta = json.loads(m.group(1))
            clean = body[m.end():]
            return meta, clean
        except json.JSONDecodeError:
            pass
    return {}, body


def normalize_kind(kind: str) -> str:
    """Convert PascalCase kind back to kebab-case."""
    return re.sub(r"(?<!^)([A-Z])", r"-\1", kind).lower()


class CortexClient:
    def __init__(self, base_url: str = CORTEX_URL):
        self.base_url = base_url.rstrip("/")
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=60.0,
                headers={"x-agent-id": "judge-intel-mcp"},
            )
        return self._client

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    def _unwrap(self, resp: httpx.Response) -> Any:
        resp.raise_for_status()
        body = resp.json()
        if not body.get("success", True):
            raise RuntimeError(f"Cortex error: {body.get('error', 'unknown')}")
        return body.get("data")

    async def health(self) -> bool:
        try:
            c = await self._get_client()
            resp = await c.get("/health")
            return resp.status_code == 200
        except Exception:
            return False

    async def get_node(self, node_id: str) -> dict | None:
        c = await self._get_client()
        try:
            resp = await c.get(f"/nodes/{node_id}")
            data = self._unwrap(resp)
            if data:
                data["kind"] = normalize_kind(data["kind"])
            return data
        except Exception:
            return None

    async def list_nodes(
        self, kind: str | None = None, tag: str | None = None, limit: int = 100
    ) -> list[dict]:
        c = await self._get_client()
        params: dict[str, Any] = {"limit": limit}
        if kind:
            params["kind"] = kind
        if tag:
            params["tag"] = tag
        resp = await c.get("/nodes", params=params)
        data = self._unwrap(resp) or []
        for node in data:
            node["kind"] = normalize_kind(node["kind"])
        return data

    async def search(self, query: str, limit: int = 10) -> list[dict]:
        c = await self._get_client()
        resp = await c.get("/search", params={"q": query, "limit": limit})
        data = self._unwrap(resp) or []
        for item in data:
            if "node" in item:
                item["node"]["kind"] = normalize_kind(item["node"]["kind"])
        return data

    async def search_by_kind(self, query: str, kind: str, limit: int = 10) -> list[dict]:
        """Search for nodes of a specific kind.

        Cortex's search endpoint doesn't support server-side kind filtering,
        so we over-fetch aggressively and filter client-side.
        """
        over_fetch = min(max(limit * 20, 200), 500)
        results = await self.search(query, limit=over_fetch)
        filtered = [r for r in results if r.get("node", {}).get("kind") == kind]

        if len(filtered) >= limit:
            return filtered[:limit]

        # For sparse kinds, supplement with keyword matching over all nodes of that kind
        all_nodes = await self.list_nodes(kind=kind, limit=500)
        seen_ids = {r.get("node", {}).get("id") for r in filtered}
        query_words = set(query.lower().split())
        scored = []
        for node in all_nodes:
            if node.get("id") in seen_ids:
                continue
            text = f"{node.get('title', '')} {node.get('body', '')[:1000]}".lower()
            hits = sum(1 for w in query_words if w in text)
            if hits > 0:
                scored.append({"node": node, "score": hits / max(len(query_words), 1)})
        scored.sort(key=lambda x: -x["score"])

        return (filtered + scored)[:limit]

    async def get_neighbors(
        self, node_id: str, depth: int = 1, direction: str = "both"
    ) -> list[dict]:
        c = await self._get_client()
        params: dict[str, Any] = {"depth": depth}
        if direction != "both":
            params["direction"] = direction
        resp = await c.get(f"/nodes/{node_id}/neighbors", params=params)
        data = self._unwrap(resp) or []
        for node in data:
            node["kind"] = normalize_kind(node["kind"])
        return data
