"""Ontology-Based Query Checker (OBQC) for read-only ECFS Cypher queries (D77).

Implements Sequeda & Allemang's OBQC pattern (`docs/NORTH_STAR.md` §6):
validates agent-authored Cypher against the production ECFS ontology before
execution, returning concrete repair hints for:
  1. Write/mutation clauses (strictly forbidden — read-only contract).
  2. Archived v3 namespaces (`:FCCDocGraph`, `:FCCDocGraphV3`).
  3. Unknown or mistyped node labels (with closest-match suggestions).
  4. Unknown relationship types (with closest-match suggestions).
  5. Reversed or invalid relationship directions `(From)-[:REL]->(To)`.
  6. Unknown property names on bound node labels (with closest-match suggestions).
"""
from __future__ import annotations

import difflib
import re
from typing import Any

# Authoritative production ontology (v1 + v2 + Phase A taxonomy + Phase B lineage/signals)
VALID_LABELS: dict[str, set[str]] = {
    "Proceeding": {
        "bureau_id", "title", "title_display", "kind", "created", "closed",
        "date_created", "date_closed", "date_nprm", "date_reporting_and_order",
        "nprm_date", "ro_date", "sunshine_window", "sunshine_start_date",
        "sunshine_end_date", "exparte", "exparte_allowed", "flag_archived",
        "face_card_id", "loaded_from",
    },
    "Filing": {
        "submission_id", "kind", "type", "date_received", "date_submission",
        "date_disseminated", "is_staff_upload", "id_edocs", "doc_number",
        "text_hash", "description", "norm_version", "bureaus",
    },
    "Filer": {
        "norm_key", "canonical_name", "kind", "norm_version", "modern_name",
        "rebrand_effective_date", "rebrand_evidence_url", "lineage_notes_json",
    },
    "Document": {
        "document_key", "doc_source", "fr_document_number", "doc_type",
        "fcc_doc_type", "fcc_doc_type_id", "fcc_doc_type_rule", "date",
        "citation", "title", "url", "action", "cfr_parts", "rin", "doc_number",
        "amends_allocation_table", "fahf_title", "fahf_edition",
        "adopted_date", "released_date", "digest_date", "file_numbers",
        "report_number", "synopsis", "pdf_url", "txt_url", "local_txt_path",
        "local_pdf_path", "attachment_sha256", "edocs_enriched", "edocs_id",
    },
    "Rulemaking": {"key", "rin", "name"},
    "RuleSection": {
        "ecfr_id", "section", "part", "title", "current_text_date", "text",
        "amendment_count", "ambiguous_amendment_count", "ambiguous_amendments_json",
    },
    "RulePart": {"part", "label", "description", "reserved", "section_count", "ecfr_date"},
    "Statute": {"usc_cite", "usc_subcite"},
    "Bureau": {"code", "name", "edocs_bureau_code"},
    "Campaign": {"campaign_key", "count", "first_date", "last_date", "sample_ids"},
    "Issue": {
        "issue_id", "name", "category", "description", "docket",
        "noi_para", "quote", "source", "source_doc", "anchor_ref",
    },
    "Topic": {
        "topic_id", "preferred_label", "parent", "synonyms", "scope_note",
        "does_not_include", "status", "taxonomy_version",
    },
    "Position": {
        "position_id", "docket", "stance", "recommendation_text", "confidence",
        "duplicate_of", "extractor", "extractor_version", "extracted_at",
    },
    "Recommendation": {
        "rec_id", "rec_text", "issue_id", "support_count", "filing_count", "docket",
    },
    "Argument": {
        "argument_id", "docket", "arg_type", "claim", "quote", "doc_id", "page",
        "chunk_id", "extractor", "extractor_version", "extracted_at",
    },
    "SpectrumBand": {
        "band_id", "preferred_label", "level", "term_kind", "block_label",
        "min_mhz", "max_mhz", "sub_ranges_json", "synonyms", "scope_note",
        "does_not_include", "status", "priority", "ntia_review", "cfr_parts",
        "allocations_2_106_slices", "us_table_footnotes", "review_notes",
        "taxonomy_version",
    },
    "AllocationSlice": {
        "slice_id", "table", "shared_us_cell", "band_label", "min_mhz",
        "max_mhz", "unit", "page", "source",
    },
    "RadioService": {"service_name"},
    "AllocationFootnote": {"code", "category", "text", "band_mentions", "ecfr_date"},
    "Technology": {
        "tech_id", "preferred_label", "synonyms", "scope_note",
        "does_not_include", "status", "cfr_parts", "taxonomy_version",
    },
    "LicensingPhilosophy": {
        "philosophy_id", "preferred_label", "synonyms", "scope_note",
        "does_not_include", "status", "taxonomy_version",
    },
}

