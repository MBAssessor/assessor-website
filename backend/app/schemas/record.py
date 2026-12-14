from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RecordListItemOut(BaseModel):
    id: int
    client_id: int
    record_type: str
    status: str
    is_archived: bool = False
    archived_at: datetime | None = None
    mrn: str | None = None
    lrn: str | None = None
    reference_no: str | None = None
    customs_office_code: str | None = None
    procedure_code: str | None = None
    last_message_type: str | None = None
    last_message_at: datetime | None = None
    dataset_latest_version_no: int | None = None
    dataset_latest_status: str | None = None
    dataset_latest_at: datetime | None = None
    submission_latest_status: str | None = None
    submission_latest_mode: str | None = None
    submission_latest_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class RecordDocumentOut(BaseModel):
    document_id: int
    link_type: str
    linked_at: datetime
    filename_original: str | None = None
    mime: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    storage_key: str | None = None
    source: str | None = None
    uploaded_at: datetime | None = None


class RecordMessageOut(BaseModel):
    id: int
    direction: str
    message_type: str
    received_at: datetime | None = None
    storage_key: str | None = None
    summary_json: dict[str, Any] | None = None
    raw_hash: str | None = None
    created_at: datetime


class RecordDetailOut(RecordListItemOut):
    declarant_snapshot_json: dict[str, Any] | None = None
    consignor_snapshot_json: dict[str, Any] | None = None
    consignee_snapshot_json: dict[str, Any] | None = None
    carrier_snapshot_json: dict[str, Any] | None = None
    documents: list[RecordDocumentOut]
    customs_messages: list[RecordMessageOut]


class RecordCreateIn(BaseModel):
    record_type: str = Field(min_length=1)
    status: str = "draft"
    mrn: str | None = None
    lrn: str | None = None
    reference_no: str | None = None
    declarant_snapshot_json: dict[str, Any] | None = None
    consignor_snapshot_json: dict[str, Any] | None = None
    consignee_snapshot_json: dict[str, Any] | None = None
    carrier_snapshot_json: dict[str, Any] | None = None
    customs_office_code: str | None = None
    procedure_code: str | None = None
    client_id: int | None = None


class RecordDocumentLinkIn(BaseModel):
    document_id: int
    role: str = "attachment"


class RecordDocumentLinkOut(BaseModel):
    record_id: int
    document_id: int
    role: str
    linked: bool


class RecordProfileOut(BaseModel):
    id: int
    client_id: int
    owner_user_id: int | None = None
    name: str
    is_shared: bool
    filters_json: dict[str, Any]
    columns_json: list[dict[str, Any]]
    sort_json: list[dict[str, Any]]
    group_json: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime


class RecordProfileCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    is_shared: bool = False
    filters_json: dict[str, Any] = Field(default_factory=dict)
    columns_json: list[dict[str, Any]] = Field(default_factory=list)
    sort_json: list[dict[str, Any]] = Field(default_factory=list)
    group_json: list[dict[str, Any]] = Field(default_factory=list)


class RecordProfileUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    is_shared: bool | None = None
    filters_json: dict[str, Any] | None = None
    columns_json: list[dict[str, Any]] | None = None
    sort_json: list[dict[str, Any]] | None = None
    group_json: list[dict[str, Any]] | None = None


class RecordDatasetCreateIn(BaseModel):
    dataset_json: dict[str, Any]


class RecordDatasetOut(BaseModel):
    xml_artifact: dict[str, Any] | None = None
    id: int
    record_id: int
    version_no: int
    dataset_json: dict[str, Any]
    dataset_sha256: str
    status: str
    created_at: datetime
    created_by_user_id: int | None = None


class RecordDatasetHistoryItemOut(BaseModel):
    id: int
    version_no: int
    status: str
    created_at: datetime
    created_by_user_id: int | None = None
    dataset_sha256: str


class DatasetValidationIssueOut(BaseModel):
    path: str
    message: str


class RecordDatasetValidationOut(BaseModel):
    dataset_id: int
    status: str
    ok: bool
    errors: list[DatasetValidationIssueOut]


