from enum import StrEnum

from app.domain.documents.doc_codes import DocCode


class Scenario(StrEnum):
    OTHER = "OTHER"
    IMPORT = "IMPORT"
    EXPORT = "EXPORT"
    TRANSIT = "TRANSIT"


REQUIRED_BY_SCENARIO: dict[Scenario, dict[str, list]] = {
    Scenario.OTHER: {
        "required_all": [DocCode.PACKING],
        "required_any_of_groups": [[DocCode.INV, DocCode.PROFORMA]],
    },
    Scenario.IMPORT: {
        "required_all": [DocCode.PACKING],
        "required_any_of_groups": [[DocCode.INV, DocCode.PROFORMA]],
    },
    Scenario.EXPORT: {
        "required_all": [DocCode.PACKING],
        "required_any_of_groups": [[DocCode.INV, DocCode.PROFORMA]],
    },
    Scenario.TRANSIT: {
        "required_all": [DocCode.PACKING],
        "required_any_of_groups": [[DocCode.INV, DocCode.PROFORMA]],
    },
}


def compute_checklist(doc_codes_present: set[DocCode], scenario: Scenario) -> dict:
    rules = REQUIRED_BY_SCENARIO.get(scenario, REQUIRED_BY_SCENARIO[Scenario.OTHER])
    required_all: list[DocCode] = list(rules["required_all"])
    required_any_of_groups: list[list[DocCode]] = list(rules["required_any_of_groups"])

    missing: list[str] = []
    for code in required_all:
        if code not in doc_codes_present:
            missing.append(code.value)

    for group in required_any_of_groups:
        if not any(code in doc_codes_present for code in group):
            missing.append("any_of:" + "|".join(code.value for code in group))

    present = sorted(code.value for code in doc_codes_present)
    required = sorted({code.value for code in required_all} | {code.value for group in required_any_of_groups for code in group})

    return {
        "scenario": scenario.value,
        "required": required,
        "required_all": [code.value for code in required_all],
        "required_any_of_groups": [[code.value for code in group] for group in required_any_of_groups],
        "present": present,
        "missing": sorted(missing),
    }


def parse_scenario(raw_value: str | None) -> Scenario:
    if not raw_value:
        return Scenario.OTHER
    normalized = raw_value.strip().upper()
    try:
        return Scenario(normalized)
    except ValueError:
        return Scenario.OTHER
