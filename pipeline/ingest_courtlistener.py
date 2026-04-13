"""Ingest CourtListener data into Cortex knowledge graph.

Reads cached JSON from data/courtlistener/ and creates:
- 1 judge node (McCormick)
- N opinion nodes (full text)
- N legal-case nodes (from clusters)
- 4 institution nodes
- Edges: authored, educated_at, practiced_at, heard_by, cited_approvingly
"""

import asyncio
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

from config import (
    CL_DIR,
    CORTEX_URL,
    KIND_INSTITUTION,
    KIND_JUDGE,
    KIND_LEGAL_CASE,
    KIND_OPINION,
    REL_AUTHORED,
    REL_CITED_APPROVINGLY,
    REL_EDUCATED_AT,
    REL_HEARD_BY,
    REL_PRACTICED_AT,
)
from cortex_client import TrackedCortexClient


def log(msg: str):
    print(f"[ingest-cl] {msg}", file=sys.stderr)


# ── HTML stripping ────────────────────────────────────────────────────────────

class HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        self.text.append(data)

    def get_text(self):
        return "".join(self.text)


def strip_html(html: str) -> str:
    s = HTMLStripper()
    s.feed(html)
    return s.get_text()


def get_opinion_text(opinion: dict) -> str:
    """Extract the best available text from a CourtListener opinion."""
    text = opinion.get("plain_text") or ""
    if not text.strip():
        html = opinion.get("html_with_citations") or opinion.get("html") or ""
        if html:
            text = strip_html(html)
    return text.strip()


# ── Main ──────────────────────────────────────────────────────────────────────

