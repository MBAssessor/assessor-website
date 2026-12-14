"""Staff-only local preparation actions, never transport authority."""
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator


def _require_explicit_true(value):
    if type(value) is not bool or value is not True:
        raise ValueError("explicit_review_required")
    return value


ExplicitReviewTrue = Annotated[Literal[True], BeforeValidator(_require_explicit_true)]


class PreparationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BusinessAssessmentEvidenceIn(PreparationInput):
    document_id: int = Field(gt=0, strict=True)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    locator: str = Field(min_length=3, max_length=500)


class BusinessAssessmentIn(PreparationInput):
    request_id: UUID
    expected_report_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_binding_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    gap_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    result: Literal["satisfied", "not_applicable", "failed", "unresolved"]
    applicable_rule: str = Field(min_length=2, max_length=160)
    authority_title: str = Field(min_length=3, max_length=200)
    authority_version: str = Field(min_length=1, max_length=100)
    authority_section: str = Field(min_length=1, max_length=160)
    rationale: str = Field(min_length=3, max_length=2000)
    evidence_refs: list[BusinessAssessmentEvidenceIn] = Field(default_factory=list, max_length=20)
    reviewed_gap: ExplicitReviewTrue
    supersedes_request_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def portable_assessment_strings(cls, value):
        from fastapi import HTTPException
        stack = [value]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                try:
                    item.encode("utf-8", errors="strict")
                    if any(ord(char) < 32 for char in item):
                        raise ValueError("control_character")
                except (UnicodeError, ValueError) as exc:
                    raise HTTPException(422, "business_assessment_invalid_text") from exc
            elif isinstance(item, dict):
                stack.extend(item.keys())
                stack.extend(item.values())
            elif isinstance(item, (list, tuple)):
                stack.extend(item)
        return value

    @model_validator(mode="after")
    def explicit_assessment_evidence(self):
        ids = [item.document_id for item in self.evidence_refs]
        if (len(set(ids)) != len(ids)
                or self.result in {"satisfied", "not_applicable"} and not ids):
            raise ValueError("business_assessment_evidence_required_or_duplicate")
        return self


class ReviewArtifactIn(PreparationInput):
    record_id: int = Field(gt=0, strict=True)
    dataset_id: int = Field(gt=0, strict=True)
    sender_role: Literal["declarant", "representative"]
    expected_source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_binding: ExplicitReviewTrue


class ClarificationIn(PreparationInput):
    fields: list[str] = Field(min_length=1, max_length=20)
    question: str = Field(min_length=1, max_length=2000)
    expected_source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class ClarificationAnswerIn(PreparationInput):
    answer_text: str = Field(min_length=1, max_length=4000)
    inbound_message_id: int = Field(gt=0, strict=True)
    expected_revision: int = Field(ge=0, strict=True)


def _manual_text(value: str, minimum: int, maximum: int) -> str:
    import unicodedata
    if (type(value) is not str or not minimum <= len(value) <= maximum
            or not value.strip()):
        raise ValueError("manual_clarification_text_invalid")
    value.encode("utf-8", errors="strict")
    if any(unicodedata.category(char).startswith("C")
           or unicodedata.category(char) in {"Zl", "Zp"} for char in value):
        raise ValueError("manual_clarification_text_invalid")
    return value


class ManualClarificationFieldIn(PreparationInput):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    field: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=1000)

    @field_validator("field", "value")
    @classmethod
    def safe_raw_text(cls, value, info):
        return _manual_text(value, 1, 120 if info.field_name == "field" else 1000)


    @model_validator(mode="after")
    def literal_carrier_details(self):
        from app.domain.preparation.carrier_fields import CARRIER_FIELDS, normalize_carrier_field
        if self.field in CARRIER_FIELDS:
            normalize_carrier_field(self.field, self.value)
        return self


class ManualClarificationAnswerIn(PreparationInput):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    request_id: UUID
    expected_revision: int = Field(ge=0, le=1000, strict=True)
    expected_source_fingerprint: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")
    values: list[ManualClarificationFieldIn] = Field(min_length=1, max_length=20)
    knowledge_basis: str = Field(min_length=3, max_length=1000)
    reason: str = Field(min_length=3, max_length=1000)
    attested_known_information: ExplicitReviewTrue

    @model_validator(mode="before")
    @classmethod
    def portable_manual_strings(cls, value):
        from fastapi import HTTPException
        stack = [value]
        while stack:
            item = stack.pop()
            if type(item) is str:
                try:
                    item.encode("utf-8", errors="strict")
                except UnicodeError as exc:
                    # Avoid FastAPI serializing the invalid raw input in a
                    # Pydantic error response.
                    raise HTTPException(422, "manual_clarification_invalid_text") from exc
            elif type(item) is dict:
                stack.extend(item.keys())
                stack.extend(item.values())
            elif type(item) in {list, tuple}:
                stack.extend(item)
        return value

    @field_validator("request_id", mode="before")
    @classmethod
    def canonical_uuid(cls, value):
        if type(value) is not str or str(UUID(value)) != value:
            raise ValueError("manual_clarification_request_id_invalid")
        return value

    @field_validator("knowledge_basis", "reason")
    @classmethod
    def safe_reason(cls, value):
        return _manual_text(value, 3, 1000)

    @field_validator("expected_source_fingerprint")
    @classmethod
    def exact_source_sha(cls, value):
        if type(value) is not str or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("manual_clarification_source_sha_invalid")
        return value

    @model_validator(mode="after")
    def unique_fields(self):
        fields = [item.field for item in self.values]
        if len(fields) != len(set(fields)):
            raise ValueError("manual_clarification_duplicate_field")
        return self


