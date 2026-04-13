"""Judge Intelligence MCP Server.

Exposes 6 legal intelligence tools backed by a Cortex knowledge graph.
Runs on stdio transport for Claude Desktop.
"""

import json
import sys
from typing import Annotated

from mcp.server.fastmcp import FastMCP

from .cortex_client import CortexClient
from .helpers import (
    extract_section,
    get_node_clean_body,
    get_node_metadata,
    list_sections,
    resolve_judge_cortex,
)

mcp = FastMCP("judge-intel")
client = CortexClient()


# ── Tool 1: judge_profile ────────────────────────────────────────────────────

@mcp.tool()
async def judge_profile(
    judge_name: Annotated[str, "Name of the judge (e.g. 'McCormick')"],
    section: Annotated[str, "Optional: specific profile section to return"] = "",
) -> str:
    """Return the intelligence profile for a judge.

    Returns a structured analysis of the judge's doctrinal commitments,
    rhetorical patterns, procedural tendencies, and more — grounded in
    their actual opinions with case citations and confidence tiers.

    Available sections: summary_card, biographical_profile, doctrinal_commitments,
    busted_deal_pattern, rhetorical_patterns, procedural_tendencies,
    psychological_profile, citation_network, temporal_evolution, counsel_patterns.
    """
    judge, cortex_body = await resolve_judge_cortex(client, judge_name)

    if not judge:
        return f"Judge '{judge_name}' not found in the knowledge graph."

    if not cortex_body:
        return (
            f"Found judge node for {judge.get('title', judge_name)}, "
            "but no cortex profile has been generated yet."
        )

    if section:
        content = extract_section(cortex_body, section)
        if content:
            return f"## {judge.get('title', judge_name)} — {section}\n\n{content}"
        available = list_sections(cortex_body)
        return f"Section '{section}' not found. Available: {', '.join(available)}"

    # Default: summary_card + list of available sections
    summary = extract_section(cortex_body, "summary_card")
    available = list_sections(cortex_body)

    result = f"## {judge.get('title', judge_name)} — Intelligence Profile\n\n"
    if summary:
        result += f"### Summary\n{summary}\n\n"
    result += f"### Available sections\n" + "\n".join(f"- {s}" for s in available)
    return result


# ── Tool 2: query_judge ──────────────────────────────────────────────────────

@mcp.tool()
async def query_judge(
    judge_name: Annotated[str, "Name of the judge"],
    question: Annotated[str, "Legal question to research"],
    limit: Annotated[int, "Number of results to return"] = 5,
) -> str:
    """Search a judge's opinion analyses for evidence relevant to a legal question.

    Returns the most relevant opinion excerpts with case citations,
    dates, and relevance scores.
    """
    # Vector search for relevant analyses (include judge name for context)
    search_query = f"{judge_name} {question}"
    results = await client.search_by_kind(search_query, "opinion-analysis", limit=limit * 3)

    # Also search opinions directly
    opinion_results = await client.search_by_kind(search_query, "opinion", limit=limit)

    output_parts = [f"## Evidence for: {question} ({judge_name})\n"]

    if results:
        output_parts.append("### Opinion Analyses\n")
        for i, r in enumerate(results[:limit], 1):
            node = r.get("node", {})
            score = r.get("score", 0)
            title = node.get("title", "Unknown")
            body_preview = get_node_clean_body(node)[:500]
            output_parts.append(
                f"**{i}. {title}** (relevance: {score:.2f})\n{body_preview}\n"
            )
    else:
        output_parts.append("No opinion analyses found. ")

    if opinion_results:
        output_parts.append("\n### Relevant Opinions\n")
        for i, r in enumerate(opinion_results[:3], 1):
            node = r.get("node", {})
            score = r.get("score", 0)
            title = node.get("title", "Unknown")
            body = get_node_clean_body(node)
            # Get a relevant excerpt (first 800 chars)
            output_parts.append(
                f"**{i}. {title}** (relevance: {score:.2f})\n{body[:800]}...\n"
            )

    return "\n".join(output_parts)


# ── Tool 3: predict_argument ─────────────────────────────────────────────────

@mcp.tool()
async def predict_argument(
    judge_name: Annotated[str, "Name of the judge"],
    argument: Annotated[str, "The legal argument to evaluate"],
    case_context: Annotated[str, "Optional context about the case"] = "",
) -> str:
    """Predict how a judge would respond to a specific legal argument.

    Returns the judge's relevant doctrinal positions and precedent opinions
    that bear on the argument, enabling an informed prediction.
    """
    judge, cortex_body = await resolve_judge_cortex(client, judge_name)

    if not judge:
        return f"Judge '{judge_name}' not found."

    output_parts = [f"## Prediction context: {argument[:100]}...\n"]

    if cortex_body:
        # Extract relevant profile sections
        for section_name in ["doctrinal_commitments", "busted_deal_pattern"]:
            content = extract_section(cortex_body, section_name)
            if content:
                output_parts.append(f"### {section_name}\n{content}\n")

    # Search for relevant precedents
    search_query = argument
    if case_context:
        search_query = f"{argument} {case_context}"

    results = await client.search_by_kind(search_query, "opinion-analysis", limit=8)
    if results:
        output_parts.append("### Relevant Precedent Analyses\n")
        for i, r in enumerate(results[:5], 1):
            node = r.get("node", {})
            title = node.get("title", "Unknown")
            body_preview = get_node_clean_body(node)[:600]
            output_parts.append(f"**{i}. {title}**\n{body_preview}\n")

    if not cortex_body and not results:
        return (
            f"Insufficient data to predict {judge.get('title', judge_name)}'s response. "
            "The cortex profile and opinion analyses have not been generated yet."
        )

    return "\n".join(output_parts)


