"""Neo4j connection helpers (read .env + pass secrets), schema installer."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

from lib.secrets import load as load_secrets

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
load_secrets({"NEO4J_PASSWORD": "ecfs/neo4j_password"})

NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.environ.get("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "")

_driver = None

def driver():
    global _driver
    if _driver is None:
        if not NEO4J_PASSWORD:
            raise RuntimeError("NEO4J_PASSWORD empty — fix the pass store "
                               "(ecfs/neo4j_password) or export it")
        _driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    return _driver

def run(cypher: str, **params):
    with driver().session() as s:
        return list(s.run(cypher, **params))

def run_write(cypher: str, **params):
    with driver().session() as s:
        return list(s.execute_write(lambda tx: list(tx.run(cypher, **params))))

SCHEMA = [
    # Node key constraints (uniqueness); Neo4j 5 syntax
    "CREATE CONSTRAINT proceeding_id IF NOT EXISTS FOR (p:Proceeding) REQUIRE p.bureau_id IS UNIQUE",
    "CREATE CONSTRAINT filing_id IF NOT EXISTS FOR (f:Filing) REQUIRE f.submission_id IS UNIQUE",
    "CREATE CONSTRAINT campaign_key IF NOT EXISTS FOR (c:Campaign) REQUIRE c.campaign_key IS UNIQUE",
    "CREATE CONSTRAINT filer_norm IF NOT EXISTS FOR (x:Filer) REQUIRE x.norm_key IS UNIQUE",
    "CREATE CONSTRAINT rulemaking_rin IF NOT EXISTS FOR (r:Rulemaking) REQUIRE r.key IS UNIQUE",
    "CREATE CONSTRAINT fr_doc IF NOT EXISTS FOR (d:Document) REQUIRE d.document_key IS UNIQUE",
    "CREATE CONSTRAINT rulesection IF NOT EXISTS FOR (s:RuleSection) REQUIRE s.ecfr_id IS UNIQUE",
    "CREATE CONSTRAINT statute IF NOT EXISTS FOR (t:Statute) REQUIRE t.usc_cite IS UNIQUE",
    "CREATE CONSTRAINT bureau_code IF NOT EXISTS FOR (b:Bureau) REQUIRE b.code IS UNIQUE",
    # Lookup indexes
    "CREATE INDEX filing_docket IF NOT EXISTS FOR (f:Filing) ON (f.docket)",
    "CREATE INDEX filing_date IF NOT EXISTS FOR (f:Filing) ON (f.date_received)",
    "CREATE INDEX filing_text_hash IF NOT EXISTS FOR (f:Filing) ON (f.text_hash)",
    "CREATE INDEX campaign_docket IF NOT EXISTS FOR (c:Campaign) ON (c.docket)",
    "CREATE INDEX fr_rin IF NOT EXISTS FOR (r:Rulemaking) ON (r.rin)",
    "CREATE INDEX doc_type IF NOT EXISTS FOR (d:Document) ON (d.doc_type)",
]

def install_schema():
    for stmt in SCHEMA:
        run(stmt)
    return len(SCHEMA)

if __name__ == "__main__":
    n = install_schema()
    print(f"schema ok: {n} constraints/indexes")