# Allowed (FromLabel, ToLabel) pairs per relationship type
VALID_RELATIONS: dict[str, set[tuple[str, str]]] = {
    "FILED_IN": {("Filing", "Proceeding")},
    "FILED_BY": {("Filing", "Filer")},
    "REPRESENTED_BY": {("Filing", "Filer")},
    "SUBMITTED_IN": {("Campaign", "Proceeding")},
    "COMPRISES": {("Rulemaking", "Proceeding")},
    "ESTABLISHED_BY": {("Rulemaking", "Document")},
    "IN_PROCEEDING": {("Document", "Proceeding")},
    "CITES": {("Document", "RuleSection"), ("Document", "Statute")},
    "AMENDED_BY": {("RuleSection", "Document")},
    "REVIEW_PAIR": {("Filer", "Filer")},
    "JOINT_MEMBER": {("Filer", "Filer")},
    "ADMINISTERED_BY": {("Proceeding", "Bureau")},
    "ISSUED_BY": {("Document", "Bureau")},
    "HAS_POSITION": {("Filing", "Position")},
    "TAKES_POSITION": {("Filer", "Position")},
    "ON_ISSUE": {("Position", "Issue"), ("Recommendation", "Issue")},
    "MAPS_TO_TOPIC": {("Issue", "Topic")},
    "HAS_ARGUMENT": {("Position", "Argument")},
    "PROPOSES": {("Position", "Recommendation")},
    "DISCUSSES": {("Filing", "Issue")},
    "DUPLICATE_OF": {("Position", "Position")},
    "BROADER_THAN": {
        ("SpectrumBand", "SpectrumBand"),
        ("Technology", "Technology"),
        ("LicensingPhilosophy", "LicensingPhilosophy"),
        ("Topic", "Topic"),
    },
    "HAS_SLICE": {("SpectrumBand", "AllocationSlice")},
    "ALLOCATED_TO": {("AllocationSlice", "RadioService")},
    "HAS_FOOTNOTE": {("AllocationSlice", "AllocationFootnote")},
    "GOVERNED_BY_PART": {
        ("SpectrumBand", "RulePart"),
        ("AllocationSlice", "RulePart"),
        ("Technology", "RulePart"),
    },
    "MAPS_TO_SERVICE": {("Technology", "RadioService")},
    "IN_PART": {("RuleSection", "RulePart")},
    "SUCCEEDED_BY": {("Filer", "Filer")},
    "FORMERLY_KNOWN_AS": {("Filer", "Filer")},
    "AMENDS_ALLOCATION_FOOTNOTE": {("Document", "AllocationFootnote")},
    "TOUCHES_BAND": {("Document", "SpectrumBand")},
    "MENTIONS_SPECTRUM_TERM": {("Filing", "SpectrumBand")},
    "SIGNALS_PHILOSOPHY": {("Document", "LicensingPhilosophy")},
}

ARCHIVED_LABELS = {"FCCDocGraph", "FCCDocGraphV3", "FDG3Mention", "FDG3Entity"}

