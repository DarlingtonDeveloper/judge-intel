"""Shared helper functions for judge-intel MCP tools."""

import re

from .cortex_client import CortexClient, extract_metadata


async def resolve_judge(client: CortexClient, name: str) -> dict | None:
    """Find a judge node by name. Tries list_nodes with kind filter, then search."""
    # Try exact listing by kind
    judges = await client.list_nodes(kind="judge", limit=50)
    name_lower = name.lower()
    for j in judges:
        if name_lower in j.get("title", "").lower():
            return j

    # Fallback to search
    results = await client.search(name, limit=5)
    for r in results:
        node = r.get("node", {})
        if node.get("kind") == "judge" and name_lower in node.get("title", "").lower():
            return node

    return None


async def resolve_judge_cortex(
    client: CortexClient, name: str
) -> tuple[dict | None, str | None]:
    """Find a judge node and their cortex profile.

    Returns (judge_node, cortex_body) or (None, None).
    """
    judge = await resolve_judge(client, name)
    if not judge:
        return None, None

    # Find the cortex profile node — it should be tagged with the judge name
    cortex_nodes = await client.list_nodes(kind="judge-cortex", limit=5)
    for node in cortex_nodes:
        # The cortex node should reference this judge
        if name.lower().split()[-1].lower() in node.get("title", "").lower():
            return judge, node.get("body", "")

    # Fallback: search for it
    results = await client.search_by_kind(f"{name} cortex profile", "judge-cortex", limit=1)
    if results:
        node = results[0].get("node", {})
        return judge, node.get("body", "")

    return judge, None


async def get_judge_opinion_ids(client: CortexClient, judge_tag: str) -> list[str]:
    """Get all opinion node IDs for a judge by tag filtering.

    Since the HTTP API doesn't return edges, we use tags set during ingestion.
    All McCormick opinions are tagged with 'mccormick'.
    """
    opinions = await client.list_nodes(kind="opinion", tag=judge_tag, limit=1000)
    return [op["id"] for op in opinions]


def extract_section(xml_body: str, section_name: str) -> str | None:
    """Extract a named section from XML-ish cortex profile body.

    Looks for <section_name>...</section_name> tags.
    """
    pattern = re.compile(
        rf"<{re.escape(section_name)}>(.*?)</{re.escape(section_name)}>",
        re.DOTALL,
    )
    m = pattern.search(xml_body)
    if m:
        return m.group(1).strip()
    return None


def list_sections(xml_body: str) -> list[str]:
    """List all top-level XML section names in a cortex profile."""
    pattern = re.compile(r"<(\w+)>")
    # Filter out the root judge_cortex tag and common XML artifacts
    skip = {"judge_cortex", "xml", "br", "p", "div"}
    sections = []
    for m in pattern.finditer(xml_body):
        name = m.group(1)
        if name not in skip and name not in sections:
            sections.append(name)
    return sections


def get_node_metadata(node: dict) -> dict:
    """Extract embedded metadata from a node's body."""
    body = node.get("body", "")
    meta, _ = extract_metadata(body)
    return meta


def get_node_clean_body(node: dict) -> str:
    """Get node body with metadata preamble stripped."""
    body = node.get("body", "")
    _, clean = extract_metadata(body)
    return clean
