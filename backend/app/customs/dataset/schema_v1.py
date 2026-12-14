from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SUPPORTED_RECORD_TYPES = {"EX", "IM", "TR", "LSD", "TIR", "CMR"}


class DatasetParty(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eori: str | None = None
    name: str | None = None
    country_code: str | None = None


class DatasetParties(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declarant: DatasetParty | None = None
    consignor: DatasetParty | None = None
    consignee: DatasetParty | None = None


class DatasetGoodsItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: int = Field(ge=1)
    commodity_code: str
    description: str | None = None
    gross_mass: float | None = None
    net_mass: float | None = None
    packages_count: int | None = Field(default=None, ge=0)


class DatasetTransport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_code: str | None = None
    identity: str | None = None
    nationality_code: str | None = None


class DatasetOffices(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customs_office_export: str | None = None
    customs_office_exit: str | None = None
    customs_office_destination: str | None = None


class DatasetDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: int
    type_code: str | None = None
    reference_no: str | None = None


class DeclarationDatasetV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["v1"] = "v1"
    record_type: str
    parties: DatasetParties | None = None
    goods_items: list[DatasetGoodsItem] = Field(default_factory=list)
    transport: DatasetTransport | None = None
    offices: DatasetOffices | None = None
    documents: list[DatasetDocument] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


def parse_dataset_v1(dataset_json: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    try:
        parsed = DeclarationDatasetV1.model_validate(dataset_json)
    except ValidationError as exc:
        issues: list[dict[str, str]] = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", []))
            issues.append(
                {
                    "path": loc or "$",
                    "message": str(err.get("msg", "invalid_value")),
                }
            )
        return {}, issues

    normalized = parsed.model_dump()
    record_type = str(normalized.get("record_type") or "").upper()
    normalized["record_type"] = record_type
    if record_type not in SUPPORTED_RECORD_TYPES:
        return {}, [{"path": "record_type", "message": "unsupported_record_type"}]
    return normalized, []

