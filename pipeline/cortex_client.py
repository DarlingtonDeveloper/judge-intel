"""Async HTTP client for Cortex REST API with ID-map tracking.

The Cortex HTTP API has some quirks this client handles:
- Node `kind` is returned as PascalCase (e.g. "Opinion") but accepted as lowercase ("opinion")
- Node `metadata` is stored but NOT returned in HTTP responses
- We embed structured metadata as a JSON preamble in the body instead
- Tags are the primary filtering mechanism via `?tag=X`
"""

import json
import re
from pathlib import Path
from typing import Any

import httpx

# ── Metadata preamble format ─────────────────────────────────────────────────
# We embed structured metadata at the start of node bodies since the HTTP API
# doesn't return the metadata field. Format:
#   <!--META:{"key":"value",...}:META-->
# Followed by the actual body content.

META_PATTERN = re.compile(r"^<!--META:(.*?):META-->\n?", re.DOTALL)


def embed_metadata(body: str, meta: dict) -> str:
    """Prepend a metadata block to a node body."""
    if not meta:
        return body
    return f"<!--META:{json.dumps(meta, separators=(',', ':'))}:META-->\n{body}"


def extract_metadata(body: str) -> tuple[dict, str]:
    """Extract metadata block from a node body. Returns (meta_dict, clean_body)."""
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
    """Convert PascalCase kind from API response back to kebab-case.

    'Opinion' -> 'opinion', 'CaseDocument' -> 'case-document',
    'OpinionAnalysis' -> 'opinion-analysis'
    """
    # Insert hyphen before uppercase letters (except the first), then lowercase
    result = re.sub(r"(?<!^)([A-Z])", r"-\1", kind).lower()
    return result


# ── ID Map ───────────────────────────────────────────────────────────────────

DEFAULT_ID_MAP_PATH = Path(__file__).resolve().parent.parent / "data" / "id_map.json"
DEFAULT_CORTEX_URL = "http://localhost:9091"
DEFAULT_SOURCE_AGENT = "judge-pipeline"


class IdMap:
    """Persistent {kind}:{identifier} -> UUID mapping for idempotent operations."""

    def __init__(self, path: Path = DEFAULT_ID_MAP_PATH):
        self.path = path
        self._data: dict[str, str] = {}
        self._load()

    def _load(self):
        if self.path.exists():
            self._data = json.loads(self.path.read_text())

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2))
        tmp.rename(self.path)

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def set(self, key: str, node_id: str):
        self._data[key] = node_id

    def has(self, key: str) -> bool:
        return key in self._data

    def keys(self) -> list[str]:
        return list(self._data.keys())

    def items(self) -> list[tuple[str, str]]:
        return list(self._data.items())

    def filter_prefix(self, prefix: str) -> dict[str, str]:
        return {k: v for k, v in self._data.items() if k.startswith(prefix)}


# ── Cortex HTTP Client ───────────────────────────────────────────────────────