# ── Tool 4: ghost_brief ──────────────────────────────────────────────────────

@mcp.tool()
async def ghost_brief(
    case_name: Annotated[str, "Name of the case (e.g. 'Desktop Metal')"],
    focus_issues: Annotated[list[str], "Key legal issues to focus on"] = [],
    length: Annotated[str, "'summary' or 'full'"] = "summary",
) -> str:
    """Assemble the complete dossier for generating a judicial opinion.

    Returns the judge's full intelligence profile plus curated case evidence,
    enabling Claude to draft an opinion in the judge's authentic voice.
    """
    # Load judge profile
    _, cortex_body = await resolve_judge_cortex(client, "McCormick")

    # Find the case — search, then pick the most detailed match
    case_node = None
    results = await client.search_by_kind(case_name, "legal-case", limit=10)
    if results:
        # Filter to title matches, then pick the one with the most content
        matches = [
            r.get("node", {}) for r in results
            if case_name.lower() in r.get("node", {}).get("title", "").lower()
        ]
        if matches:
            case_node = max(matches, key=lambda n: len(n.get("body", "")))
        else:
            case_node = results[0].get("node", {})

    output_parts = []

    # 1. Judge cortex profile
    if cortex_body:
        output_parts.append("# JUDGE INTELLIGENCE PROFILE\n")
        if length == "summary":
            summary = extract_section(cortex_body, "summary_card")
            doctrinal = extract_section(cortex_body, "doctrinal_commitments")
            busted = extract_section(cortex_body, "busted_deal_pattern")
            rhetorical = extract_section(cortex_body, "rhetorical_patterns")
            for label, content in [
                ("Summary", summary),
                ("Doctrinal Commitments", doctrinal),
                ("Busted Deal Pattern", busted),
                ("Rhetorical Patterns", rhetorical),
            ]:
                if content:
                    output_parts.append(f"## {label}\n{content}\n")
        else:
            # Strip metadata preamble from raw cortex body
            from .cortex_client import extract_metadata as _extract_meta
            _, clean_profile = _extract_meta(cortex_body)
            output_parts.append(clean_profile + "\n")

    # 2. Case summary
    if case_node:
        output_parts.append("# CASE RECORD\n")
        output_parts.append(f"## Case: {case_node.get('title', case_name)}\n")
        output_parts.append(get_node_clean_body(case_node) + "\n")

    # 3. Curated case documents
    doc_limit = 30 if length == "full" else 15
    if focus_issues:
        combined_query = " ".join(focus_issues)
    else:
        combined_query = case_name + " CFIUS breach specific performance MAE"

    # Search for relevant case documents
    docs = await client.search_by_kind(combined_query, "case-document", limit=doc_limit * 3)

    # Filter to documents tagged with this case
    case_tag = case_name.lower().replace(" ", "-").split(",")[0][:20]
    filtered = []
    for d in docs:
        node = d.get("node", {})
        tags = node.get("tags", [])
        if any(case_tag in t for t in tags) or "desktop-metal" in tags:
            filtered.append(d)

    # Sort by relevance tier then score
    def sort_key(d):
        meta = get_node_metadata(d.get("node", {}))
        tier_order = {"high": 0, "medium": 1, "low": 2}
        tier = tier_order.get(meta.get("relevance_tier", "low"), 2)
        return (tier, -d.get("score", 0))

    filtered.sort(key=sort_key)
    filtered = filtered[:doc_limit]

    if filtered:
        output_parts.append(f"\n## Curated Case Evidence ({len(filtered)} documents)\n")
        for i, d in enumerate(filtered, 1):
            node = d.get("node", {})
            meta = get_node_metadata(node)
            title = node.get("title", "Unknown")
            category = meta.get("category", "")
            tier = meta.get("relevance_tier", "")
            body = get_node_clean_body(node)
            # Truncate to reasonable excerpt
            max_chars = 2000 if length == "full" else 800
            excerpt = body[:max_chars]
            if len(body) > max_chars:
                excerpt += "..."
            output_parts.append(
                f"### {i}. [{category}] {title} (tier: {tier})\n{excerpt}\n"
            )

    # 4. Case issues
    issues = await client.list_nodes(kind="case-issue", tag="desktop-metal", limit=10)
    if issues:
        output_parts.append("\n## Key Legal Issues\n")
        for issue in issues:
            output_parts.append(f"- {issue.get('title', '')}\n")

    return "\n".join(output_parts)


