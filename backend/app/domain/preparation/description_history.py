"""Retained dataset history only. Does not attest mutable source history."""
from copy import deepcopy
import hashlib
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_links as links, description_sources as sources
from app.domain.preparation import mass_freshness
from app.services.record_template import clean_tree

IDENTITY_KEYS = ('goods_identity_v1', 'mif_item_invoice_v1', 'mif_non_insurance_costs_v1')


class _TargetMissing(Exception):
    pass


def _base():
    return {'scope': 'description_saved_dataset_history_only', 'state': 'unavailable',
            'dataset_history_verified': False, 'source_change_history_verified': False,
            'versions_checked': 0, 'changed_versions': [], 'proof_sha256': None}


def _target(data, number):
    metadata = data['metadata']
    tree = metadata['declaration_template']
    if clean_tree(tree) != tree:
        raise ValueError('historical_tree_invalid')
    nodes, options = links._targets(tree)
    if number not in nodes:
        raise _TargetMissing('historical_target_missing')
    path = next(item['path'] for item in options if item['goods_item_number'] == number)
    return {'path': path, 'node': nodes[number],
            'identity_metadata': {key: {'present': key in metadata, 'value': metadata.get(key)}
                                  for key in IDENTITY_KEYS}}


def _evaluate_loaded_history(entry, history):
    """Pure per-entry projection over an internally loaded, validated chain."""
    try:
        request = links.DescriptionLinkIn.model_validate(entry['request']['link'])
        starts = [(version, old, data) for version, (old, data) in history.items()
                  if old['id'] == request.expected_dataset_id]
        if len(starts) != 1:
            raise ValueError('review_dataset_missing')
        start, old, data = starts[0]
        if old['dataset_sha256'] != request.expected_dataset_sha256:
            raise ValueError('review_dataset_changed')
        baseline = _target(data, request.target_goods_item_number)
        if sources.artifact_digest(baseline['node']) != request.expected_target_sha256:
            raise ValueError('review_target_changed')
        expected = sources.artifact_digest(baseline)
        changes, bindings = [], []
        for version, (version_row, snapshot) in sorted(history.items()):
            if version < start:
                continue
            try:
                current = sources.artifact_digest(_target(snapshot, request.target_goods_item_number))
            except _TargetMissing:
                current = None
            if current != expected:
                changes.append(version)
            bindings.append({'version_no': version, 'dataset_id': version_row['id'],
                             'dataset_sha256': version_row['dataset_sha256'], 'target_sha256': current})
        return {**_base(), 'state': 'changed' if changes else 'unchanged_in_retained_versions',
                'dataset_history_verified': True, 'versions_checked': len(bindings),
                'changed_versions': changes, 'proof_sha256': sources.artifact_digest(bindings)}
    except (mass_freshness._Problem, packages.DeclarationAttachmentConflictError,
            packages.DeclarationAttachmentValidationError, packages.DeclarationAttachmentNotFoundError,
            _TargetMissing, ValueError, KeyError, TypeError, OverflowError, RecursionError, SQLAlchemyError, HTTPException):
        return _base()


def _load_retained_history_in_session(db, draft_id, actor_id, record_id, expected_report):
    """Private full-chain read; never accepts a caller-provided chain or cache."""
    try:
        expected_digest = packages._digest(expected_report)
        report, _ = links._context(db, draft_id, actor_id, record_id)
        if packages._digest(report) != expected_digest:
            raise ValueError('history_record_binding_changed')
        row = db.execute(text('SELECT id,version_no FROM record_datasets WHERE id=:id AND record_id=:rid'),
                         {'id': report['dataset_id'], 'rid': record_id}).mappings().one()
        loaded = mass_freshness._history(db, record_id, row)
        chain = []
        history = {}
        for version, (old, snapshot) in sorted(loaded.items()):
            raw = {key: deepcopy(old[key]) for key in
                   ('id', 'version_no', 'dataset_json', 'dataset_sha256')}
            parsed = deepcopy(snapshot)
            chain.append({'version_no': version, 'row': raw, 'snapshot': parsed})
            history[version] = (raw, parsed)
        # _history validates its aggregate before fetching rows. Repeat the
        # bounds on materialized rows for READ COMMITTED changes between SELECTs.
        if (not chain or len(chain) > mass_freshness.MAX_VERSIONS
                or len(chain) != row['version_no']
                or [item['version_no'] for item in chain] != list(range(1, row['version_no'] + 1))
                or any(type(item['row']['dataset_json']) is not str for item in chain)
                or sum(len(item['row']['dataset_json']) for item in chain)
                > mass_freshness.MAX_HISTORY_CHARS
                or chain[-1]['row']['id'] != row['id']):
            raise ValueError('history_materialized_bounds_changed')
        # Keep the complete detached chain for per-entry evaluation. A compact
        # manifest binds exact raw bytes and typed parsed content without
        # serializing both large forms again as one temporary JSON document.
        manifest = [{'version_no': item['version_no'],
                     'id': item['row']['id'],
                     'stored_dataset_sha256': item['row']['dataset_sha256'],
                     'raw_utf8_sha256': hashlib.sha256(
                         item['row']['dataset_json'].encode('utf-8', errors='strict')).hexdigest(),
                     'parsed_sha256': packages._digest(item['snapshot'])}
                    for item in chain]
        fullchain_digest = packages._digest({
            'record_id': record_id, 'current_dataset_id': row['id'],
            'current_version_no': row['version_no'], 'versions': manifest})
        fresh, _ = links._context(db, draft_id, actor_id, record_id)
        if packages._digest(fresh) != expected_digest:
            raise ValueError('history_record_binding_changed')
        return history, fullchain_digest
    except packages.DeclarationAttachmentAccessError:
        raise
    except (mass_freshness._Problem, packages.DeclarationAttachmentError,
            ValueError, KeyError, TypeError, UnicodeError, OverflowError, RecursionError,
            SQLAlchemyError, HTTPException) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_retained_history_unavailable') from exc


def inspect_dataset_history_in_session(db, draft_id, actor_id, entry):
    """Caller supplies a validated review entry; authorize saved record again."""
    try:
        report, _ = links._context(db, draft_id, actor_id, entry['record_id'])
        row = db.execute(text('SELECT id,version_no FROM record_datasets WHERE id=:id AND record_id=:rid'),
                         {'id': report['dataset_id'], 'rid': entry['record_id']}).mappings().one()
        history = mass_freshness._history(db, entry['record_id'], row)
        result = _evaluate_loaded_history(entry, history)
        if result['state'] == 'unavailable':
            return result
        fresh, _ = links._context(db, draft_id, actor_id, entry['record_id'])
        if any(fresh[k] != report[k] for k in ('dataset_id', 'dataset_sha256', 'fingerprint')):
            raise ValueError('history_changed_during_inspection')
        return result
    except (mass_freshness._Problem, packages.DeclarationAttachmentConflictError,
            packages.DeclarationAttachmentValidationError, packages.DeclarationAttachmentNotFoundError,
            _TargetMissing, ValueError, KeyError, TypeError, OverflowError, RecursionError, SQLAlchemyError, HTTPException):
        return _base()
