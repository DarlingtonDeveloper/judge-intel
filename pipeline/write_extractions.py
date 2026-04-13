"""Write Claude Code extraction outputs to Cortex.

Reads JSON files from data/extractions/ and creates:
- opinion-analysis nodes (one per extraction)
- has_analysis edges (opinion → opinion-analysis)
- doctrinal-position nodes (deduplicated across extractions)
- holds_position edges (judge → doctrinal-position)
"""

import asyncio
import json
import sys
from pathlib import Path

from config import (
    CORTEX_URL,
    EXTRACTIONS_DIR,
    KIND_DOCTRINAL_POSITION,
    KIND_OPINION_ANALYSIS,
    REL_HAS_ANALYSIS,
    REL_HOLDS_POSITION,
)
from cortex_client import TrackedCortexClient


def log(msg: str):
    print(f"[write-extractions] {msg}", file=sys.stderr)


async def main():
    client = TrackedCortexClient(CORTEX_URL)

    if not await client.health():
        log("ERROR: Cortex not reachable at " + CORTEX_URL)
        sys.exit(1)

    extraction_files = sorted(EXTRACTIONS_DIR.glob("*.json"))
    log(f"Found {len(extraction_files)} extraction files")

    created_analyses = 0
    created_positions = 0
    seen_doctrines = set()

    for path in extraction_files:
        op_id = path.stem
        analysis_key = f"opinion-analysis:{op_id}"

        if client.id_map.has(analysis_key):
            continue

        data = json.loads(path.read_text())
        case_name = data.get("case_name", "Unknown")
        date = data.get("date", "")

        # Create opinion-analysis node
        title = f"Analysis: {case_name}"
        if date:
            title += f" ({date})"

        body = json.dumps(data, indent=2)
        tags = ["opinion-analysis", "mccormick"]
        for issue in data.get("legal_issues", []):
            # Sanitize: only alphanumeric and hyphens allowed
            tag = "".join(c if c.isalnum() or c == "-" else "-" for c in issue.lower().replace(" ", "-"))
            # Collapse multiple hyphens and trim
            while "--" in tag:
                tag = tag.replace("--", "-")
            tag = tag.strip("-")[:40]
            if tag:
                tags.append(tag)

        await client.ensure_node(
            key=analysis_key,
            kind=KIND_OPINION_ANALYSIS,
            title=title,
            body=body,
            tags=tags,
            importance=0.7,
            metadata={
                "opinion_id": op_id,
                "case_name": case_name,
                "date": date,
                "outcome": data.get("outcome", {}).get("holding", ""),
            },
        )

        # has_analysis edge from opinion
        op_key = f"opinion:{op_id}"
        await client.ensure_edge(
            key=f"edge:has_analysis:{op_id}",
            from_key=op_key,
            to_key=analysis_key,
            relation=REL_HAS_ANALYSIS,
        )
        created_analyses += 1

        # Create doctrinal-position nodes
        for pos in data.get("doctrinal_positions", []):
            doctrine = pos.get("issue", "").strip()
            if not doctrine:
                continue

            doctrine_slug = doctrine.lower().replace(" ", "-")[:60]
            doctrine_key = f"doctrine:{doctrine_slug}"

            if doctrine_slug not in seen_doctrines:
                seen_doctrines.add(doctrine_slug)
                await client.ensure_node(
                    key=doctrine_key,
                    kind=KIND_DOCTRINAL_POSITION,
                    title=doctrine,
                    body=f"Doctrinal position: {doctrine}\nPosition: {pos.get('position', '')}\nStrength: {pos.get('strength', '')}",
                    tags=["doctrinal-position", "mccormick"],
                    importance=0.7,
                )
                # holds_position edge from judge
                await client.ensure_edge(
                    key=f"edge:holds:{doctrine_slug}",
                    from_key="judge:mccormick",
                    to_key=doctrine_key,
                    relation=REL_HOLDS_POSITION,
                )
                created_positions += 1

        if created_analyses % 25 == 0 and created_analyses > 0:
            log(f"Created {created_analyses} analyses, {created_positions} doctrinal positions...")
            client.save()

    client.save()
    log(f"Done: {created_analyses} analyses, {created_positions} doctrinal positions")


if __name__ == "__main__":
    asyncio.run(main())
