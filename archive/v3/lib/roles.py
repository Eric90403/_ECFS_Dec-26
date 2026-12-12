"""Role normalization: one home (FDG3Entity, entity_type=Role), org-qualified.

Rules:
  - canonical title synonyms (CEO/Chief Executive Officer, Chair/Chairman, ...)
  - organization-qualified slugs for signatory/contextual roles
  - reject extraction-artifact "roles"; reclassify University Transportation Center
  - generic roles with no org keep a title-level slug and are review candidates
"""
from __future__ import annotations

import re

# exact-title synonyms (do not merge President with President and CEO)
SYNONYMS = {
    "president and chief executive officer": "President and CEO",
    "president and ceo": "President and CEO",
    "president & ceo": "President and CEO",
    "chief executive officer": "Chief Executive Officer",
    "ceo": "Chief Executive Officer",
    "chairman of the board": "Chair of the Board",
    "chair of the board": "Chair of the Board",
    "chairman": "Chair",
    "chair": "Chair",
    "vice president of regulatory affairs": "VP of Regulatory Affairs",
    "vice president, regulatory affairs": "VP of Regulatory Affairs",
    "vp of regulatory affairs": "VP of Regulatory Affairs",
    "vp regulatory affairs": "VP of Regulatory Affairs",
    "assistant secretary for communications and information": "Assistant Secretary for Communications and Information",
    "president": "President",
}

NOISE = {
    "domain owner", "founder originator", "founder-originator",
    "university transportation center", "university-transportation-center",
}
RECLASSIFY = {
    "university transportation center": "Organization",
    "university-transportation-center": "Organization",
}


def clean_title(value: str) -> str:
    s = (value or "").strip()
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s)  # strip trailing "(NTIA)"
    s = re.sub(r"^the\s+", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" .,;:-")
    return s


def norm(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", (value or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")[:80]


def canonical_role(title: str, org_name: str | None = None) -> dict:
    """Return {role_id, title, org, action, reason}."""
    cleaned = clean_title(title)
    key = norm(cleaned)
    if not cleaned:
        return {"role_id": None, "title": cleaned, "org": org_name,
                "action": "reject", "reason": "empty role"}
    if key in NOISE:
        action = "reclassify" if key in RECLASSIFY else "reject"
        return {"role_id": None, "title": cleaned, "org": org_name,
                "action": action,
                "reclassify": RECLASSIFY.get(key),
                "reason": "role noise / not a role title"}
    canon = SYNONYMS.get(key)
    if canon is None:
        # a title that names an organization is not a role
        if key.endswith(" transportation center") or "university" in key and "center" in key:
            return {"role_id": None, "title": cleaned, "org": org_name,
                    "action": "reclassify", "reclassify": "Organization",
                    "reason": "organization-like title"}
        canon = cleaned
    if org_name:
        rid = f"role:{slug(org_name)}:{slug(canon)}"
    else:
        rid = f"role:{slug(canon)}"
    return {"role_id": rid, "title": canon, "org": org_name,
            "action": "role", "reason": "org-qualified" if org_name else "title-level"}