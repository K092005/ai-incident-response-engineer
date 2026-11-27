"""Central paths and settings. Everything that differs between machines is an
environment variable; everything else is a constant documented here."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIPELINE_DIR = ROOT / "dataset_pipeline"
PIPELINE_CONFIG = PIPELINE_DIR / "config"
PROCESSED_DIR = PIPELINE_DIR / "data" / "processed"
COMBINED_DIR = PIPELINE_DIR / "data" / "combined"
SPLITS_DIR = PIPELINE_DIR / "data" / "evaluation"
TOPOLOGY_CONFIG_DIR = PIPELINE_CONFIG / "topology"
PIPELINE_REPORTS = PIPELINE_DIR / "reports"

ARTIFACTS = Path(os.environ.get("AIOPS_ARTIFACTS", ROOT / "artifacts"))
CASE_STORE = ARTIFACTS / "case_store"
MODELS_DIR = ARTIFACTS / "models"
KB_INDEX_DIR = ARTIFACTS / "kb_index"
EVAL_DIR = ARTIFACTS / "eval"

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"

# --- database -------------------------------------------------------------
# SQLite by default so the system runs without a DB server. For MySQL:
#   DATABASE_URL=mysql+pymysql://user:password@localhost:3306/aiops
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{(ARTIFACTS / 'aiops.db').as_posix()}")

# --- LLM ------------------------------------------------------------------
# With no key the agent uses the deterministic template explainer.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
LLM_MODEL = os.environ.get("AIOPS_LLM_MODEL", "claude-opus-5-5")
LLM_DISABLED = os.environ.get("AIOPS_LLM_DISABLED", "").lower() in {"1", "true", "yes"}

# --- embeddings -------------------------------------------------------------
EMBEDDING_MODEL = os.environ.get("AIOPS_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

# --- authentication / web security ----------------------------------------
def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        raise SystemExit(f"environment variable {name} must be an integer")


SESSION_COOKIE = "aiops_session"
SESSION_HOURS = _env_int("AIOPS_SESSION_HOURS", 12)                 # absolute lifetime of a sign-in
SESSION_IDLE_MINUTES = _env_int("AIOPS_SESSION_IDLE_MINUTES", 120)  # signed out after this much inactivity
# Secure cookies are only sent over HTTPS; set AIOPS_COOKIE_SECURE=1 whenever the API is behind HTTPS.
COOKIE_SECURE = os.environ.get("AIOPS_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}
LOGIN_MAX_FAILURES = _env_int("AIOPS_LOGIN_MAX_FAILURES", 5)        # per account + client address
LOGIN_WINDOW_MINUTES = _env_int("AIOPS_LOGIN_WINDOW_MINUTES", 15)
PASSWORD_MIN_LENGTH = 10
MAX_BODY_BYTES = 64 * 1024                                         # largest JSON body the API accepts

# --- projects workspace (P13) --------------------------------------------
PROJECTS_DIR = ARTIFACTS / "projects"                               # <PRJ-id>/files/<FIL-id>, never user file names
UPLOAD_MAX_BYTES = _env_int("AIOPS_UPLOAD_MAX_MB", 512) * 1024 * 1024  # one uploaded file (largest real dataset: 480 MB)
IMAGE_MAX_BYTES = 2 * 1024 * 1024                                  # project cover image
DOC_MAX_BYTES = 2 * 1024 * 1024                                    # one documentation save (JSON body)
PROFILE_EXACT_MAX_BYTES = 100 * 1024 * 1024                        # above this, CSV row counts are estimated
# The dashboard dev server proxies /api, so cross-origin access is normally not needed.
CORS_ORIGINS = [o.strip() for o in os.environ.get(
    "AIOPS_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]

# --- detection --------------------------------------------------------------
DETECT_STEP_SEC = 10          # resolution used by the detectors
WARMUP_SEC = 240              # first 4 min of every case = reference ("normal") window
RCA_STEP_SEC = 60             # resolution used for RCA features and the dashboard

SPLITS = ("train", "val", "test")

for _d in (ARTIFACTS, CASE_STORE, MODELS_DIR, KB_INDEX_DIR, EVAL_DIR, PROJECTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
