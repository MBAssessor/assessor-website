"""Bounded source facts and deterministic Lithuanian goods descriptions.

Only the grammar below is supported. Unknown text is deliberately a review
condition rather than an invitation to guess a meaning.
"""
from __future__ import annotations

import copy
import re

TERMS_VERSION = "goods_terms_v6"
RENDERER_VERSION = "lt_wording_v5"
TEMPLATE_IDS = ("compact_v1", "clauses_v1")
_PRODUCTS = {
    "chicken": "Vištiena", "turkey": "Kalakutiena", "pork": "Kiauliena",
    "beef": "Jautiena", "fish": "Žuvis", "lamb": "Ėriena", "sheep": "Aviena",
}
_MEAT = {"chicken": "Vištienos mėsa", "turkey": "Kalakutienos mėsa", "fish": "Žuvies mėsa"}
# Application terminology mapping for the supported poultry MDM grammar.
# EU853/2004 AnnexI1.14 LT term + EC CORDIS MEAQUAS MDM definition.
# It does not assign a CN code or establish admissibility of the goods.
_MDM_NAMES={'chicken':'Mechaniškai atskirta vištienos mėsa','turkey':'Mechaniškai atskirta kalakutienos mėsa'}
def expanded_mdm(facts):return facts.get('kind')=='MDM' and facts.get('product') in _MDM_NAMES

_STATES = {"frozen": "sušaldyta", "chilled": "atšaldyta", "fresh": "šviežia"}
_NUMBER = r"[0-9]+(?:[.,][0-9]+)?"
_HEAD = re.compile(r"^\s*(?:(?P<sku>[0-9]{5,})\s+)?(?:(?P<leading_state>frozen|chilled|fresh)\s+)?(?P<product>chicken|turkey|pork|beef|fish|lamb|sheep)\b", re.I)
_KIND = re.compile(r"^(MDM|meat)\b", re.I)
_FAT = re.compile(r"^fat(?:\s+content)?\s+(" + _NUMBER + r")\s*%", re.I)
_PACK = re.compile(r"^([0-9]+)\s*[x×]\s*(" + _NUMBER + r")\s*(kg|ml|g|l)\b", re.I)
_STATE = re.compile(r"^(frozen|chilled|fresh|fro)\b", re.I)
_POULTRY_CLASS = re.compile(r"^(broiler)\b", re.I)
_CUT = re.compile(r"^(wings)\b", re.I)
_NOT_CLASSIFIED = re.compile(r"^not\s+classified\s*\.?$", re.I)
_FIELDS = {"sku", "product", "kind", "fat_percent", "packaging", "state", "poultry_class", "cut", "wing_form"}
_IDENTITY_FIELDS = ("product", "kind", "poultry_class", "cut")


def _parse(line: str) -> tuple[dict, list[str]]:
    facts = dict.fromkeys(_FIELDS)
    if not isinstance(line, str) or len(line) > 2000:
        return facts, ["unsupported_source"]
    match = _HEAD.match(line)
    if not match:
        sku = re.match(r"^\s*([0-9]{5,})\s+", line)
        if sku:
            facts["sku"] = sku[1]
        return facts, ["unknown_product_or_source"]
    facts.update(sku=match["sku"], product=match["product"].lower(),
                 state=match["leading_state"].lower() if match["leading_state"] else None)
    rest = line[match.end():]
    while rest:
        # Only ordinary separators are accepted; words and numbers must type-check.
        rest = rest.lstrip(" \t,;:")
        if rest in ("", "."):
            break
        found = None
        for field, pattern in (("kind", _KIND), ("poultry_class", _POULTRY_CLASS), ("cut", _CUT), ("fat_percent", _FAT), ("packaging", _PACK), ("state", _STATE)):
            found = pattern.match(rest)
            if found:
                if facts[field] is not None:
                    return facts, ["duplicate_" + field]
                if field == "packaging":
                    value = {"count": found[1], "amount": found[2], "unit": found[3].lower()}
                elif field == "kind":
                    value = "MDM" if found[1].lower() == "mdm" else "meat"
                elif field in {"state", "poultry_class", "cut", "wing_form"}:
                    value = found[1].lower()
                else:
                    value = found[1]
                facts[field] = value
                rest = rest[found.end():]
                break
        if not found:
            # This is classification wording, never a claim of intact/bone-free cuts.
            if _NOT_CLASSIFIED.fullmatch(rest):
                return facts, ["unresolved_qualifier_not_classified"]
            return facts, ["unknown_source_text"]
    if (facts["poultry_class"] is not None and (facts["product"] != "chicken" or facts["kind"] == "MDM")
            or facts["cut"] is not None and facts["product"] not in {"chicken", "turkey"}
            or facts["cut"] is not None and facts["kind"] is not None):
        return facts, ["conflicting_product_form"]
    return facts, []


