"""Secrets live in the pass store (D58); .env holds non-secret config only.

Injects pass-stored secrets into os.environ unless already set. Call only
from processes that need the secret (Neo4j consumers); fetch-only paths must
not require gpg at import time.
"""
from __future__ import annotations

import os
import subprocess

PASS_ENTRIES = {
    "NEO4J_PASSWORD": "ecfs/neo4j_password",
    "ECFS_API_KEY": "ecfs/api_key",
    "BEDROCK_API_KEY": "aws/bedrock_inference_key",
}


def load(entries=None):
    """Set missing env vars from pass. Loud failure if the store is unreadable."""
    for env_var, pass_path in (entries or PASS_ENTRIES).items():
        if os.environ.get(env_var):
            continue
        try:
            result = subprocess.run(
                ["pass", "show", pass_path],
                capture_output=True, text=True, timeout=60, check=True)
        except Exception as exc:
            raise RuntimeError(
                f"secret {pass_path} unavailable from pass: {exc}. "
                f"Fix the pass store or export {env_var} directly.") from exc
        value = result.stdout.rstrip("\n")
        if value:
            os.environ[env_var] = value
