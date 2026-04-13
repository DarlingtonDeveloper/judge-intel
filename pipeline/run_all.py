"""Orchestrator: runs the automated pipeline phases in sequence.

Phase 1: acquire.py (CourtListener pull)
Phase 2: ingest_courtlistener.py (CourtListener → Cortex)
Phase 3: ingest_case_files.py (case files → Cortex)

LLM passes (4-8) are done manually through Claude Code.
After those, run write_extractions.py to push results to Cortex.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

from config import CL_DIR, CORTEX_URL, DATA_DIR, PIPELINE_STATE_PATH

PIPELINE_DIR = Path(__file__).parent


def log(msg: str):
    print(f"[pipeline] {msg}", file=sys.stderr)


def run_script(name: str, script: str):
    """Run a pipeline script and record timing."""
    log(f"Starting {name}...")
    start = time.time()
    result = subprocess.run(
        [sys.executable, str(PIPELINE_DIR / script)],
        cwd=str(PIPELINE_DIR),
    )
    elapsed = time.time() - start
    log(f"{name} {'completed' if result.returncode == 0 else 'FAILED'} in {elapsed:.1f}s")
    return result.returncode == 0


def load_state() -> dict:
    if PIPELINE_STATE_PATH.exists():
        return json.loads(PIPELINE_STATE_PATH.read_text())
    return {}


def save_state(state: dict):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PIPELINE_STATE_PATH.write_text(json.dumps(state, indent=2))


def check_cortex():
    """Check if Cortex server is running."""
    import httpx
    try:
        resp = httpx.get(f"{CORTEX_URL}/health", timeout=5)
        return resp.status_code == 200
    except Exception:
        return False


def main():
    state = load_state()
    log("Judge Intelligence Pipeline — Automated Phases")
    log("=" * 50)

    # Phase 1: Acquire CourtListener data
    if state.get("acquire_done"):
        log("Phase 1 (acquire): already done, skipping")
    else:
        ok = run_script("Phase 1: CourtListener acquisition", "acquire.py")
        if ok:
            state["acquire_done"] = True
            save_state(state)
        else:
            log("Phase 1 failed. Fix and re-run.")
            sys.exit(1)

    # Check Cortex is running before ingestion phases
    if not check_cortex():
        log("")
        log("Cortex server is NOT running.")
        log("Start it with:")
        log(f"  ~/cortex/target/release/cortex serve --config {Path(__file__).parent.parent / 'cortex.toml'}")
        log("")
        sys.exit(1)

    # Phase 2: Ingest CourtListener data
    if state.get("ingest_cl_done"):
        log("Phase 2 (ingest CourtListener): already done, skipping")
    else:
        ok = run_script("Phase 2: CourtListener ingestion", "ingest_courtlistener.py")
        if ok:
            state["ingest_cl_done"] = True
            save_state(state)
        else:
            log("Phase 2 failed. Fix and re-run.")
            sys.exit(1)

    # Phase 3: Ingest case files
    if state.get("ingest_cases_done"):
        log("Phase 3 (ingest case files): already done, skipping")
    else:
        ok = run_script("Phase 3: Case file ingestion", "ingest_case_files.py")
        if ok:
            state["ingest_cases_done"] = True
            save_state(state)
        else:
            log("Phase 3 failed. Fix and re-run.")
            sys.exit(1)

    log("")
    log("=" * 50)
    log("Automated phases complete!")
    log("")
    log("Next steps (manual, via Claude Code):")
    log("  4. Extract opinion intelligence (Claude Code reads opinions, saves to data/extractions/)")
    log("  5. Classify citations")
    log("  6. Temporal analysis")
    log("  7. Synthesise McCormick cortex profile")
    log("  8. Adversarial validation")
    log("  9. Run: python write_extractions.py  (push extraction data to Cortex)")


if __name__ == "__main__":
    main()
