from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


MessageType = Literal["IE513", "IE515", "IE413", "CC013C"]
ValidationLevel = Literal["none", "draft", "review", "ready_to_submit"]
ValidationStatus = Literal["valid", "invalid"]
Severity = Literal["error", "warn"]


class ValidationIssue(BaseModel):
    code: str
    json_path: str
    severity: Severity
    message_lt: str


class ValidationResult(BaseModel):
    level: ValidationLevel
    status: ValidationStatus
    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warn"]


class DeclarationDataUpsertIn(BaseModel):
    message_type: MessageType
    data_json: dict[str, Any]


class DeclarationDataOut(BaseModel):
    order_id: int
    message_type: MessageType
    data_json: dict[str, Any]
    validation: ValidationResult
    updated_at: str | None = None
    updated_by: int | None = None