def _equal(left, right) -> bool:
    # Lexical decimal punctuation is equivalent; precision is never changed.
    if isinstance(left, str) and isinstance(right, str):
        return left.replace(",", ".") == right.replace(",", ".")
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equal(left[k], right[k]) for k in left)
    return left == right


def build_facts(original: str, evidence: list[str]) -> dict:
    facts, issues = _parse(original)
    sources = {key: {"source": "original"} for key, value in facts.items() if value is not None}
    if not isinstance(evidence, list) or len(evidence) > 100:
        issues.append("unsupported_evidence")
        evidence = []
    frozen_support = None
    if not issues:
        for index, quote in enumerate(evidence):
            candidate, candidate_issues = _parse(quote)
            # An exact SKU binds a row even if that row contradicts the species.
            if facts["sku"] is not None:
                bound = candidate["sku"] == facts["sku"]
            else:
                # Species alone is not sufficient: kind must also agree, and a
                # numeric fact present in the original must be present in support.
                bound = (all(candidate[key] == facts[key] for key in _IDENTITY_FIELDS)
                         and (facts["cut"] is not None or any(facts[k] is not None for k in ("fat_percent", "packaging")))
                         and all(facts[k] is None or candidate[k] is not None
                                 for k in ("fat_percent", "packaging")))
            if not bound:
                continue
            if candidate_issues:
                issues.append("unsupported_matching_evidence")
                continue
            conflict = False
            for key in (*_IDENTITY_FIELDS, "fat_percent", "packaging", "state"):
                a, b = facts[key], candidate[key]
                if a is None or b is None or (key == "state" and a == "fro" and b == "frozen"):
                    continue
                if not _equal(a, b):
                    issues.append("conflicting_evidence_" + key)
                    conflict = True
            # A SKU locates contradictions, but cannot alone prove an abbreviated
            # state. Support must repeat the original identity and numeric facts.
            complete_support = (
                all(candidate[key] == facts[key] for key in _IDENTITY_FIELDS)
                and all(facts[key] is None or (
                    candidate[key] is not None and _equal(facts[key], candidate[key])
                ) for key in ("fat_percent", "packaging"))
            )
            # Cut names improve contradiction detection, but do not weaken the
            # existing binding needed to expand a source abbreviation.
            state_binding = facts["sku"] is not None or any(
                facts[key] is not None for key in ("fat_percent", "packaging"))
            if not conflict and complete_support and state_binding and candidate["state"] == "frozen":
                frozen_support = index
    if facts["state"] == "fro":
        if frozen_support is None:
            issues.append("unresolved_state_fro")
        else:
            facts["state"] = "frozen"
            sources["state"] = {"source": "evidence", "evidence_index": frozen_support}
    issues = list(dict.fromkeys(issues))
    return {"ready": not issues, "facts": copy.deepcopy(facts) if not issues else {},
            "issues": issues, "terms_version": TERMS_VERSION,
            "renderer_version": RENDERER_VERSION,
            "fact_sources": copy.deepcopy(sources) if not issues else {}}


def reviewed_core_facts(original: str, evidence: list[str], wing_form: str, *, qualifier_disposition=None) -> dict:
    """Operator-supplied cut form never changes source text or interprets grading.

    The one known unresolved qualifier permits only a partial source-core preview.
    Its exact text and offsets remain explicit; evidence supplies no extra facts
    in that path. Any other unknown original text still fails closed.
    """
    if wing_form not in ('parts', 'whole'):
        raise ValueError('operator_wing_form')
    initial = build_facts(original, evidence)
    if initial['issues'] == ['unresolved_qualifier_not_classified']:
        qualifier = re.search(r'not\s+classified\s*\.?$', original, re.I)
        core = original[:qualifier.start()].rstrip(' \t,;:')
        assessment = build_facts(core, [])
        unresolved = [{'text': original[qualifier.start():qualifier.end()],
                       'start': qualifier.start(), 'end': qualifier.end()}]
    else:
        assessment, unresolved = initial, []
    if not assessment['ready'] or assessment['facts'].get('cut') != 'wings':
        return {**assessment, 'ready': False, 'issues': assessment['issues'] or ['operator_cut_source_unsupported']}
    assessment = copy.deepcopy(assessment)
    assessment['facts']['wing_form'] = wing_form
    assessment['fact_sources']['wing_form'] = {'source': 'operator_review'}
    if qualifier_disposition is not None and (qualifier_disposition != 'omit_supplier_label' or not unresolved):
        raise ValueError('operator_qualifier_disposition_unsupported')
    assessment['unresolved_qualifiers'] = unresolved if qualifier_disposition is None else []
    assessment['partial_preview'] = bool(unresolved) and qualifier_disposition is None
    if qualifier_disposition is not None:
        assessment['omitted_qualifiers'] = [{**value, 'disposition': qualifier_disposition} for value in unresolved]
    assessment['evidence_not_used_for_preview_facts'] = bool(unresolved)
    return assessment


