"""Pull all Chancellor McCormick opinions from CourtListener.

Strategy: Use the search API to find all opinions where judge="McCormick"
at court=delch (Delaware Chancery), then fetch full text via the opinions
REST endpoint.

Caches all raw JSON to data/courtlistener/. Safe to re-run — skips existing files.
Rate-limited to 0.5s between requests.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

from config import CL_DIR, CL_RATE_LIMIT, COURTLISTENER_BASE, COURTLISTENER_TOKEN

# ── Directories ───────────────────────────────────────────────────────────────
OPINIONS_DIR = CL_DIR / "opinions"
CLUSTERS_DIR = CL_DIR / "clusters"
SEARCH_DIR = CL_DIR / "search_pages"
DOCKETS_DIR = CL_DIR / "dockets"

for d in [OPINIONS_DIR, CLUSTERS_DIR, SEARCH_DIR, DOCKETS_DIR]:
    d.mkdir(parents=True, exist_ok=True)


def log(msg: str):
    print(f"[acquire] {msg}", file=sys.stderr)


class CourtListenerClient:
    def __init__(self):
        self.client = httpx.AsyncClient(
            base_url=COURTLISTENER_BASE,
            headers={"Authorization": f"Token {COURTLISTENER_TOKEN}"},
            timeout=60.0,
            follow_redirects=True,
        )
        self._last_request = 0.0

    async def close(self):
        await self.client.aclose()

    async def _rate_limit(self):
        elapsed = time.monotonic() - self._last_request
        if elapsed < CL_RATE_LIMIT:
            await asyncio.sleep(CL_RATE_LIMIT - elapsed)
        self._last_request = time.monotonic()

    async def get(self, url: str, params: dict | None = None) -> dict:
        await self._rate_limit()
        resp = await self.client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()

    async def get_cached(self, url: str, cache_path: Path, params: dict | None = None) -> dict:
        if cache_path.exists():
            return json.loads(cache_path.read_text())
        data = await self.get(url, params)
        cache_path.write_text(json.dumps(data, indent=2))
        return data


# ── Step 1: Search for all McCormick opinions ────────────────────────────────

async def search_all_opinions(cl: CourtListenerClient) -> list[dict]:
    """Use the v4 search API to find all McCormick opinions at Delaware Chancery.

    Returns a list of search result objects (not full opinions — those come later).
    """
    all_results = []
    page = 1
    cursor = None

    while True:
        cache = SEARCH_DIR / f"page_{page}.json"

        if cache.exists():
            data = json.loads(cache.read_text())
        else:
            params = {
                "type": "o",
                "court": "delch",
                "judge": "McCormick",
                "page_size": 20,
            }
            if cursor:
                # Use cursor-based pagination — next URL includes cursor
                data = await cl.get(cursor)
            else:
                data = await cl.get("/search/", params=params)
            cache.write_text(json.dumps(data, indent=2))

        results = data.get("results", [])
        log(f"Search page {page}: {len(results)} results")
        all_results.extend(results)

        next_url = data.get("next")
        if not next_url or not results:
            break
        cursor = next_url
        page += 1

    log(f"Total search results: {len(all_results)}")
    return all_results


# ── Step 2: Fetch full opinion text ──────────────────────────────────────────

async def fetch_full_opinions(cl: CourtListenerClient, search_results: list[dict]) -> int:
    """For each search result, fetch the full opinion via REST API."""
    fetched = 0

    for result in search_results:
        opinions = result.get("opinions", [])
        for op in opinions:
            op_id = op.get("id")
            if not op_id:
                continue

            cache = OPINIONS_DIR / f"{op_id}.json"
            if cache.exists():
                continue

            try:
                data = await cl.get(f"/opinions/{op_id}/")
                cache.write_text(json.dumps(data, indent=2))
                fetched += 1

                if fetched % 20 == 0:
                    log(f"Fetched {fetched} full opinions...")
            except httpx.HTTPStatusError as e:
                log(f"Failed to fetch opinion {op_id}: {e.response.status_code}")

    log(f"Fetched {fetched} new full opinions")
    return fetched


# ── Step 3: Fetch cluster (case) metadata ────────────────────────────────────

async def fetch_clusters(cl: CourtListenerClient, search_results: list[dict]) -> int:
    """Fetch cluster metadata for each unique case."""
    fetched = 0
    seen = set()

    for result in search_results:
        cluster_id = result.get("cluster_id")
        if not cluster_id or cluster_id in seen:
            continue
        seen.add(cluster_id)

        cache = CLUSTERS_DIR / f"{cluster_id}.json"
        if cache.exists():
            continue

        try:
            data = await cl.get(f"/clusters/{cluster_id}/")
            cache.write_text(json.dumps(data, indent=2))
            fetched += 1
        except httpx.HTTPStatusError as e:
            log(f"Failed to fetch cluster {cluster_id}: {e.response.status_code}")

    log(f"Fetched {fetched} new clusters (from {len(seen)} unique)")
    return fetched


# ── Step 4: Extract citation data ────────────────────────────────────────────

def extract_citations(opinions_dir: Path) -> list[dict]:
    """Read all cached full opinions and extract citation links."""
    citations = []

    for path in opinions_dir.glob("*.json"):
        data = json.loads(path.read_text())
        op_id = data.get("id", path.stem)
        cited = data.get("opinions_cited", [])

        for cited_url in cited:
            if isinstance(cited_url, str):
                # Extract ID from URL like /api/rest/v4/opinions/12345/
                parts = cited_url.rstrip("/").split("/")
                cited_id = parts[-1]
            else:
                cited_id = str(cited_url)

            citations.append({
                "from_opinion_id": str(op_id),
                "to_opinion_id": cited_id,
            })

    citations_path = CL_DIR / "citations.json"
    citations_path.write_text(json.dumps(citations, indent=2))
    log(f"Extracted {len(citations)} citation links from {len(list(opinions_dir.glob('*.json')))} opinions")
    return citations


# ── Step 5: Fetch dockets for key cases ──────────────────────────────────────

async def fetch_key_dockets(cl: CourtListenerClient):
    key_cases = [
        ("snow-phipps", "Snow Phipps"),
        ("twitter-musk", "Twitter Musk"),
        ("tornetta-musk", "Tornetta Musk"),
        ("desktop-metal", "Desktop Metal"),
    ]

    for slug, query in key_cases:
        cache = DOCKETS_DIR / f"{slug}.json"
        if cache.exists():
            continue
        try:
            data = await cl.get("/search/", params={
                "type": "o",
                "court": "delch",
                "q": query,
                "page_size": 5,
            })
            cache.write_text(json.dumps(data, indent=2))
            log(f"Docket search '{slug}': {len(data.get('results', []))} results")
        except httpx.HTTPStatusError as e:
            log(f"Docket search '{slug}': failed ({e.response.status_code})")


# ── Step 6: Build summary index ──────────────────────────────────────────────

def build_index(search_results: list[dict]) -> dict:
    """Build a summary index of all opinions for quick reference."""
    index = {
        "judge": "Chancellor Kathaleen McCormick",
        "court": "Delaware Court of Chancery",
        "court_id": "delch",
        "total_opinions": len(search_results),
        "opinions": [],
    }

    for r in search_results:
        for op in r.get("opinions", []):
            index["opinions"].append({
                "opinion_id": op.get("id"),
                "cluster_id": r.get("cluster_id"),
                "case_name": r.get("caseName", ""),
                "date_filed": r.get("dateFiled", ""),
                "citation": r.get("citation", []),
                "cite_count": r.get("citeCount", 0),
                "docket_number": r.get("docketNumber", ""),
            })

    index_path = CL_DIR / "index.json"
    index_path.write_text(json.dumps(index, indent=2))
    log(f"Built index: {len(index['opinions'])} opinions")
    return index


# ── Main ──────────────────────────────────────────────────────────────────────

async def main():
    cl = CourtListenerClient()
    try:
        log("Starting CourtListener data acquisition...")
        log(f"Target: Chancellor McCormick, Delaware Chancery")

        # Step 1: Search for all opinions
        search_results = await search_all_opinions(cl)

        # Step 2: Fetch full opinion texts
        await fetch_full_opinions(cl, search_results)

        # Step 3: Fetch cluster metadata
        await fetch_clusters(cl, search_results)

        # Step 4: Extract citations
        extract_citations(OPINIONS_DIR)

        # Step 5: Key dockets
        await fetch_key_dockets(cl)

        # Step 6: Build index
        index = build_index(search_results)

        log("=" * 50)
        log("Acquisition complete!")
        log(f"  Total opinions: {index['total_opinions']}")
        log(f"  Full opinions cached: {len(list(OPINIONS_DIR.glob('*.json')))}")
        log(f"  Clusters cached: {len(list(CLUSTERS_DIR.glob('*.json')))}")
        log(f"  Data dir: {CL_DIR}")

    finally:
        await cl.close()


if __name__ == "__main__":
    asyncio.run(main())
