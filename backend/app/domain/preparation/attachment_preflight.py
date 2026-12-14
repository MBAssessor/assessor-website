"""Read-only, narrow reference-presence preview for a saved EX draft."""
from __future__ import annotations

import hashlib
import json
import re
from zipfile import BadZipFile, ZipFile

from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.record_adapter import reference_occurrences
from app.domain.preparation.saved_forms import _positive_int, _valid_time
from app.models.draft_document import DraftDocument
from app.services.document_pipeline import _package_hash


_UNRESOLVED = ["reference_level_and_goods_membership", "date_and_page_binding", "business_rules"]


def _archive_references(db, client_id, tree, occurrences):
    """Only an actually confirmed exporter contract can explain a non-file 9L32.

    Do not exempt arbitrary references by code. The archive check validates the
    party, current confirmation, contract number/date and actual form projection.
    """
    refs = [r for r in occurrences if r['kind'] == 'supporting' and r['code'] == '9L32']
    if not refs:
        return [], None
    from app.services import exporter_archive
    check = exporter_archive.check(db, client_id, tree)
    if check.get('ready') is not True or not isinstance(check.get('binding'), dict):
        return [], None
    return refs, check['binding']


def _canonical_package(db, draft, docs, client_id, record, tree, plan, actor_user_id):
    """Reproduce a technical recipe using current context and exact local bytes.

    The authenticated current actor is mandatory; a historical recipe author is
    never substituted. This performs no view audit, scan, approval or write.
    Existing CLEAN receipts are checked but are not described as a fresh AV scan.
    """
    from app.domain.document_register import attachment_bundle as bundle
    from app.services.record_xml_artifacts import load_bytes
    if not _positive_int(actor_user_id):
        raise ValueError('attachment_bundle_actor_required')
    if not _positive_int(record.get('id')) or record.get('client_id') != client_id:
        raise ValueError('attachment_bundle_record_not_owned')
    # Reauthorize before any file or recipe inspection, even for direct callers.
    authorized, _, owner = packages._context(db, draft.id, actor_user_id)
    if authorized.id != draft.id or owner != client_id:
        raise ValueError('attachment_bundle_record_not_owned')
    ledger = bundle._ledger(draft)
    selected = [item for item in ledger['items'] if item['manifest'].get('record_id') == record['id']]
    if not selected:
        raise ValueError('attachment_bundle_missing')
    item = selected[-1]
    manifest = item['manifest']
    observed = bundle.binding._observe(db, draft, docs, client_id, actor_user_id, record['id'])
    fingerprint = packages._digest({'contract_version': 1, 'draft_id': draft.id,
                                    'client_id': client_id, 'observed': observed})
    state = bundle._response(item, fingerprint)
    descriptor = {'kind': bundle.SCOPE, 'state': 'stale', 'approved': False,
                  'approved_by': None, 'approved_at': None,
                  'receipt_sha256': item['receipt_sha256'],
                  'manifest_sha256': packages._digest(manifest),
                  'dataset_id': manifest.get('dataset_id'),
                  'dataset_sha256': manifest.get('dataset_sha256'),
                  'binding_fingerprint': item['binding_fingerprint'],
                  'current_binding_fingerprint': fingerprint,
                  # Evidence stays stable across a new declaration output version.
                  'source_context_sha256': packages._digest({
                      key: value for key, value in observed.items() if key not in {'record', 'xml'}}),
                  'bytes_reverified_now': False, 'fresh_AV_scan': False,
                  'final_binding_persisted': False, 'ready_for_submission': False}
    if not state['current']:
        return descriptor, ['attachment_bundle_stale']
    saved = observed['record']
    if (manifest.get('client_id') != client_id or manifest.get('draft_id') != draft.id
            or manifest.get('dataset_id') != saved['latest_dataset_id']
            or manifest.get('dataset_sha256') != saved['dataset_sha256']
            or manifest.get('version_no') != saved['latest_version_no']
            or manifest.get('lrn') != record['lrn'] or saved['lrn'] != record['lrn']
            or saved['mrn'] != record['mrn'] or saved['archived']
            or saved['mrn'] or saved['status'] != 'draft'
            or not observed['source_current'] or not observed['policy']['current']
            or not observed['xml']['metadata_current'] or not observed['xml']['xsd_valid']
            or manifest.get('base_XML_sha256') != observed['xml']['xml_sha256']
            or manifest.get('source_fingerprint') != observed['source_fingerprint']
            or manifest.get('registry_revision') != observed['registry_revision']
            or manifest.get('registry_sha256') != observed['registry_sha256']
            or manifest.get('plan_fingerprint') != observed['policy']['plan_fingerprint']
            or manifest.get('binding_fingerprint') != fingerprint
            or manifest.get('state') != 'prepared_review'
            or manifest.get('attachment_mime') != bundle.PDF_MIME_TYPE
            or manifest.get('mime_codelist') != bundle.MIME_CODELIST
            or manifest.get('numbering_policy') != packages.attachment_numbering.POLICY
            or manifest.get('numbering') != packages.attachment_numbering.numbering_map(plan)):
        raise ValueError('attachment_bundle_context_invalid')
    row = db.execute(text('SELECT dataset_json,dataset_sha256 FROM record_datasets '
                          'WHERE record_id=:rid AND id=:did'),
                     {'rid': record['id'], 'did': saved['latest_dataset_id']}).mappings().one()
    encoded = row['dataset_json']
    if (not isinstance(encoded, str) or hashlib.sha256(encoded.encode()).hexdigest() != row['dataset_sha256']
            or row['dataset_sha256'] != saved['dataset_sha256']
            or json.loads(encoded).get('metadata', {}).get('declaration_template') != tree):
        raise ValueError('attachment_bundle_form_changed')
    entries = bundle._parts(plan, observed)
    if manifest.get('parts') != entries or manifest.get('part_count') != len(entries):
        raise ValueError('attachment_bundle_parts_changed')
    jobs = bundle.jobs._load(draft)
    by_id = {job['job_id']: job for job in jobs['jobs']}
    def read_part(entry):
        job = by_id[entry['job_id']]
        event = bundle.jobs._latest(jobs, entry['job_id'])
        part = event['details']['parts'][entry['part_number'] - 1]
        scan = part['scan']
        if (job['client_id'] != client_id or job['draft_id'] != draft.id
                or event['state'] != 'needs_review' or scan.get('status') != 'CLEAN'
                or scan.get('output_sha256') != entry['sha256']
                or part['manifest']['output_sha256'] != entry['sha256']
                or part['manifest']['output_size'] != entry['size']):
            raise ValueError('attachment_bundle_scan_receipt_invalid')
        return bundle.jobs._read_output(job, {'size': entry['size'], 'sha256': entry['sha256']},
                                        part=entry['part_number'])
    xml, _, _ = load_bytes(db, record['id'], saved['latest_dataset_id'], client_id,
                           expected_dataset_sha256=saved['dataset_sha256'],
                           expected_xml_sha256=manifest['base_XML_sha256'])
    if hashlib.sha256(xml).hexdigest() != manifest['base_XML_sha256']:
        raise ValueError('attachment_bundle_XML_changed')
    full, check = bundle._assemble(xml, plan, entries, read_part)
    if (len(full) != manifest.get('XML_size') or hashlib.sha256(full).hexdigest() != manifest.get('XML_sha256')
            or check.get('valid') is not True or check.get('schema_sha256') != manifest.get('schema_sha256')
            or manifest.get('XSD_valid') is not True):
        raise ValueError('attachment_bundle_XML_changed')
    return {**descriptor, 'state': 'prepared', 'bytes_reverified_now': True,
            'XML_sha256': manifest['XML_sha256'], 'XML_size': len(full),
            'part_count': len(entries), 'XSD_valid': True,
            'historical_CLEAN_receipts_match': True}, []