def _valid_facts(facts: dict) -> bool:
    if not isinstance(facts, dict) or facts.keys() != _FIELDS:
        return False
    if not isinstance(facts["product"], str) or facts["product"] not in _PRODUCTS or facts["kind"] not in (None, "MDM", "meat"):
        return False
    if (facts["poultry_class"] not in (None, "broiler") or facts["cut"] not in (None, "wings")
            or facts["poultry_class"] is not None and (facts["product"] != "chicken" or facts["kind"] == "MDM")
            or facts["cut"] is not None and (facts["product"] not in {"chicken", "turkey"} or facts["kind"] is not None)):
        return False
    if facts['wing_form'] not in (None, 'parts', 'whole') or facts['wing_form'] is not None and facts['cut'] != 'wings':
        return False
    if facts["state"] not in (None, *_STATES):
        return False
    if facts["sku"] is not None and (not isinstance(facts["sku"], str) or not re.fullmatch(r"[0-9]{5,}", facts["sku"])):
        return False
    if facts["fat_percent"] is not None and (not isinstance(facts["fat_percent"], str) or not re.fullmatch(_NUMBER, facts["fat_percent"])):
        return False
    pack = facts["packaging"]
    if pack is not None:
        if not isinstance(pack, dict) or pack.keys() != {"count", "amount", "unit"}:
            return False
        if not isinstance(pack["count"], str) or not re.fullmatch(r"[0-9]+", pack["count"]):
            return False
        if not isinstance(pack["amount"], str) or not re.fullmatch(_NUMBER, pack["amount"]) or pack["unit"] not in ("kg", "g", "l", "ml"):
            return False
    return True


def render(facts: dict, template_id: str) -> str:
    """Render validated facts only; raise ValueError if the template cannot fit."""
    if template_id not in TEMPLATE_IDS or not _valid_facts(facts):
        raise ValueError("unsupported_facts_or_template")
    product = facts["product"]
    name = _MEAT.get(product, _PRODUCTS[product]) if facts["kind"] == "meat" else _PRODUCTS[product]
    if facts["kind"] == "MDM":
        name = _MDM_NAMES.get(product, name + " (MDM)")
    if facts["poultry_class"] == "broiler":
        name = "Viščiukų broilerių mėsa"
    if facts["cut"] == "wings":
        name = ("Viščiukų broilerių" if facts["poultry_class"] == "broiler"
                else "Vištų" if product == "chicken" else "Kalakutų") + " sparneliai"
    if facts['wing_form'] == 'parts':
        name = name.removesuffix(' sparneliai') + ' sparnelių dalys'
    elif facts['wing_form'] == 'whole':
        name = 'Sveiki ' + name[0].lower() + name[1:]
    if facts["state"]:
        if facts['wing_form'] == 'parts':
            state_names = {"frozen": "sušaldytos", "chilled": "atšaldytos", "fresh": "šviežios"}
        else:
            state_names = {"frozen": "sušaldyti", "chilled": "atšaldyti", "fresh": "švieži"} if facts["cut"] else _STATES
        name += ", " + state_names[facts["state"]]
    clauses = [name]
    if facts["fat_percent"] is not None:
        clauses.append("riebalų kiekis " + facts["fat_percent"].replace(".", ",") + " %")
    if facts["packaging"] is not None:
        pack = facts["packaging"]
        clauses.append("pakuotė " + pack["count"] + " x " + pack["amount"].replace(".", ",") + " " + pack["unit"])
    result = "; ".join(clauses) + "." if template_id == "compact_v1" else ". ".join(c[0].upper() + c[1:] for c in clauses) + "."
    if len(result) > 280:
        raise ValueError("no_fit")
    from app.services.ex_free_text import require_description_text
    return require_description_text(result)