WRITE_CLAUSE_RE = re.compile(
    r"\b(?:CREATE|MERGE|DELETE|DETACH\s+DELETE|SET|REMOVE|DROP|LOAD\s+CSV)\b",
    re.I,
)
# Strip quoted string literals and single-line comments before static checks
STRING_LITERAL_RE = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"")
BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
LINE_COMMENT_RE = re.compile(r"//[^\n]*")

NODE_PAT_RE = re.compile(r"\(\s*(?P<var>[A-Za-z_]\w*)?\s*:(?P<labels>[A-Za-z_]\w*(?::[A-Za-z_]\w*)*)")
NODE_PROPMAP_RE = re.compile(
    r"\(\s*(?P<var>[A-Za-z_]\w*)?\s*:(?P<labels>[A-Za-z_]\w*(?::[A-Za-z_]\w*)*)\s*\{(?P<props>[^}]*)\}"
)
MAP_KEY_RE = re.compile(r"(?:^|,)\s*(?P<prop>[A-Za-z_]\w*)\s*:")
REL_PAT_RE = re.compile(r"\[\s*(?:[A-Za-z_]\w*)?\s*:(?P<types>[A-Za-z_]\w*(?:\|[A-Za-z_]\w*)*)")
# Lookahead ensures overlapping hops in chained paths (a)-[:R1]->(b)-[:R2]->(c) are all validated
DIR_EDGE_RE = re.compile(
    r"(?=(\(\s*(?P<v1>[A-Za-z_]\w*)?\s*(?::(?P<l1>[A-Za-z_]\w*))?[^)]*\)\s*"
    r"(?P<left><)?-\[\s*(?:[A-Za-z_]\w*)?\s*:(?P<rel>[A-Za-z_]\w*)[^\]]*\]-(?P<right>>)?\s*"
    r"\(\s*(?P<v2>[A-Za-z_]\w*)?\s*(?::(?P<l2>[A-Za-z_]\w*))?[^)]*\)))"
)
VAR_PROP_RE = re.compile(r"\b(?P<var>[A-Za-z_]\w*)\.(?P<prop>[A-Za-z_]\w*)\b")


def _hint(name: str, valid_pool: set[str] | dict[str, Any]) -> str:
    close = difflib.get_close_matches(name, sorted(valid_pool), n=3, cutoff=0.5)
    if close:
        return f"Did you mean: {', '.join(close)}?"
    return f"Valid options: {', '.join(sorted(valid_pool)[:10])}..."


