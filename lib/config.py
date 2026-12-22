"""ECFS graph config: thresholds, schema versions, paths, endpoint bases.

Single mapping/param module per plan ("one mapping module; raw cache
re-mappable"). Change norm_version whenever hashing/normalization changes —
stored on every Filing/Filer so re-runs re-derive from cache.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load non-secret local overrides (e.g. ECFS_LLM_URL) for every importer.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# --- layout ---
CODE_ROOT = Path(os.environ.get("ECFS_CODE_ROOT", Path(__file__).resolve().parents[1]))
DATA_ROOT = Path(os.environ.get("ECFS_DATA_ROOT", "/mnt/data/_ECFS_"))
RAW_ROOT = DATA_ROOT / "raw"          # append-only date/source partitioned
NEO4J_ROOT = DATA_ROOT / "neo4j"
BACKUP_ROOT = DATA_ROOT / "backups"
LOG_ROOT = DATA_ROOT / "logs"
PROBE_ROOT = RAW_ROOT / "probe"

# --- ECFS API (NOTES.md D2/D5) ---
ECFS_KEYLESS_BASE = "https://ecfsapi.fcc.gov"          # no api_key
ECFS_KEYED_BASE = "https://publicapi.fcc.gov/ecfs"     # +api_key= param
_key_cache: list[str] = []


def ecfs_api_key() -> str:
    """Registered key: env override, else pass `ecfs/api_key` (D58). Empty if
    unavailable — callers fall back to the keyless gateway (D3)."""
    if os.environ.get("ECFS_API_KEY"):
        return os.environ["ECFS_API_KEY"]
    if not _key_cache:
        from lib.secrets import load
        try:
            load({"ECFS_API_KEY": "ecfs/api_key"})
        except RuntimeError:
            pass
        _key_cache.append(os.environ.get("ECFS_API_KEY", ""))
    return _key_cache[0]


def ecfs_url(path: str) -> str:
    """Keyed URL when enabled (ECFS_USE_KEYED != "0") and the key resolves;
    else keyless. Never log the result — fetch() redacts api_key (D59)."""
    key = ecfs_api_key() if os.environ.get("ECFS_USE_KEYED", "1") != "0" else ""
    if key:
        sep = "&" if "?" in path else "?"
        return f"{ECFS_KEYED_BASE}{path}{sep}api_key={key}"
    return f"{ECFS_KEYLESS_BASE}{path}"

# --- truth spine ---
FR_API = "https://www.federalregister.gov/api/v1"
ECFR_API = "https://www.ecfr.gov/api/versioner/v1"

# --- fetching discipline ---
PAGE_LIMIT = 100            # server-side page size for search endpoints
DOWNLOADPLAN_CALL_LIMIT = 10000  # per-bucket max limit used when paging buckets
FETCH_RETRIES = 4
FETCH_BACKOFF = 2.0

# --- campaign rules (plan: Campaign nodes) ---
CAMPAIGN_TEXT_THRESHOLD_DEFAULT = 25   # per-docket configurable override
NORM_VERSION = "2"                     # bump when hashing/normalization changes (v2: PLLC + dotted suffixes)

TEXT_HASH_SPEC_VERSION = "1"           # NFKC, strip ctrl, lower, ws-collapse,
                                       # punct-variant fold, sha256; no punct strip

# --- Neo4j ---
NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.environ.get("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "")

# --- starter dockets (6 existing from /mnt/data corpus work + computed top-N) ---
KNOWN_DOCKETS = ["03-185", "15-137", "12-268", "12-269", "14-252", "17-108", "02-278", "24-626"]
TOP_N_FILL = 50            # computed at task 5 from Tier 1 (filing-count rank)
EXCLUDE_FILING_CAP = 1_000_000  # >~1M-filing monsters excluded until campaign probe

# --- V2 graph enrichment (D53) ---
ENRICH_ROOT = DATA_ROOT / "enrichment"
GOLD_ROOT = DATA_ROOT / "gold"
RF_HEALTH_EXCLUSIONS_PATH = CODE_ROOT / "rf_health_nuts.yaml"
# Old :8009 model (qwen4-35b-a3b-fp8-abliterated) decommissioned 2026-12-20.
# LLM_URL = os.environ.get("ECFS_LLM_URL", "http://localhost:8009/v1/chat/completions")
# LLM_MODEL = os.environ.get("ECFS_LLM_MODEL", "qwen4-35b-a3b-fp8-abliterated")
LLM_URL = os.environ.get("ECFS_LLM_URL", "http://localhost:8011/v1/chat/completions")
LLM_MODEL = os.environ.get("ECFS_LLM_MODEL", "nemochonk-nano-95b")
LLM_PROVIDER = os.environ.get("ECFS_LLM_PROVIDER", "openai").lower()
LLM_API_KEY = os.environ.get("ECFS_LLM_API_KEY", "")
BEDROCK_MODEL_ID = os.environ.get("ECFS_BEDROCK_MODEL_ID", "us.amazon.ergo-1.0")
BEDROCK_REGION = (os.environ.get("ECFS_BEDROCK_REGION")
                  or os.environ.get("AWS_REGION")
                  or os.environ.get("AWS_DEFAULT_REGION")
                  or "us-east-2")
BEDROCK_API_KEY = os.environ.get("BEDROCK_API_KEY", "")
LLM_LABEL = BEDROCK_MODEL_ID if LLM_PROVIDER == "bedrock" else LLM_MODEL
EMBED_URL = os.environ.get("ECFS_EMBED_URL", "http://localhost:8003/v1/embeddings")
EMBED_MODEL = os.environ.get("ECFS_EMBED_MODEL", "dunzhang/stella_en_1.5B_v5")
QDRANT_URL = os.environ.get("ECFS_QDRANT_URL", "http://localhost:6333")
RERANK_URL = os.environ.get("ECFS_RERANK_URL", "http://localhost:8004/v1/rerank")
RERANK_MODEL = os.environ.get("ECFS_RERANK_MODEL", "bge-reranker-large")
DOCS_COLLECTION = os.environ.get("ECFS_DOCS_COLLECTION", "fcc_docs_trx")
COLLECTION_SUFFIX = os.environ.get("ECFS_COLLECTION_SUFFIX", "_trx")


def docket_collection(docket: str) -> str:
    base = "fcc_" + docket.replace("-", "_").replace(".", "_")
    return base + COLLECTION_SUFFIX
