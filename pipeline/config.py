"""Shared configuration for the judge-intel pipeline."""

from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CL_DIR = DATA_DIR / "courtlistener"
EXTRACTIONS_DIR = DATA_DIR / "extractions"
ID_MAP_PATH = DATA_DIR / "id_map.json"
PIPELINE_STATE_PATH = DATA_DIR / "pipeline_state.json"

CASE_FILES_DIR = Path.home() / "original-docs"
# Fallback if symlink doesn't exist
if not CASE_FILES_DIR.exists():
    CASE_FILES_DIR = Path.home() / "Downloads" / "Original docs"

# ── Cortex ────────────────────────────────────────────────────────────────────
CORTEX_URL = "http://localhost:9091"
SOURCE_AGENT = "judge-pipeline"

# ── CourtListener ─────────────────────────────────────────────────────────────
COURTLISTENER_BASE = "https://www.courtlistener.com/api/rest/v4"
COURTLISTENER_TOKEN = "e48f45422681333a1000d1ad53868214024344b1"
CL_RATE_LIMIT = 0.5  # seconds between requests

# ── Node kinds (hyphens, lowercase) ──────────────────────────────────────────
KIND_JUDGE = "judge"
KIND_OPINION = "opinion"
KIND_LEGAL_CASE = "legal-case"
KIND_INSTITUTION = "institution"
KIND_OPINION_ANALYSIS = "opinion-analysis"
KIND_DOCTRINAL_POSITION = "doctrinal-position"
KIND_JUDGE_CORTEX = "judge-cortex"
KIND_CASE_DOCUMENT = "case-document"
KIND_DEPONENT = "deponent"
KIND_CASE_ISSUE = "case-issue"

# ── Edge relations (underscores, lowercase) ──────────────────────────────────
REL_AUTHORED = "authored"
REL_CITED_APPROVINGLY = "cited_approvingly"
REL_CITED_DISTINGUISHING = "cited_distinguishing"
REL_CITED_DISAGREEING = "cited_disagreeing"
REL_CITED_NARROW = "cited_narrow"
REL_EDUCATED_AT = "educated_at"
REL_PRACTICED_AT = "practiced_at"
REL_HAS_ANALYSIS = "has_analysis"
REL_HOLDS_POSITION = "holds_position"
REL_HAS_CORTEX = "has_cortex"
REL_HEARD_BY = "heard_by"
REL_CONTAINS_DOCUMENT = "contains_document"
REL_TESTIFIED = "testified"
REL_RAISES_ISSUE = "raises_issue"
REL_ADDRESSES_ISSUE = "addresses_issue"