# ── Tool 5: find_opinions ────────────────────────────────────────────────────

@mcp.tool()
async def find_opinions(
    query: Annotated[str, "Topic or legal issue to search for"],
    judge_name: Annotated[str, "Optional: filter to a specific judge"] = "",
    date_from: Annotated[str, "Optional: earliest date (YYYY-MM-DD)"] = "",
    date_to: Annotated[str, "Optional: latest date (YYYY-MM-DD)"] = "",
    limit: Annotated[int, "Number of results to return"] = 10,
) -> str:
    """Search for judicial opinions by topic, optionally filtered by judge and date range."""
    results = await client.search_by_kind(query, "opinion", limit=limit * 5)

    # Filter by judge tag if specified
    if judge_name:
        tag = judge_name.lower().split()[-1]
        results = [
            r for r in results
            if tag in [t.lower() for t in r.get("node", {}).get("tags", [])]
        ]

    # Filter by date range
    if date_from or date_to:
        filtered = []
        for r in results:
            meta = get_node_metadata(r.get("node", {}))
            date = meta.get("decision_date", "")
            if not date:
                continue
            if date_from and date < date_from:
                continue
            if date_to and date > date_to:
                continue
            filtered.append(r)
        results = filtered

    results = results[:limit]

    if not results:
        return f"No opinions found for query: {query}"

    output_parts = [f"## Opinions matching: {query}\n"]
    for i, r in enumerate(results, 1):
        node = r.get("node", {})
        score = r.get("score", 0)
        title = node.get("title", "Unknown")
        meta = get_node_metadata(node)
        date = meta.get("decision_date", "")
        citation = meta.get("citation", "")

        output_parts.append(
            f"**{i}. {title}**\n"
            f"   Date: {date} | Citation: {citation} | Relevance: {score:.2f}\n"
        )

    return "\n".join(output_parts)


# ── Tool 6: trace_citations ──────────────────────────────────────────────────

@mcp.tool()
async def trace_citations(
    judge_name: Annotated[str, "Name of the judge to analyze citations for"] = "McCormick",
    topic: Annotated[str, "Optional: focus on citations related to a topic"] = "",
    limit: Annotated[int, "Maximum number of opinions to analyze"] = 20,
) -> str:
    """Analyze a judge's citation patterns across their opinions.

    Since the Cortex HTTP API doesn't expose edge data directly, this tool
    analyzes citation information stored in opinion-analysis nodes (extracted
    during the LLM processing passes).
    """
    # Get opinion analyses
    search_query = topic if topic else f"{judge_name} citation"
    results = await client.search_by_kind(search_query, "opinion-analysis", limit=limit)

    if not results:
        return f"No opinion analyses found for {judge_name}. Run the extraction pipeline first."

    # Parse citations from the analysis bodies
    citation_counts: dict[str, int] = {}
    citation_types: dict[str, int] = {}
    all_citations: list[dict] = []

    for r in results:
        node = r.get("node", {})
        body = get_node_clean_body(node)
        title = node.get("title", "Unknown")

        # Try to parse the analysis JSON from the body
        try:
            analysis = json.loads(body)
            citations_used = analysis.get("citations_used", [])
            for cite in citations_used:
                cited_case = cite.get("cited_case", "Unknown")
                cite_type = cite.get("citation_type", "approve")
                context = cite.get("context", "")

                citation_counts[cited_case] = citation_counts.get(cited_case, 0) + 1
                citation_types[cite_type] = citation_types.get(cite_type, 0) + 1
                all_citations.append({
                    "from": title,
                    "to": cited_case,
                    "type": cite_type,
                    "context": context[:200],
                })
        except (json.JSONDecodeError, KeyError):
            continue

    output_parts = [f"## Citation patterns for {judge_name}\n"]
    output_parts.append(f"Analyzed {len(results)} opinion analyses.\n")

    if citation_types:
        output_parts.append("### Citation types\n")
        for ctype, count in sorted(citation_types.items(), key=lambda x: -x[1]):
            output_parts.append(f"- {ctype}: {count}\n")

    if citation_counts:
        output_parts.append("\n### Most-cited cases\n")
        sorted_cites = sorted(citation_counts.items(), key=lambda x: -x[1])[:15]
        for case_name, count in sorted_cites:
            output_parts.append(f"- {case_name}: cited {count} times\n")

    if all_citations:
        output_parts.append(f"\n### Individual citations ({len(all_citations)} total)\n")
        for cite in all_citations[:20]:
            output_parts.append(
                f"- **{cite['from']}** → {cite['to']} [{cite['type']}]\n"
                f"  {cite['context']}\n"
            )

    return "\n".join(output_parts)


# ── Entrypoint ────────────────────────────────────────────────────────────────

def main():
    print("[judge-intel] Starting MCP server...", file=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