async def main():
    client = TrackedCortexClient(CORTEX_URL)

    # Check Cortex is running
    if not await client.health():
        log("ERROR: Cortex server not reachable at " + CORTEX_URL)
        log("Start it with: cortex serve --config cortex.toml")
        sys.exit(1)
    log("Cortex server connected")

    try:
        # ── 1. Create judge node ─────────────────────────────────────────
        log("Creating judge node...")
        judge_id = await client.ensure_node(
            key="judge:mccormick",
            kind=KIND_JUDGE,
            title="Chancellor Kathaleen St. Jude McCormick",
            body=(
                "Chancellor of the Delaware Court of Chancery since 2021. "
                "Vice Chancellor 2018-2021. First female Chancellor in the court's 230-year history. "
                "Harvard BA (Philosophy), Notre Dame JD. "
                "Started career at Community Legal Aid Society (legal aid for low-income Delawareans). "
                "Partner at Young Conaway before appointment. "
                "Presided over Twitter v. Musk ($44B acquisition), Tornetta v. Musk ($55B pay package), "
                "KCake/Snow Phipps (busted deal), Desktop Metal v. Nano Dimension (busted deal). "
                "Known for direct, no-nonsense writing style and willingness to order specific performance."
            ),
            tags=["judge", "mccormick", "delaware-chancery", "chancellor"],
            importance=1.0,
            metadata={
                "court": "Delaware Court of Chancery",
                "position": "Chancellor",
                "appointed": "2018",
                "chancellor_since": "2021",
            },
        )
        log(f"Judge node: {judge_id}")

        # ── 2. Create institution nodes ──────────────────────────────────
        log("Creating institution nodes...")
        institutions = [
            ("institution:harvard", "Harvard University", ["institution", "law-school"], 0.6),
            ("institution:notre-dame", "University of Notre Dame Law School", ["institution", "law-school"], 0.6),
            ("institution:young-conaway", "Young Conaway Stargatt & Taylor LLP", ["institution", "law-firm"], 0.5),
            ("institution:community-legal-aid", "Community Legal Aid Society Inc.", ["institution", "legal-aid"], 0.5),
        ]
        for key, title, tags, importance in institutions:
            inst_id = await client.ensure_node(
                key=key, kind=KIND_INSTITUTION, title=title,
                body=f"{title}", tags=tags, importance=importance,
            )

        # Create education/practice edges
        for rel, inst_key in [
            (REL_EDUCATED_AT, "institution:harvard"),
            (REL_EDUCATED_AT, "institution:notre-dame"),
            (REL_PRACTICED_AT, "institution:young-conaway"),
            (REL_PRACTICED_AT, "institution:community-legal-aid"),
        ]:
            await client.ensure_edge(
                key=f"edge:mccormick:{rel}:{inst_key}",
                from_key="judge:mccormick",
                to_key=inst_key,
                relation=rel,
            )
        log("Institutions and edges created")

        # ── 3. Load opinion index ────────────────────────────────────────
        index_path = CL_DIR / "index.json"
        if not index_path.exists():
            log("ERROR: Run acquire.py first")
            sys.exit(1)

        index = json.loads(index_path.read_text())
        opinions_list = index.get("opinions", [])
        log(f"Index loaded: {len(opinions_list)} opinions")

        # ── 4. Create opinion nodes ──────────────────────────────────────
        created_ops = 0
        skipped_ops = 0

        for entry in opinions_list:
            op_id = entry.get("opinion_id")
            if not op_id:
                continue

            op_key = f"opinion:{op_id}"
            if client.id_map.has(op_key):
                skipped_ops += 1
                continue

            # Load full opinion text
            op_path = CL_DIR / "opinions" / f"{op_id}.json"
            if not op_path.exists():
                skipped_ops += 1
                continue

            op_data = json.loads(op_path.read_text())
            text = get_opinion_text(op_data)

            case_name = entry.get("case_name", "Unknown")
            date_filed = entry.get("date_filed", "")
            cite_count = entry.get("cite_count", 0)
            citations = entry.get("citation", [])
            docket_number = entry.get("docket_number", "")

            # Scale importance by citation count (0.3 to 1.0)
            importance = min(0.3 + (cite_count / 50), 1.0)

            # Tags for filtering
            year = date_filed[:4] if date_filed else ""
            tags = ["opinion", "mccormick", "delaware-chancery"]
            if year:
                tags.append(year)

            title = f"{case_name}"
            if date_filed:
                title += f" ({date_filed})"

            node_id = await client.ensure_node(
                key=op_key,
                kind=KIND_OPINION,
                title=title,
                body=text if text else f"[No text available for {case_name}]",
                tags=tags,
                importance=importance,
                metadata={
                    "decision_date": date_filed,
                    "case_name": case_name,
                    "courtlistener_id": str(op_id),
                    "cite_count": cite_count,
                    "citation": "; ".join(citations) if citations else "",
                    "docket_number": docket_number,
                    "word_count": len(text.split()) if text else 0,
                },
            )

            # Create authored edge
            await client.ensure_edge(
                key=f"edge:authored:{op_id}",
                from_key="judge:mccormick",
                to_key=op_key,
                relation=REL_AUTHORED,
            )

            created_ops += 1
            if created_ops % 25 == 0:
                log(f"Created {created_ops} opinion nodes...")
                client.save()  # Periodic save

        log(f"Opinions: {created_ops} created, {skipped_ops} skipped")

        # ── 5. Create legal-case nodes from clusters ─────────────────────
        log("Creating legal-case nodes from clusters...")
        clusters_dir = CL_DIR / "clusters"
        created_cases = 0

        for cluster_path in clusters_dir.glob("*.json"):
            cluster = json.loads(cluster_path.read_text())
            cluster_id = cluster.get("id", cluster_path.stem)
            case_key = f"legal-case:cl-{cluster_id}"

            if client.id_map.has(case_key):
                continue

            case_name = cluster.get("case_name", "Unknown")
            date_filed = cluster.get("date_filed", "")
            year = date_filed[:4] if date_filed else ""

            await client.ensure_node(
                key=case_key,
                kind=KIND_LEGAL_CASE,
                title=case_name,
                body=f"Case: {case_name}\nFiled: {date_filed}\nCourt: Delaware Court of Chancery",
                tags=["legal-case", "mccormick", "delaware-chancery"] + ([year] if year else []),
                importance=0.5,
                metadata={"date_filed": date_filed, "cluster_id": str(cluster_id)},
            )

            # heard_by edge
            await client.ensure_edge(
                key=f"edge:heard_by:cl-{cluster_id}",
                from_key=case_key,
                to_key="judge:mccormick",
                relation=REL_HEARD_BY,
            )

            created_cases += 1

        log(f"Legal-case nodes: {created_cases} created")

        # ── 6. Create citation edges ─────────────────────────────────────
        log("Creating citation edges...")
        citations_path = CL_DIR / "citations.json"
        created_cites = 0

        if citations_path.exists():
            citations = json.loads(citations_path.read_text())
            for cite in citations:
                from_id = cite["from_opinion_id"]
                to_id = cite["to_opinion_id"]
                from_key = f"opinion:{from_id}"
                to_key = f"opinion:{to_id}"
                edge_key = f"edge:cite:{from_id}:{to_id}"

                if client.id_map.has(edge_key):
                    continue

                # Only create if both endpoints exist in our graph
                result = await client.ensure_edge(
                    key=edge_key,
                    from_key=from_key,
                    to_key=to_key,
                    relation=REL_CITED_APPROVINGLY,
                    weight=0.5,  # Lower weight, will be refined in Pass 2
                )
                if result:
                    created_cites += 1

            log(f"Citation edges: {created_cites} created")

        # ── Save ─────────────────────────────────────────────────────────
        client.save()
        log("=" * 50)
        log("Ingestion complete!")

        stats = await client.stats()
        log(f"Cortex stats: {json.dumps(stats, indent=2)}")

    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
