"""Read-only adapter to saved Records versions and existing local EX export.

No Records endpoint imports: endpoints also depend on delivery infrastructure.
"""
import hashlib
import json
import math
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.domain.declarations import attachment_packager as packages


MAX_FROZEN_DATASET_BYTES = 4_000_000
MAX_FROZEN_NODES = 250_000
MAX_FROZEN_DEPTH = 128
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("non_finite_json_number")
    return parsed


def _reject_constant(_value):
    raise ValueError("non_finite_json_number")


def _bounded_json(data):
    """Reject values that cannot safely round-trip as bounded UTF-8 JSON."""
    stack = [(data, 1)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        if count > MAX_FROZEN_NODES or depth > MAX_FROZEN_DEPTH:
            raise ValueError("dataset_structure_limit")
        if isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str):
                    raise ValueError("dataset_key_invalid")
                key.encode("utf-8", errors="strict")
                stack.append((child, depth + 1))
        elif isinstance(value, list):
            stack.extend((child, depth + 1) for child in value)
        elif isinstance(value, str):
            value.encode("utf-8", errors="strict")
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("non_finite_json_number")
        elif value is not None and type(value) not in (bool, int):
            raise TypeError("dataset_value_invalid")


def _decode_frozen_dataset(raw, expected_sha):
    """Verify an exact stored JSON string or the legacy compact canonical digest.

    A materialized dict has no original bytes, so only its canonical digest is
    meaningful. Both modes still require strict, bounded JSON content.
    """
    raw_bytes = None
    try:
        if isinstance(raw, str):
            raw_bytes = raw.encode("utf-8", errors="strict")
            if len(raw_bytes) > MAX_FROZEN_DATASET_BYTES:
                raise packages.DeclarationAttachmentValidationError(["declaration_dataset_size_limit"])
            data = json.loads(raw, object_pairs_hook=_unique_object,
                              parse_constant=_reject_constant, parse_float=_finite_float)
        elif isinstance(raw, dict):
            data = raw
        else:
            raise packages.DeclarationAttachmentValidationError(["declaration_dataset_invalid"])
        if not isinstance(data, dict):
            raise packages.DeclarationAttachmentValidationError(["declaration_dataset_invalid"])
        _bounded_json(data)
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(canonical) > MAX_FROZEN_DATASET_BYTES:
            raise packages.DeclarationAttachmentValidationError(["declaration_dataset_size_limit"])
    except packages.DeclarationAttachmentValidationError:
        raise
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError) as exc:
        raise packages.DeclarationAttachmentValidationError(["declaration_dataset_invalid"]) from exc
    if (not isinstance(expected_sha, str) or _SHA256.fullmatch(expected_sha) is None
            or (hashlib.sha256(canonical).hexdigest() != expected_sha
                and (raw_bytes is None or hashlib.sha256(raw_bytes).hexdigest() != expected_sha))):
        raise packages.DeclarationAttachmentValidationError(["declaration_dataset_digest_mismatch"])
    return data


def search_frozen_declarations(draft_id, actor_id, query):
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 64:
        raise packages.DeclarationAttachmentValidationError(["declaration_search_query_required"])
    with packages.SessionLocal() as db:
        _, _, client_id = packages._context(db, draft_id, actor_id)
        try:
            rows = db.execute(text("SELECT r.id AS record_id, r.lrn, r.mrn, d.id AS dataset_id, d.version_no "
                "FROM records r JOIN record_datasets d ON d.record_id=r.id "
                "WHERE r.client_id=:client_id AND r.record_type='EX' AND d.status='frozen' "
                "AND d.version_no=(SELECT MAX(n.version_no) FROM record_datasets n WHERE n.record_id=r.id) "
                "AND LOWER(COALESCE(r.lrn,'')) LIKE LOWER(:query) ORDER BY r.id DESC LIMIT 50"),
                {"client_id": client_id, "query": "%" + query.strip() + "%"}).mappings().all()
        except SQLAlchemyError as exc:
            raise packages.DeclarationAttachmentConflictError("declaration_record_store_unavailable") from exc
        return [dict(r) for r in rows]


def load_frozen_dataset(db, record_id, dataset_id, client_id, *, lock_context=True):
    try:
        # Align with the existing Records lock convention. No transport writes.
        lock = " FOR UPDATE" if lock_context and db.get_bind().dialect.name == "postgresql" else ""
        record = db.execute(text("SELECT id, client_id, record_type, lrn, mrn FROM records WHERE id=:id" + lock),
                            {"id": record_id}).mappings().first()
        if not record or record["client_id"] != client_id:
            raise packages.DeclarationAttachmentAccessError("declaration_record_access_denied")
        row = db.execute(text("SELECT id, record_id, version_no, dataset_json, dataset_sha256, status "
                              "FROM record_datasets WHERE id=:id AND record_id=:record_id" + lock),
                         {"id": dataset_id, "record_id": record_id}).mappings().first()
        latest = db.execute(text("SELECT MAX(version_no) FROM record_datasets WHERE record_id=:id"),
                            {"id": record_id}).scalar()
    except SQLAlchemyError as exc:
        raise packages.DeclarationAttachmentConflictError("declaration_record_store_unavailable") from exc
    if not row or row["status"] != "frozen" or row["version_no"] != latest:
        raise packages.DeclarationAttachmentConflictError("declaration_dataset_not_latest_frozen")
    raw = _decode_frozen_dataset(row["dataset_json"], row["dataset_sha256"])
    if record["record_type"] != "EX" or not record["lrn"]:
        raise packages.DeclarationAttachmentValidationError(["saved_export_declaration_required"])
    return dict(record), dict(row), raw


def reference_occurrences(tree):
    occurrences = []

    def walk(node, tags=(), path=""):
        tag = node["tag"]
        tags = (*tags, tag)
        valid = ((tag == "SupportingDocument" and tags[-2] in {"GoodsShipment", "GoodsItem"})
                 or (tag == "TransportDocument" and tags[-2] in {"Consignment", "GoodsItem"}))
        if valid:
            leaves = {c["tag"]: c.get("text", "").strip() for c in node.get("children", [])}
            occurrences.append({"kind": "transport" if tag == "TransportDocument" else "supporting",
                                "code": leaves.get("type"), "number": leaves.get("referenceNumber"), "path": path})
        counters = {}
        for child in node.get("children", []):
            name = child["tag"]
            counters[name] = counters.get(name, 0) + 1
            walk(child, tags, path + "/" + name + "[" + str(counters[name]) + "]")

    walk(tree, path="/Declaration")
    return occurrences


def reconcile_references(tree, plan):
    occurrences = reference_occurrences(tree)
    actual = {(r["kind"], r["code"], r["number"]) for r in occurrences}
    selected = {(r.kind, r.code, r.number) for r in packages.submission_references(plan) if r.kind != "additional"}
    if actual != selected:
        # Never leak another record's data in errors; callers already enforce tenant.
        raise packages.DeclarationAttachmentValidationError(["declaration_attachment_references_mismatch"])
    return occurrences