class ClarificationReviewIn(PreparationInput):
    expected_revision: int = Field(ge=0, strict=True)
    accept: bool = Field(strict=True)


class SourceChoicesIn(PreparationInput):
    candidate_ids: list[str] = Field(min_length=1, max_length=20)
    expected_evidence_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=1000)


class DeclarationProposalIn(PreparationInput):
    fields: list[Literal["currency", "total_amount", "incoterm", "incoterm_place", "gross_weight"]] = Field(min_length=0, max_length=5)
    goods_candidate_ids: list[str] = Field(default_factory=list, max_length=100)
    expected_line_evidence_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_evidence_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_scope: ExplicitReviewTrue

    @model_validator(mode="after")
    def selected_scope(self):
        import re
        if (not self.fields and not self.goods_candidate_ids) or (self.goods_candidate_ids and
                (not self.expected_line_evidence_fingerprint or
                 len(set(self.goods_candidate_ids)) != len(self.goods_candidate_ids) or
                 any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
                     for value in self.goods_candidate_ids))):
            raise ValueError("proposal_fields_and_reviewed_scope_required")
        return self


class PreparationFormSourceIn(DeclarationProposalIn):
    draft_id: int = Field(gt=0, strict=True)
    expected_proposal_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class GoodsProjectionIn(PreparationInput):
    expected_dataset_id: int = Field(gt=0, strict=True)
    expected_dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_preflight_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_projection: ExplicitReviewTrue
    reason: str = Field(min_length=3, max_length=500)


class GoodsProjectionRefreshIn(GoodsProjectionIn):
    reviewed_correspondence: ExplicitReviewTrue


class DraftReviewIn(PreparationInput):
    request_id: UUID
    expected_dataset_id: int = Field(gt=0, strict=True)
    expected_dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_preflight_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_snapshot: ExplicitReviewTrue
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def portable_reason(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("review_reason_invalid_character")
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError("review_reason_invalid_character") from exc
        return value


class Ie515PreviewIn(PreparationInput):
    expected_dataset_id: int = Field(gt=0, strict=True)
    expected_dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_preflight_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    sender_role: Literal["declarant", "representative"]


class FormReviewCompletionIn(DraftReviewIn):
    expected_context_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReferencePlacementIn(PreparationInput):
    reference_index: int = Field(gt=0, strict=True)
    parent_path: str = Field(min_length=1, max_length=200)

    @field_validator("parent_path")
    @classmethod
    def portable_parent_path(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("reference_parent_path_invalid_character")
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError("reference_parent_path_invalid_character") from exc
        return value


class ReferenceProposalIn(PreparationInput):
    expected_dataset_id: int = Field(gt=0, strict=True)
    expected_dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_preflight_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_plan_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    placements: list[ReferencePlacementIn] = Field(default_factory=list, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def portable_request_strings(cls, value):
        # FastAPI's normal validation response echoes invalid input. Reject
        # non-UTF8 strings before field errors can echo them into JSONResponse.
        from fastapi import HTTPException
        stack = [value]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                try:
                    item.encode("utf-8", errors="strict")
                except UnicodeEncodeError as exc:
                    raise HTTPException(status_code=422, detail="reference_proposal_invalid_utf8") from exc
            elif isinstance(item, dict):
                stack.extend(item.keys())
                stack.extend(item.values())
            elif isinstance(item, (list, tuple)):
                stack.extend(item)
        return value


class ReferenceApplyIn(ReferenceProposalIn):
    placements: list[ReferencePlacementIn] = Field(min_length=1, max_length=100)
    expected_proposal_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: UUID
    reviewed_placements: Literal[True]
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reviewed_placements", mode="before")
    @classmethod
    def explicit_review(cls, value):
        if type(value) is not bool or value is not True:
            raise ValueError("reference_apply_review_required")
        return value

    @field_validator("reason")
    @classmethod
    def portable_reason(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("reference_apply_reason_invalid_character")
        value.encode("utf-8", errors="strict")
        return value