def validate_cypher(cypher: str) -> dict[str, Any]:
    """Validate a read-only Cypher query against the ECFS ontology.

    Returns:
      {
        "valid": bool,
        "errors": [{"code": str, "message": str, "hint": str}, ...],
        "warnings": [{"code": str, "message": str, "hint": str}, ...],
      }
    """
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    if not cypher or not cypher.strip():
        return {
            "valid": False,
            "errors": [{"code": "EMPTY_QUERY", "message": "Cypher query is empty", "hint": "Provide a read-only MATCH/RETURN query."}],
            "warnings": [],
        }

    # Remove block comments, line comments, and string literals so keywords/colons don't false-trigger
    stripped = BLOCK_COMMENT_RE.sub("", cypher)
    stripped = LINE_COMMENT_RE.sub("", stripped)
    stripped = STRING_LITERAL_RE.sub("''", stripped)

    # 1. Read-only guardrail
    m_write = WRITE_CLAUSE_RE.search(stripped)
    if m_write:
        errors.append({
            "code": "READ_ONLY_VIOLATION",
            "message": f"Write clause '{m_write.group(0).upper()}' is forbidden by the read-only contract.",
            "hint": "Use only read-only clauses (MATCH, OPTIONAL MATCH, WHERE, WITH, RETURN, ORDER BY, LIMIT).",
        })

    # 2. Extract bound variable -> label map & validate all node labels
    var_labels: dict[str, str] = {}
    for m in NODE_PAT_RE.finditer(stripped):
        var = m.group("var")
        labels = m.group("labels").split(":")
        for lbl in labels:
            if lbl in ARCHIVED_LABELS or lbl.startswith("FDG3"):
                errors.append({
                    "code": "ARCHIVED_NAMESPACE",
                    "message": f"Label ':{lbl}' belongs to archived v3 namespace.",
                    "hint": "Query production v1/v2/taxonomy labels only (see docs/HERMES_AGENT_CONTRACT.md).",
                })
            elif lbl not in VALID_LABELS:
                extra = " (Law firms are modeled as :Filer {kind:'law_firm'})" if "law" in lbl.lower() else ""
                errors.append({
                    "code": "UNKNOWN_LABEL",
                    "message": f"Unknown node label ':{lbl}'.",
                    "hint": _hint(lbl, VALID_LABELS) + extra,
                })
            elif var:
                var_labels[var] = lbl

    # 3. Validate relationship types
    for m in REL_PAT_RE.finditer(stripped):
        for rtype in m.group("types").split("|"):
            if rtype not in VALID_RELATIONS:
                errors.append({
                    "code": "UNKNOWN_RELATION",
                    "message": f"Unknown relationship type '[:{rtype}]'.",
                    "hint": _hint(rtype, VALID_RELATIONS),
                })

    # 4. Validate relationship directions where both endpoint labels are known
    for m in DIR_EDGE_RE.finditer(stripped):
        rel = m.group("rel")
        if rel not in VALID_RELATIONS:
            continue
        l1 = m.group("l1") or (var_labels.get(m.group("v1")) if m.group("v1") else None)
        l2 = m.group("l2") or (var_labels.get(m.group("v2")) if m.group("v2") else None)
        if not l1 or not l2 or l1 not in VALID_LABELS or l2 not in VALID_LABELS:
            continue
        left, right = bool(m.group("left")), bool(m.group("right"))
        allowed = VALID_RELATIONS[rel]
        if right and not left:
            if (l1, l2) not in allowed:
                valid_str = ", ".join(f"(:{a})-[:{rel}]->(:{b})" for a, b in sorted(allowed))
                errors.append({
                    "code": "INVALID_EDGE_DIRECTION",
                    "message": f"Invalid pattern (:{l1})-[:{rel}]->(:{l2}).",
                    "hint": f"Expected: {valid_str}",
                })
        elif left and not right:
            if (l2, l1) not in allowed:
                valid_str = ", ".join(f"(:{a})-[:{rel}]->(:{b})" for a, b in sorted(allowed))
                errors.append({
                    "code": "INVALID_EDGE_DIRECTION",
                    "message": f"Invalid pattern (:{l1})<-[:{rel}]-(:{l2}).",
                    "hint": f"Expected: {valid_str}",
                })

    # 5. Validate property names on bound node variables (dot-access and inline property maps)
    for m in VAR_PROP_RE.finditer(stripped):
        var, prop = m.group("var"), m.group("prop")
        if var in var_labels:
            lbl = var_labels[var]
            if prop not in VALID_LABELS[lbl]:
                warnings.append({
                    "code": "UNKNOWN_PROPERTY",
                    "message": f"Property '{var}.{prop}' is not in the schema for ':{lbl}'.",
                    "hint": _hint(prop, VALID_LABELS[lbl]),
                })

    for m in NODE_PROPMAP_RE.finditer(stripped):
        valid_lbls = [lbl for lbl in m.group("labels").split(":") if lbl in VALID_LABELS]
        if not valid_lbls:
            continue
        allowed_props: set[str] = set().union(*(VALID_LABELS[lbl] for lbl in valid_lbls))
        label_str = ":".join(valid_lbls)
        for km in MAP_KEY_RE.finditer(m.group("props")):
            prop = km.group("prop")
            if prop not in allowed_props:
                warnings.append({
                    "code": "UNKNOWN_PROPERTY",
                    "message": f"Inline property ':{label_str} {{{prop}: ...}}' is not in the schema for ':{label_str}'.",
                    "hint": _hint(prop, allowed_props),
                })

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }
