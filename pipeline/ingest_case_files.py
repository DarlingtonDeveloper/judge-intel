"""Ingest Desktop Metal v. Nano Dimension case files into Cortex.

Reads 807 .md files from ~/original-docs/ and creates:
- 1 legal-case node (Desktop Metal)
- 17 deponent nodes
- 5 case-issue nodes
- ~807 case-document nodes
- Edges: contains_document, testified, heard_by, raises_issue
"""

import asyncio
import json
import sys
from pathlib import Path

import yaml

from config import (
    CASE_FILES_DIR,
    CORTEX_URL,
    KIND_CASE_DOCUMENT,
    KIND_CASE_ISSUE,
    KIND_DEPONENT,
    KIND_LEGAL_CASE,
    REL_CONTAINS_DOCUMENT,
    REL_HEARD_BY,
    REL_RAISES_ISSUE,
    REL_TESTIFIED,
)
from cortex_client import TrackedCortexClient

BODY_TRUNCATE_THRESHOLD = 500_000  # chars
BODY_TRUNCATE_TO = 50_000


def log(msg: str):
    print(f"[ingest-cases] {msg}", file=sys.stderr)


# ── Category derivation ──────────────────────────────────────────────────────

def derive_category(rel_path: Path) -> tuple[str, str]:
    """Derive (category, subcategory) from the relative file path."""
    parts = rel_path.parts

    if not parts:
        return "unknown", ""

    top = parts[0]

    if top == "Depositions":
        if len(parts) >= 3 and "Exhibit" in parts[-2]:
            return "deposition-exhibit", ""
        return "deposition-transcript", ""

    if top == "Board Minutes":
        return "board-minutes", ""

    if top == "CFIUS":
        return "cfius", ""

    if top.startswith("Docket"):
        return "docket", ""

    if top == "Experts":
        if len(parts) >= 2:
            sub = parts[1]
            if sub == "DM":
                return "expert-report", "expert-dm"
            elif sub == "Nano":
                return "expert-report", "expert-nano"
        return "expert-report", ""

    if top == "Hearing Transcripts":
        return "hearing-transcript", ""

    if top == "Key Documents":
        if len(parts) >= 2 and "Merger" in parts[1]:
            return "merger-agreement", ""
        return "key-document", ""

    return "unknown", ""


def derive_deponent(rel_path: Path) -> str:
    """Extract deponent name from Depositions path."""
    parts = rel_path.parts
    if len(parts) >= 2 and parts[0] == "Depositions":
        # Deponent folder is the second part, e.g. "Fulop, Ric (2025.02.19)"
        # Strip the date portion
        name = parts[1]
        # Remove date in parens like "(2025.02.19)"
        paren_idx = name.rfind("(")
        if paren_idx > 0:
            name = name[:paren_idx].strip()
        return name
    return ""


def assign_relevance_tier(category: str, deponent: str) -> str:
    """Assign high/medium/low relevance tier for ghost_brief filtering."""
    high = {"expert-report", "deposition-transcript", "merger-agreement", "hearing-transcript"}
    medium = {"docket", "cfius", "key-document"}
    if category in high:
        return "high"
    if category in medium:
        return "medium"
    if category == "board-minutes":
        return "low"
    if category == "deposition-exhibit":
        # Key deponent exhibits are medium
        key_deponents = {"Stern", "Baharav", "Noguiera", "Fulop", "Cole"}
        if any(d in deponent for d in key_deponents):
            return "medium"
        return "low"
    return "low"


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse YAML frontmatter from a markdown file."""
    if not text.startswith("---"):
        return {}, text

    end = text.find("---", 3)
    if end == -1:
        return {}, text

    body = text[end + 3:].lstrip("\n")
    try:
        fm = yaml.safe_load(text[3:end])
        if not isinstance(fm, dict):
            return {}, body
        # Convert any non-string date values back to strings
        for k in ("date",):
            if k in fm and not isinstance(fm[k], str):
                fm[k] = str(fm[k])
        return fm, body
    except (yaml.YAMLError, ValueError):
        return {}, body


# ── Key people ────────────────────────────────────────────────────────────────

DEPONENT_ROLES = {
    "Fulop, Ric": ("DM CEO/Founder", "dm"),
    "Stern, Yoav": ("Nano CEO", "nano"),
    "Noguiera, Tom": ("Nano director, 30(b)(6) designee", "nano"),
    "Pinchas, Tomer": ("Nano executive", "nano"),
    "Baharav, Ofir": ("Nano executive", "nano"),
    "Nedivi, Zivi": ("Nano executive", "nano"),
    "Kopa, Jeffrey": ("Nano representative", "nano"),
    "Cole, Jason": ("DM executive", "dm"),
    "Jordan, Michael": ("DM board member", "dm"),
    "Kelley, Brian": ("DM board member", "dm"),
    "Austin, Yvette": ("DM board/executive", "dm"),
    "Wall, Christopher": ("DM counsel/advisor", "dm"),
    "Solomon, Steven": ("Expert", "expert"),
    "Lederman, Julien": ("Expert", "expert"),
    "Hamdani, Assaf": ("Expert", "expert"),
    "Kastiel, Kobi": ("Expert", "expert"),
    "Chiu-Rothell, Joyous": ("Advisor", "other"),
}

CASE_ISSUES = [
    "Breach of Hell-or-High-Water / Efforts-Based Regulatory Covenant (Section 6.7)",
    "Material Adverse Effect Defence",
    "Breach of Interim Operating Covenants",
    "Specific Performance as Remedy",
    "CFIUS Withdrawal and Refile — Deliberate Stalling",
]


# ── Main ──────────────────────────────────────────────────────────────────────

async def main():
    client = TrackedCortexClient(CORTEX_URL)

    if not await client.health():
        log("ERROR: Cortex server not reachable at " + CORTEX_URL)
        sys.exit(1)
    log("Cortex server connected")

    try:
        # ── 1. Create Desktop Metal legal-case node ──────────────────────
        log("Creating Desktop Metal case node...")
        case_body = """Desktop Metal, Inc. v. Nano Dimension Ltd., C.A. No. 2024-1303-KSJM (Del. Ch.)