class RecordDatasetXmlPreviewOut(BaseModel):
    dataset_id: int
    record_id: int
    xml_text: str
    xsd_validation: dict[str, Any] | None = None


class RecordDatasetDiffItemOut(BaseModel):
    path: str
    from_value: Any = Field(alias="from")
    to_value: Any = Field(alias="to")

    model_config = {"populate_by_name": True}


class RecordDatasetDiffOut(BaseModel):
    record_id: int
    from_id: int
    to_id: int
    changed_paths: list[RecordDatasetDiffItemOut]


class RecordGuaranteeReserveIn(BaseModel):
    amount: float | None = Field(default=None, gt=0)


class RecordGuaranteeReservationOut(BaseModel):
    reservation_id: int
    record_id: int
    dataset_id: int | None = None
    guarantee_id: int
    guarantee_no: str
    action: str
    amount: float
    amount_reserved_after: float
    currency: str
    created_at: datetime


class RecordGuaranteeReleaseOut(BaseModel):
    record_id: int
    released_total: float
    released_items: list[RecordGuaranteeReservationOut]


class GuaranteeReservationHistoryItemOut(BaseModel):
    id: int
    client_id: int
    guarantee_id: int
    guarantee_no: str
    currency: str
    record_id: int | None = None
    action: str
    amount: float
    reference_no: str | None = None
    created_at: datetime


class GuaranteeOut(BaseModel):
    id: int
    client_id: int
    guarantee_no: str
    currency: str
    amount_total: float
    amount_reserved: float
    amount_available: float
    status: str
    valid_from: str | None = None
    valid_to: str | None = None
    updated_at: datetime


class StockEventCreateIn(BaseModel):
    event_type: str
    location_type: str
    location_ref: str | None = None
    goods_unit_id: int | None = None
    line_no: int | None = None
    qty_delta: float
    uom: str | None = None
    note: str | None = None


class StockLedgerItemOut(BaseModel):
    id: int
    client_id: int
    record_id: int | None = None
    goods_unit_id: int | None = None
    line_no: int | None = None
    commodity_code: str | None = None
    event_type: str
    location_type: str
    location_ref: str | None = None
    qty_delta: float
    balance_after: float | None = None
    uom: str | None = None
    note: str | None = None
    reference_no: str | None = None
    event_at: datetime
    created_at: datetime


class StockBalanceOut(BaseModel):
    client_id: int
    location_type: str
    location_ref: str | None = None
    commodity_code: str | None = None
    qty_balance: float


class StockTemporaryStorageOverdueOut(BaseModel):
    goods_unit_id: int
    record_id: int
    commodity_code: str | None = None
    description: str | None = None
    location_ref: str | None = None
    first_seen_at: datetime
    last_event_at: datetime | None = None
    age_days: int
    balance_qty: float


class RecordSubmissionArmIn(BaseModel):
    submit_mode: str = "mock"


class RecordSubmissionOut(BaseModel):
    id: int
    record_id: int
    dataset_id: int
    submit_mode: str
    status: str
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    created_by_user_id: int | None = None


class RecordSubmissionSubmitOut(BaseModel):
    submission_id: int
    record_id: int
    status: str
    submit_mode: str
    error_code: str | None = None
    error_message: str | None = None


class RecordAgentHttpJobEnqueueIn(BaseModel):
    target_url: str
    method: str = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    body: str | None = None
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    verify_server_tls: bool = True
    allow_redirects: bool = False


class RecordAgentJobEnqueueOut(BaseModel):
    job_id: int
    status: str
    record_id: int
    submission_id: int


# Existing approved full IE515 export contract; no submission action.
from typing import Literal
from pydantic import ConfigDict

class RecordIe515ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender_role: Literal["declarant", "representative"]


class RecordXmlArtifactCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender_role: Literal["declarant", "representative"]
    expected_dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class RecordIe515ExportOut(BaseModel):
    download_filename: str | None = None
    record_id: int
    dataset_id: int
    xml_text: str | None
    xml_sha256: str | None
    xsd_validation: dict[str, Any]
    envelope: dict[str, str]
    metadata_origin: dict[str, str]
    ready_for_submission: Literal[False] = False
    business_rules_checked: Literal[False] = False

