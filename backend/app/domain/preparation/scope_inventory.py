"""Finite, descriptive scope map for preparation business review reports.

These are documentation dimensions, not case findings or evidence that the
listed implementation covers every official rule.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re


CONTRACT_VERSION = "1"
CATALOG_VERSION = "1"
SCOPE = "preparation_scope_dimensions"
MAX_CATALOG_BYTES = 16_000
MAX_DIMENSIONS = 8
MAX_REFS = 5
_ID = re.compile(r"[a-z][a-z0-9_]{2,63}\Z")
_PART = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
_SCOPE_KINDS = frozenset({"local_implementation", "authoritative_external_fact",
                          "human_policy", "source_quality", "excluded"})
_STATES = frozenset({"implementation_present", "external_evidence_needed",
                     "business_decision_needed", "source_examples_needed", "excluded"})
_KIND_STATE = {
    "local_implementation": "implementation_present",
    "authoritative_external_fact": "external_evidence_needed",
    "human_policy": "business_decision_needed",
    "source_quality": "source_examples_needed",
    "excluded": "excluded",
}
_DIMENSION_KEYS = frozenset({"id", "title", "scope_kind", "state", "limit", "evidence_refs"})


class ScopeInventoryError(ValueError):
    """The static scope catalog is malformed or exceeds its contract bounds."""


DIMENSIONS = (
    {
        "id": "classifier_authority_limits",
        "title": "Žinynų patvirtinimas",
        "scope_kind": "authoritative_external_fact",
        "state": "external_evidence_needed",
        "limit": "Vietinių datuotų žinynų patikra neįrodo, kad visi reikalingi autoritetingi duomenys yra prieinami ir galioja konkrečiu muitinės vertinimo metu.",
        "evidence_refs": ["backend/app/services/customs_code_validation.py",
                          "backend/app/domain/preparation/source_freshness.py"],
    },
    {
        "id": "customs_submission_production_bap",
        "title": "Muitinės pateikimas, produkcija ir BAP",
        "scope_kind": "excluded",
        "state": "excluded",
        "limit": "Šis pasirengimo apimties žemėlapis neatlieka pateikimo muitinei, produkcinių veiksmų ar BAP teisių patikros.",
        "evidence_refs": ["backend/app/domain/preparation/business_review.py",
                          "docs/STATUS_MASTER.md"],
    },
    {
        "id": "invoice_grouping_business_policy",
        "title": "Sąskaitų grupavimo verslo politika",
        "scope_kind": "human_policy",
        "state": "business_decision_needed",
        "limit": "Kelių sąskaitų eilučių grupavimo ar skaidymo sprendimas negali būti išvestas vien iš vietinių formos taisyklių.",
        "evidence_refs": ["backend/app/domain/preparation/invoice_lines.py",
                          "docs/STATUS_MASTER.md"],
    },
    {
        "id": "local_lexical_layers",
        "title": "Duomenų formato patikros",
        "scope_kind": "local_implementation",
        "state": "implementation_present",
        "limit": "Įgyvendintos konkrečių laukų formato patikros neįrodo visų verslo taisyklių, registrų ar muitinės priėmimo.",
        "evidence_refs": ["backend/app/services/ex_trader_identifier_format.py",
                          "backend/app/services/ex_reference_warehouse_format.py"],
    },
    {
        "id": "original_documents_ocr_provenance",
        "title": "Originalai, OCR kilmė ir tiekėjų pavyzdžiai",
        "scope_kind": "source_quality",
        "state": "source_examples_needed",
        "limit": "Vietinis dokumentų apdorojimas nepatvirtina visų originalų kilmės, realių tiekėjų OCR kokybės ar jų išimčių.",
        "evidence_refs": ["backend/app/services/document_scanner.py",
                          "backend/app/services/document_pipeline.py"],
    },
    {
        "id": "parties_authorisations_registries",
        "title": "Šalys, leidimai ir išoriniai registrai",
        "scope_kind": "authoritative_external_fact",
        "state": "external_evidence_needed",
        "limit": "Vietiniai įrašai nepatvirtina MPR, MLS, AIS, CERTEX ar kitų išorinių registrų būsenos ir konkrečių teisių.",
        "evidence_refs": ["backend/app/services/ex_authorisation_external_context.py",
                          "backend/app/services/ex_excise_external_context.py",
                          "backend/app/services/ex_certex_external_context.py"],
    },
    {
        "id": "structure_schema",
        "title": "Struktūra ir schemos laukai",
        "scope_kind": "local_implementation",
        "state": "implementation_present",
        "limit": "Kanoninio IE515 medžio struktūros ir laukų facetų patikra yra dalinė; tai nėra pilnos XSD ar verslo aprėpties teiginys.",
        "evidence_refs": ["backend/app/services/customs_forms.py",
                          "backend/app/customs/forms/ex-ie515-3.10.json"],
    },
    {
        "id": "transition_date_context",
        "title": "Pereinamojo laikotarpio ir datų kontekstas",
        "scope_kind": "authoritative_external_fact",
        "state": "external_evidence_needed",
        "limit": "Be autoritetingos muitinės vertinimo datos, laiko zonos ir TPendDate konteksto vietinės pastabos nenustato taisyklių įsigaliojimo šakos.",
        "evidence_refs": ["backend/app/services/ex_date_context_validation.py",
                          "backend/app/services/ex_transition_destination_procedure_context.py"],
    },
)


def _text(value: object, limit: int) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= limit
            and bool(value.strip())
            and all(ord(char) >= 32 and not 0xD800 <= ord(char) <= 0xDFFF
                    for char in value))


def _ref(value: object) -> bool:
    if not _text(value, 240) or ":" in value or "\\" in value:
        return False
    parts = value.split("/")
    return (len(parts) >= 2 and all(part not in (".", "..")
                                   and _PART.fullmatch(part) is not None for part in parts))


def build_scope_inventory() -> dict:
    """Return a bounded, canonical static catalog with no case assessment."""
    if not isinstance(DIMENSIONS, (list, tuple)) or len(DIMENSIONS) != MAX_DIMENSIONS:
        raise ScopeInventoryError("scope_inventory_invalid")
    rows = deepcopy(DIMENSIONS)
    ids = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != _DIMENSION_KEYS:
            raise ScopeInventoryError("scope_inventory_invalid")
        identifier = row["id"]
        kind, state = row["scope_kind"], row["state"]
        refs = row["evidence_refs"]
        if (not isinstance(identifier, str) or _ID.fullmatch(identifier) is None
                or not _text(row["title"], 120) or not _text(row["limit"], 500)
                or not isinstance(kind, str) or kind not in _SCOPE_KINDS
                or not isinstance(state, str) or state not in _STATES
                or _KIND_STATE[kind] != state
                or not isinstance(refs, (list, tuple)) or not 1 <= len(refs) <= MAX_REFS
                or any(not _ref(ref) for ref in refs)
                or len(set(refs)) != len(refs)):
            raise ScopeInventoryError("scope_inventory_invalid")
        ids.append(identifier)
    if ids != sorted(set(ids)):
        raise ScopeInventoryError("scope_inventory_invalid")
    catalog = {"contract_version": CONTRACT_VERSION, "catalog_version": CATALOG_VERSION,
               "scope": SCOPE, "inventory_exhaustive": False,
               "case_applicability_assessed": False, "dimensions": rows}
    try:
        raw = json.dumps(catalog, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise ScopeInventoryError("scope_inventory_invalid") from exc
    if len(raw) > MAX_CATALOG_BYTES:
        raise ScopeInventoryError("scope_inventory_invalid")
    return {**catalog, "catalog_sha256": hashlib.sha256(raw).hexdigest()}