PARTIES:
- Desktop Metal (DM): Plaintiff, US-based 3D printing / additive manufacturing company
- Nano Dimension (Nano): Defendant, Israeli-headquartered electronics 3D printing company

THE DEAL:
$5.50/share all-cash merger (~$183M). Merger Agreement signed July 2, 2024 after 73+ drafts
negotiated between Latham & Watkins (for DM) and Greenberg Traurig (for Nano) from April-July 2024.

SECTION 6.7 — HELL OR HIGH WATER:
CFIUS approval risk allocated to Nano, requiring "reasonable best efforts" and "all action necessary"
to obtain approval, including accepting any mitigation measures that don't affect more than 10% of
DM's revenue.

WHAT WENT WRONG:
- Murchinson activist takeover of Nano board (by Dec 16, 2024, board entirely Murchinson-controlled)
- Alleged CFIUS foot-dragging: withdrawal and refile of Joint Voluntary Notice (Nov 2024)
- Competing acquisition: Nano announced Markforged deal (Oct 28, 2024)
- DM's deteriorating finances: claimed it "will not survive to see consummation of the Merger"

DM'S CLAIMS:
- Specific performance compelling Nano to close
- Breach of efforts covenant (Section 6.7)
- Injunctive and declaratory relief

NANO'S DEFENCES:
- Material Adverse Effect (DM's financial deterioration)
- Breach of interim operating covenants by DM
- Breach of information rights (Section 6.5)

KEY FACTUAL DISPUTES:
- Who directed the CFIUS withdrawal/refile?
- Was Nano deliberately stalling?
- Did the Murchinson takeover motivate the delay?
- Does DM's financial distress constitute an MAE?

KEY DEPONENTS:
- Yoav Stern (Nano CEO) — contradicted by Baharav on CFIUS
- Ofir Baharav (Nano exec) — key witness on CFIUS timeline
- Tom Noguiera (Nano 30(b)(6) designee) — 117 exhibits
- Ric Fulop (DM CEO)
- Jason Cole (DM exec)

TRIAL: February 24-25, 2025 before Chancellor McCormick
OUTCOME: McCormick ordered specific performance — Nano must obtain CFIUS approval within 48 hours
and close. Merger closed April 2, 2025."""

        case_id = await client.ensure_node(
            key="legal-case:desktop-metal",
            kind=KIND_LEGAL_CASE,
            title="Desktop Metal, Inc. v. Nano Dimension Ltd., C.A. No. 2024-1303 (Del. Ch.)",
            body=case_body,
            tags=["legal-case", "desktop-metal", "nano-dimension", "mccormick",
                  "specific-performance", "busted-deal", "cfius", "2024"],
            importance=1.0,
            metadata={
                "docket_number": "C.A. No. 2024-1303-KSJM",
                "court": "Delaware Court of Chancery",
                "judge": "Chancellor McCormick",
                "filed": "2024-12-16",
                "trial_date": "2025-02-24",
                "status": "specific performance ordered 2025-03-24",
            },
        )
        log(f"Case node: {case_id}")

        # heard_by edge
        if client.id_map.has("judge:mccormick"):
            await client.ensure_edge(
                key="edge:dm-heard-by",
                from_key="legal-case:desktop-metal",
                to_key="judge:mccormick",
                relation=REL_HEARD_BY,
            )

        # ── 2. Create deponent nodes ─────────────────────────────────────
        log("Creating deponent nodes...")
        for name, (role, party) in DEPONENT_ROLES.items():
            await client.ensure_node(
                key=f"deponent:{name}",
                kind=KIND_DEPONENT,
                title=name,
                body=f"{name} — {role}",
                tags=["deponent", "desktop-metal", party],
                importance=0.8,
                metadata={"role": role, "party": party},
            )
        log(f"Created {len(DEPONENT_ROLES)} deponent nodes")

        # ── 3. Create case-issue nodes ───────────────────────────────────
        log("Creating case-issue nodes...")
        for issue in CASE_ISSUES:
            slug = issue.lower().replace(" ", "-")[:60]
            await client.ensure_node(
                key=f"case-issue:{slug}",
                kind=KIND_CASE_ISSUE,
                title=issue,
                body=issue,
                tags=["case-issue", "desktop-metal"],
                importance=0.8,
            )
            await client.ensure_edge(
                key=f"edge:raises:{slug}",
                from_key="legal-case:desktop-metal",
                to_key=f"case-issue:{slug}",
                relation=REL_RAISES_ISSUE,
            )
        log(f"Created {len(CASE_ISSUES)} case-issue nodes")

        # ── 4. Discover and ingest case files ────────────────────────────
        if not CASE_FILES_DIR.exists():
            log(f"ERROR: Case files dir not found: {CASE_FILES_DIR}")
            sys.exit(1)

        all_md_files = sorted(CASE_FILES_DIR.rglob("*.md"))
        # Filter out CLAUDE.md files
        all_md_files = [f for f in all_md_files if f.name != "CLAUDE.md"]
        log(f"Found {len(all_md_files)} .md files")

        created = 0
        skipped = 0

        for filepath in all_md_files:
            rel_path = filepath.relative_to(CASE_FILES_DIR)
            doc_key = f"case-doc:{rel_path}"

            if client.id_map.has(doc_key):
                skipped += 1
                continue

            # Read and parse
            text = filepath.read_text(errors="replace")
            fm, body = parse_frontmatter(text)

            # Derive metadata
            category, subcategory = derive_category(rel_path)
            deponent = derive_deponent(rel_path)
            tier = assign_relevance_tier(category, deponent)
            date = fm.get("date", "")
            pages = fm.get("pages", 0)
            doc_type = fm.get("doc_type", "")
            source_filename = fm.get("source_filename", filepath.name)

            # Truncate large bodies
            truncated = False
            if len(body) > BODY_TRUNCATE_THRESHOLD:
                body = body[:BODY_TRUNCATE_TO]
                truncated = True

            # Importance by tier
            importance = {"high": 0.8, "medium": 0.5, "low": 0.3}.get(tier, 0.3)

            # Tags for filtering
            tags = ["case-document", "desktop-metal", category]
            if deponent:
                # Normalize deponent name for tag
                dep_tag = deponent.lower().replace(",", "").replace(" ", "-")
                tags.append(dep_tag)
            year = str(date)[:4] if date else ""
            if year:
                tags.append(year)

            meta = {
                "category": category,
                "subcategory": subcategory,
                "deponent": deponent,
                "date": str(date),
                "pages": pages,
                "doc_type": doc_type,
                "source_filename": source_filename,
                "source_path": str(rel_path),
                "relevance_tier": tier,
                "body_truncated": truncated,
            }

            await client.ensure_node(
                key=doc_key,
                kind=KIND_CASE_DOCUMENT,
                title=source_filename or filepath.stem,
                body=body,
                tags=tags,
                importance=importance,
                metadata=meta,
            )

            # contains_document edge
            await client.ensure_edge(
                key=f"edge:contains:{rel_path}",
                from_key="legal-case:desktop-metal",
                to_key=doc_key,
                relation=REL_CONTAINS_DOCUMENT,
            )

            # testified edge for deposition transcripts
            if category == "deposition-transcript" and deponent:
                dep_key = f"deponent:{deponent}"
                if client.id_map.has(dep_key):
                    await client.ensure_edge(
                        key=f"edge:testified:{rel_path}",
                        from_key=dep_key,
                        to_key=doc_key,
                        relation=REL_TESTIFIED,
                    )

            created += 1
            if created % 50 == 0:
                log(f"Ingested {created} documents...")
                client.save()

        log(f"Documents: {created} created, {skipped} skipped")

        # ── Save ─────────────────────────────────────────────────────────
        client.save()
        log("=" * 50)
        log("Case file ingestion complete!")

        stats = await client.stats()
        log(f"Cortex stats: {json.dumps(stats, indent=2)}")

    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