class CortexClient:
    """Async HTTP client for Cortex REST API."""

    def __init__(self, base_url: str = DEFAULT_CORTEX_URL, timeout: float = 300.0):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={
                "x-agent-id": DEFAULT_SOURCE_AGENT,
                "x-gate-override": "true",
            },
        )

    async def close(self):
        await self.client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    def _unwrap(self, resp: httpx.Response) -> Any:
        """Unwrap Cortex JSON response envelope {success, data, error}."""
        resp.raise_for_status()
        body = resp.json()
        if not body.get("success", True):
            raise RuntimeError(f"Cortex error: {body.get('error', 'unknown')}")
        return body.get("data")

    # ── Health ────────────────────────────────────────────────────────────

    async def health(self) -> bool:
        try:
            resp = await self.client.get("/health")
            return resp.status_code == 200
        except (httpx.ConnectError, httpx.TimeoutException):
            return False

    async def stats(self) -> dict:
        resp = await self.client.get("/stats")
        return self._unwrap(resp)

    # ── Nodes ─────────────────────────────────────────────────────────────

    async def create_node(
        self,
        kind: str,
        title: str,
        body: str,
        tags: list[str] | None = None,
        importance: float = 0.5,
        metadata: dict | None = None,
    ) -> str:
        """Create a node. Returns the node UUID.

        Metadata is embedded as a preamble in the body since the HTTP API
        doesn't return metadata fields.
        """
        full_body = embed_metadata(body, metadata) if metadata else body
        payload = {
            "kind": kind,
            "title": title,
            "body": full_body,
            "importance": importance,
            "source_agent": DEFAULT_SOURCE_AGENT,
        }
        if tags:
            payload["tags"] = tags
        # Metadata is embedded in body preamble only — passing it as a separate
        # field causes bincode serialization errors in Cortex's redb storage.

        resp = await self.client.post("/nodes", json=payload, params={"gate": "skip"})
        data = self._unwrap(resp)
        return data["id"]

    async def get_node(self, node_id: str) -> dict | None:
        """Get a single node by UUID."""
        try:
            resp = await self.client.get(f"/nodes/{node_id}")
            data = self._unwrap(resp)
            if data:
                data["kind"] = normalize_kind(data["kind"])
            return data
        except (httpx.HTTPStatusError, RuntimeError):
            return None

    async def list_nodes(
        self,
        kind: str | None = None,
        tag: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """List nodes with optional kind and tag filters."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if kind:
            params["kind"] = kind
        if tag:
            params["tag"] = tag
        resp = await self.client.get("/nodes", params=params)
        data = self._unwrap(resp) or []
        for node in data:
            node["kind"] = normalize_kind(node["kind"])
        return data

    async def patch_node(self, node_id: str, **fields) -> dict:
        """Patch a node (update fields)."""
        resp = await self.client.patch(f"/nodes/{node_id}", json=fields)
        return self._unwrap(resp)

    # ── Edges ─────────────────────────────────────────────────────────────

    async def create_edge(
        self,
        from_id: str,
        to_id: str,
        relation: str,
        weight: float = 1.0,
    ) -> str:
        """Create an edge between two nodes. Returns the edge UUID."""
        payload = {
            "from_id": from_id,
            "to_id": to_id,
            "relation": relation,
            "weight": weight,
        }
        resp = await self.client.post("/edges", json=payload)
        data = self._unwrap(resp)
        return data["id"]

    # ── Search ────────────────────────────────────────────────────────────

    async def search(self, query: str, limit: int = 10) -> list[dict]:
        """Vector similarity search. Returns [{node: {...}, score: float}, ...]."""
        resp = await self.client.get("/search", params={"q": query, "limit": limit})
        data = self._unwrap(resp) or []
        for item in data:
            if "node" in item:
                item["node"]["kind"] = normalize_kind(item["node"]["kind"])
        return data

    async def search_by_kind(
        self, query: str, kind: str, limit: int = 10
    ) -> list[dict]:
        """Search with post-hoc kind filtering. Over-fetches 5x then filters."""
        results = await self.search(query, limit=limit * 5)
        filtered = [r for r in results if r.get("node", {}).get("kind") == kind]
        return filtered[:limit]

    async def hybrid_search(
        self, query: str, limit: int = 10, alpha: float = 0.7
    ) -> list[dict]:
        """Hybrid vector+graph search."""
        resp = await self.client.get(
            "/search/hybrid", params={"q": query, "limit": limit}
        )
        data = self._unwrap(resp) or []
        for item in data:
            if "node" in item:
                item["node"]["kind"] = normalize_kind(item["node"]["kind"])
        return data

    # ── Neighbors / Traversal ─────────────────────────────────────────────

    async def get_neighbors(
        self, node_id: str, depth: int = 1, direction: str = "both"
    ) -> list[dict]:
        """Get neighbor nodes. NOTE: HTTP API returns nodes only, not edges."""
        params: dict[str, Any] = {"depth": depth}
        if direction != "both":
            params["direction"] = direction
        resp = await self.client.get(f"/nodes/{node_id}/neighbors", params=params)
        data = self._unwrap(resp) or []
        for node in data:
            node["kind"] = normalize_kind(node["kind"])
        return data


# ── Tracked client (with ID map) ─────────────────────────────────────────────

class TrackedCortexClient(CortexClient):
    """CortexClient with ID map tracking for idempotent pipeline operations."""

    def __init__(self, base_url: str = DEFAULT_CORTEX_URL, id_map: IdMap | None = None):
        super().__init__(base_url)
        self.id_map = id_map or IdMap()

    async def ensure_node(
        self,
        key: str,
        kind: str,
        title: str,
        body: str,
        tags: list[str] | None = None,
        importance: float = 0.5,
        metadata: dict | None = None,
    ) -> str:
        """Create a node if it doesn't exist in the ID map. Returns UUID."""
        existing = self.id_map.get(key)
        if existing:
            return existing
        node_id = await self.create_node(kind, title, body, tags, importance, metadata)
        self.id_map.set(key, node_id)
        return node_id

    async def ensure_edge(
        self,
        key: str,
        from_key: str,
        to_key: str,
        relation: str,
        weight: float = 1.0,
    ) -> str | None:
        """Create an edge between two tracked nodes. Returns edge UUID or None if endpoints missing."""
        if self.id_map.has(key):
            return self.id_map.get(key)
        from_id = self.id_map.get(from_key)
        to_id = self.id_map.get(to_key)
        if not from_id or not to_id:
            return None
        edge_id = await self.create_edge(from_id, to_id, relation, weight)
        self.id_map.set(key, edge_id)
        return edge_id

    def save(self):
        self.id_map.save()