def _manifest_sha(path, stored, plan, draft_id, client_id, current_data):
    """Hash the bounded manifest; never return its untrusted content."""
    with ZipFile(path) as archive:
        info = archive.getinfo("manifest.json")
        if info.file_size > 2_000_000:
            raise ValueError("manifest_size_limit")
        with archive.open(info) as stream:
            payload = stream.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("manifest_size_limit")
        manifest = json.loads(payload)
        if (not isinstance(manifest, dict) or manifest.get("schema_version") != 2
                or manifest.get("state") != "prepared" or manifest.get("draft_id") != draft_id
                or manifest.get("client_id") != client_id
                or manifest.get("fingerprint") != stored["fingerprint"]
                or manifest.get("source_fingerprint") != stored["source_fingerprint"]
                or manifest.get("declaration_version") != plan.declaration_version
                or manifest.get("lrn") != plan.lrn or manifest.get("mrn") != plan.mrn
                or manifest.get("declaration_snapshot") != current_data
                or manifest.get("references") != [r.model_dump(mode="json") for r in plan.references]
                or manifest.get("excluded") != [e.model_dump(mode="json") for e in plan.excluded]):
            raise ValueError("manifest_context_mismatch")
        numbered = packages.submission_references(plan)
        if any(a.number != b.number for a,b in zip(plan.references, numbered)):
            if (manifest.get("submission_numbering_policy") != packages.attachment_numbering.POLICY
                    or manifest.get("submission_numbering") != packages.attachment_numbering.numbering_map(plan)
                    or manifest.get("submission_references") != [r.model_dump(mode="json") for r in numbered]):
                raise ValueError("manifest_submission_numbering_mismatch")
        return hashlib.sha256(payload).hexdigest()


