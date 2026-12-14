"""Internal preparation contract; deliberately contains no delivery operation."""
from datetime import date as DocumentDate
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AttachmentFileBinding(StrictModel):
    document_id: int = Field(gt=0, strict=True)
    # Locations within an unchanged original, NOT instructions to split a signed PDF.
    pages: list[StrictInt] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def valid_pages(self):
        if any(type(n) is not int or not 1 <= n <= 20 for n in self.pages):
            raise ValueError("invalid_pages")
        if self.pages != sorted(set(self.pages)):
            raise ValueError("pages_must_be_sorted_and_unique")
        return self


class AttachmentReference(StrictModel):
    kind: Literal["supporting", "transport", "additional"]
    logical_type: str = Field(min_length=1, max_length=64)
    code: str | None = Field(default=None, pattern=r"^[A-Z0-9]{2,8}$")
    number: str = Field(min_length=1, max_length=128)
    date: DocumentDate | None = None
    files: list[AttachmentFileBinding] = Field(default_factory=list, max_length=30)
    missing_reason: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def valid_reference(self):
        if self.kind != "additional" and not self.code:
            raise ValueError("document_code_required")
        if bool(self.files) == bool(self.missing_reason):
            raise ValueError("provide_files_or_missing_reason")
        if len({f.document_id for f in self.files}) != len(self.files):
            raise ValueError("duplicate_file_binding")
        return self


class AttachmentExclusion(StrictModel):
    document_id: int = Field(gt=0, strict=True)
    reason: str = Field(min_length=1, max_length=500)


class AttachmentPlanIn(StrictModel):
    # Human-reviewed label; binding to actual draft data is calculated server-side.
    declaration_version: str = Field(min_length=1, max_length=80)
    lrn: str | None = Field(default=None, min_length=1, max_length=64)
    mrn: str | None = Field(default=None, min_length=1, max_length=64)
    references: list[AttachmentReference] = Field(min_length=1, max_length=100)
    excluded: list[AttachmentExclusion] = Field(default_factory=list, max_length=30)


class AttachmentFingerprintIn(StrictModel):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class AttachmentPlanSaveIn(StrictModel):
    selection: AttachmentPlanIn
    expected_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