def inspect_attachment_preflight_in_session(db, draft, client_id, record, tree, *, actor_user_id=None):
    """Caller has checked draft/record ownership and holds its DB session/locks."""
    occurrences = reference_occurrences(tree)
    result = {
        "scope": "draft_attachment_presence_only", "state": "unavailable",
        "identity": {"lrn_matches": None, "mrn_matches": None},
        "plan": None, "package": None, "canonical_occurrences": occurrences,
        "plan_references": [],
        "comparison": {"scope": "kind_code_number_presence_only", "matches": None,
                       "missing_in_plan": [], "missing_in_form": []},
        "issues": [], "unresolved_scopes": _UNRESOLVED,
        "changed": False, "ready_for_submission": False, "handoff_available": False,
    }
    source_fingerprint = None
    stored_fingerprint = None
    try:
        docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft.id)
                               .order_by(DraftDocument.id)))
        if len(docs) > 30:
            raise ValueError("attachment_count_limit")
        source_fingerprint = packages._digest(packages._snapshot(draft, docs))
        stored = (draft.extracted_data or {}).get("_attachment_plan")
        raw_fingerprint = stored.get("fingerprint") if isinstance(stored, dict) else None
        stored_fingerprint = (raw_fingerprint if isinstance(raw_fingerprint, str)
                              and re.fullmatch(r"[0-9a-f]{64}", raw_fingerprint) else "invalid")
        if not isinstance(stored, dict):
            result["issues"].append("attachment_plan_missing")
        else:
            stored, plan = packages._plan(draft, docs)
            if (not isinstance(stored.get("fingerprint"), str)
                    or len(stored["fingerprint"]) != 64
                    or packages._digest({"source_fingerprint": stored["source_fingerprint"],
                                         "selection": stored["selection"]}) != stored["fingerprint"]):
                raise ValueError("attachment_plan_invalid")
            result["plan"] = {"fingerprint": stored["fingerprint"],
                              "source_fingerprint": stored["source_fingerprint"],
                              "declaration_version_label": plan.declaration_version,
                              "lrn": plan.lrn, "mrn": plan.mrn}
            result["plan_references"] = [
                {"index": index, "kind": ref.kind, "code": ref.code, "number": ref.number,
                 "date": ref.date.isoformat() if ref.date else None,
                 "logical_type": ref.logical_type,
                 "missing_reason": ref.missing_reason,
                 "files": [{"document_id": f.document_id, "pages": f.pages} for f in ref.files]}
                for index, ref in enumerate(packages.submission_references(plan), start=1)]
            record_lrn, record_mrn = record["lrn"], record["mrn"]
            result["identity"] = {
                "lrn_matches": bool(isinstance(record_lrn, str) and record_lrn
                                    and plan.lrn == record_lrn),
                "mrn_matches": bool(plan.mrn == record_mrn),
            }
            archive_refs, archive_binding = _archive_references(db, client_id, tree, occurrences)
            result['registry_references'] = archive_refs
            result['exporter_archive_binding'] = archive_binding
            exempt = {(r['kind'], r['code'], r['number']) for r in archive_refs}
            actual = {(r["kind"], r["code"], r["number"]) for r in occurrences}
            selected = {(r.kind, r.code, r.number) for r in packages.submission_references(plan)
                        if r.kind != "additional"} | exempt
            result["comparison"] = {
                "scope": "kind_code_number_presence_only", "matches": actual == selected,
                "missing_in_plan": [{"kind": k, "code": c, "number": n}
                                    for k, c, n in sorted(actual - selected, key=_reference_sort)],
                "missing_in_form": [{"kind": k, "code": c, "number": n}
                                    for k, c, n in sorted(selected - actual, key=_reference_sort)],
            }
            if not all(result["identity"].values()):
                result["issues"].append("attachment_plan_identity_mismatch")
            if actual != selected:
                result["issues"].append("attachment_reference_presence_mismatch")
            try:
                from app.domain.document_register import attachment_bundle as bundle
                if bundle.KEY in (draft.extracted_data or {}):
                    result['package'], canonical_issues = _canonical_package(
                        db, draft, docs, client_id, record, tree, plan, actor_user_id)
                    result['issues'].extend(canonical_issues)
                    if result['package']['state'] == 'stale':
                        result['state'] = 'mismatch'
                    else:
                        result['state'] = 'matched' if not result['issues'] else 'mismatch'
                    # Never silently fall back to an older ZIP when a canonical
                    # recipe is stale, invalid or unavailable.
                    result['fingerprint'] = packages._digest({
                        **result, 'source_fingerprint_now': source_fingerprint,
                        'stored_plan_fingerprint': stored_fingerprint})
                    return result
                path, package = packages._verified_package(db, draft, docs, client_id)
                if package.get("state") not in {"prepared", "approved"}:
                    raise ValueError("attachment_package_state_invalid")
                if package["state"] == "approved" and (not _positive_int(package.get("approved_by"))
                        or not _valid_time(package.get("approved_at"))):
                    raise ValueError("attachment_approval_metadata_invalid")
                if package["state"] == "prepared" and (package.get("approved_by") is not None
                        or package.get("approved_at") is not None):
                    raise ValueError("attachment_approval_metadata_invalid")
                result["package"] = {
                    "state": package["state"], "filename": path.name,
                    "zip_sha256": _package_hash(path),
                    "manifest_sha256": _manifest_sha(path, stored, plan, draft.id,
                                                      client_id, packages._snapshot(draft, docs)["data"]),
                    "approved_by": package.get("approved_by"),
                    "approved_at": package.get("approved_at"),
                }
            except (packages.DeclarationAttachmentError, HTTPException, ValidationError, ValueError, UnicodeError,
                    TypeError, AttributeError, KeyError, OSError, BadZipFile, IndexError):
                result["issues"].append("attachment_package_unavailable")
            if result["package"]:
                result["state"] = ("matched" if not result["issues"] else "mismatch")
    except (packages.DeclarationAttachmentError, ValidationError, ValueError, UnicodeError, TypeError,
            AttributeError, KeyError, OSError, SQLAlchemyError):
        result["issues"].append("attachment_plan_unavailable")
    # Bind even unavailable snapshots to current draft/document metadata and plan identity.
    result["fingerprint"] = packages._digest({
        **result, "source_fingerprint_now": source_fingerprint,
        "stored_plan_fingerprint": stored_fingerprint,
    })
    return result


def _reference_sort(values):
    return tuple("" if value is None else value for value in values)
