"""Explicit original-unit review within the existing immutable goods save.

No OCR correction, automatic approval, whole-document total fallback or new
ledger. Every physical row and independently printed total must be complete.
"""
from copy import deepcopy
from decimal import Decimal
from typing import Annotated, Literal
from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_serializer
from app.domain.document_register.contracts import StrictContract, _uuid, _safe

SHA = Annotated[StrictStr, Field(pattern=r'^[a-f0-9]{64}$', max_length=64)]


class AggregatePackage(StrictContract):
    package_id: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    type_code: Annotated[StrictStr, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,34}$')]
    count: Annotated[StrictInt, Field(ge=1, le=200)]
    marks: Annotated[StrictStr, Field(min_length=1, max_length=300)]
    parent_package_id: None


class AggregateConversion(StrictContract):
    version: Annotated[StrictInt, Field(ge=1, le=1)]
    reviewed: StrictBool
    previous_goods_revision: Annotated[StrictInt, Field(ge=1)]
    previous_packages: Annotated[list[AggregatePackage], Field(min_length=1, max_length=1)]

    @field_validator('reviewed')
    @classmethod
    def explicit(cls, value):
        if value is not True:
            raise ValueError('packing_aggregate_review_required')
        return value


def compatible_aggregate(old, line, rows, packing_number, conversion, goods_revision, other_lines):
    """Exact operator conversion, not a heuristic for unknown aggregate marks.

    Existing ledger retains the complete aggregate. It is replaced, never
    added as a parent/count beside the physical pallets. Unknown marks HOLD.
    """
    if not old or conversion['previous_goods_revision'] != goods_revision:
        return False
    previous = conversion['previous_packages']
    if previous != old.get('packages') or len(previous) != 1 or not rows:
        return False
    aggregate = previous[0]
    ids = [row['package_id'] for row in rows]
    if any(not value.isascii() or not value.isdigit() for value in ids):
        return False
    numbers = sorted(int(value) for value in ids)
    if (len(set(ids)) != len(ids) or numbers[-1] - numbers[0] + 1 != len(numbers)
            or any(number != numbers[0] + index for index, number in enumerate(numbers))
            or any(str(int(value)) != value for value in ids)):
        return False
    expected_marks = f"EURO pallets; pakavimo lapas{packing_number}, paletės{numbers[0]}–{numbers[-1]}"
    if (not packing_number or aggregate['marks'] != expected_marks
            or aggregate['count'] != len(rows) or aggregate['parent_package_id'] is not None
            or any(p['type_code'] != aggregate['type_code'] for p in line['packages'])
            or any(any(p['package_id'] == aggregate['package_id'] for p in other.get('packages', []) or [])
                   for other in other_lines if other['line_id'] != line['line_id'])):
        return False
    # This operation cannot change the business identity, values or weights.
    def context(value):
        result = deepcopy(value)
        for key in ('packages', 'packing_allocation', 'manual_reason'):
            result.pop(key, None)
        return result
    return context(old) == context(line)


class PackingAllocation(StrictContract):
    version: Annotated[StrictInt, Field(ge=1, le=1)]
    packing_logical_id: StrictStr
    source_sha256: SHA
    source_fingerprint: SHA
    packing_review_fingerprint: SHA
    registry_revision: Annotated[StrictInt, Field(ge=1)]
    goods_revision: Annotated[StrictInt, Field(ge=0)]
    link_revision: Annotated[StrictInt, Field(ge=1)]
    link_receipt_sha256: SHA
    unit: Literal['kg']
    original_page: Annotated[StrictInt, Field(ge=1, le=20)]
    unit_reviewed: StrictBool
    reason: Annotated[StrictStr, Field(min_length=3, max_length=700)]
    aggregate_conversion: AggregateConversion | None = None
    _identity = field_validator('packing_logical_id')(_uuid)

    @model_serializer(mode='wrap')
    def historical_shape(self, handler):
        result = handler(self)
        if self.aggregate_conversion is None:
            result.pop('aggregate_conversion', None)
        return result

    @field_validator('unit_reviewed')
    @classmethod
    def explicit(cls, value):
        if value is not True:
            raise ValueError('packing_original_unit_review_required')
        return value

    @field_validator('reason')
    @classmethod
    def safe_reason(cls, value):
        _safe(value)
        if value != value.strip():
            raise ValueError('packing_unit_reason_invalid')
        return value


def validate_allocations(db, draft, docs, client_id, actor_id, source, request, ledger, *, lock_sources=True):
    from app.domain.declarations import attachment_packager as packages
    from app.domain.document_register import reviews, preview, document_links as links
    from app.domain.document_register.packing_analysis import analyze_packing
    def fail():
        raise packages.DeclarationAttachmentConflictError('document_goods_packing_review_changed')
    allocations = [line for line in request['lines'] if line.get('packing_allocation')]
    if not allocations:
        return []
    if len({line['packing_allocation']['packing_logical_id'] for line in allocations}) != len(allocations):
        fail()
    registry_ledger = reviews._ledger(draft, client_id)
    registry = reviews._response(draft, registry_ledger, source)
    link_ledger = links._load(draft, client_id)
    link_state = links._response(draft, link_ledger, source, registry_ledger, registry)
    previous = ledger['entries'][-1] if ledger['entries'] else None
    previous_lines = {line['line_id']: line for line in previous['request']['lines']} if previous else {}
    previous_evidence = {item['line_id']: item for item in previous['report'].get('packing_unit_decisions', [])} if previous else {}
    result = []
    for line in allocations:
        proof = line['packing_allocation']
        old = previous_lines.get(line['line_id'])
        from app.domain.document_register.document_fact_allocation import factual_enrichment_only
        carried = bool(old and factual_enrichment_only(old,line) and line['line_id'] in previous_evidence)
        if (proof['source_fingerprint'] != source['source_fingerprint']
                or proof['registry_revision'] != registry['revision']
                or (proof['link_revision'] > link_ledger['revision'] if carried else proof['link_revision'] != link_ledger['revision'])
                or not carried and proof['goods_revision'] != ledger['revision']):
            fail()
        linked = next((row for row in link_state['links'] if row['state'] == 'current'
            and row['packing_logical_id'] == proof['packing_logical_id']
            and row['invoice_logical_id'] == line['logical_document_id']
            and row['receipt_sha256'] == proof['link_receipt_sha256']), None)
        packing = next((row for row in registry['documents'] if row['confirmed']
            and row['logical_id'] == proof['packing_logical_id'] and row['document_kind'] == 'packing_list'), None)
        if (not linked or not packing
                or not packing['page_start'] <= proof['original_page'] <= packing['page_end']):
            fail()
        doc = next((doc for doc in docs if doc.id == packing['document_id']), None)
        if doc is None or doc.sha256 != proof['source_sha256']:
            fail()
        review, receipt = preview._source(db, draft, doc, client_id, lock=lock_sources)
        from app.domain.document_register.reconciliation_jobs import load_current_layouts
        from app.domain.document_register.reconciliation_layout import cached_layout, select_layout
        layout = select_layout(review, doc.sha256, (receipt.extraction or {}).get('layout_v1'),
            load_current_layouts(db, draft, docs, client_id).get(doc.id),
            cached_layout(doc.sha256, review['text']))
        if layout is None:
            fail()
        analysis = analyze_packing(review, {'logical_document_id': packing['logical_id'],
            'document_id': doc.id, 'source_sha256': doc.sha256, 'document_kind': 'packing_list',
            'page_start': packing['page_start'], 'page_end': packing['page_end']}, layout)
        if analysis['review_fingerprint'] != proof['packing_review_fingerprint']:
            fail()
        allowed = {'packing_summary_missing_or_ambiguous', 'packing_mass_unit_requires_review', 'packing_summary_low_confidence'}
        printed = analysis.get('printed_total_observation')
        rows = analysis['rows']
        if (any(issue['code'] not in allowed for issue in analysis['issues']) or not printed
                or proof['original_page'] != printed['page'] or not rows
                or printed['package_count']['value'] != len(rows)
                or len({r['package_id'] for r in rows}) != len(rows)
                or any(r['issues'] for r in rows) or line['mass_unit'] != 'kg'
                or not line['manual_reason']):
            fail()
        for field in ('net_weight', 'gross_weight'):
            if any(row[field] is None for row in rows):
                fail()
            total = sum((Decimal(row[field]) for row in rows), Decimal(0))
            if (total != Decimal(printed['fields'][field]['value']) or line.get(field) is None
                    or Decimal(line[field]) != total):
                fail()
        expected_ids = {f"pallet:{doc.sha256[:16]}:{row['package_id']}": row['package_id'] for row in rows}
        packages_in = line.get('packages') or []
        if (len(packages_in) != len(expected_ids)
                or {p['package_id'] for p in packages_in} != set(expected_ids)
                or len({p['type_code'] for p in packages_in}) != 1
                or any(p['count'] != 1 or p['marks'] != expected_ids[p['package_id']]
                       or p['parent_package_id'] is not None for p in packages_in)
                or any(other['line_id'] != line['line_id'] and
                       any(p['package_id'] in expected_ids for p in other.get('packages', []) or [])
                       for other in request['lines'])):
            fail()
        conversion = proof.get('aggregate_conversion')
        changed_packages = bool(old and old.get('packages') and old['packages'] != packages_in)
        if changed_packages:
            if not conversion or carried or not compatible_aggregate(old, line, rows,
                    packing.get('document_number'), conversion, ledger['revision'], request['lines']):
                fail()
        elif conversion and not carried:
            # A historical conversion may only be carried with identical item
            # context and its previously validated evidence, never reinterpreted.
            fail()
        result.append(deepcopy(previous_evidence[line['line_id']]) if carried else {
            'line_id': line['line_id'], 'actor_id': actor_id, 'kind': 'operator_original_unit_review',
            'unit': 'kg', 'is_ocr_fact': False, 'source': deepcopy(proof),
            'printed_totals': deepcopy(printed), 'physical_package_count': len(rows)})
    return result


def project_assignments(proposal, goods_state, goods_ledger, analyses, decisions):
    """Expose validated Goods-Save pallet assignments without inventing OCR joins.

    A saved invoice item ID is not an OCR invoice-row ID. These operator
    associations therefore never merge pallet masses into the OCR proposal.
    Only the exact source-anchor task is settled; all other tasks stay TODO.
    Caller must obtain decisions from validate_allocations in this session.
    """
    if not goods_state['source_current'] or not decisions or not goods_ledger['entries']:
        return
    receipt = goods_ledger['entries'][-1]['receipt_sha256']
    original = {row['line_id']: row for row in proposal['original_lines']}
    links = {row['line_id']: row for row in proposal['line_links']}
    resolved, unresolved = [], []
    for decision in decisions:
        saved = next((line for line in goods_state['lines'] if line['line_id'] == decision['line_id']), None)
        proof = decision['source']
        analysis = next((item for item in analyses if item['logical_document_id'] == proof['packing_logical_id']
                         and item['review_fingerprint'] == proof['packing_review_fingerprint']
                         and item['source_sha256'] == proof['source_sha256']), None)
        if saved is None or analysis is None:
            continue
        for physical in analysis['rows']:
            matches = [row for row in original.values() if row['logical_document_id'] == analysis['logical_document_id']
                and any(ref['kind'] == 'package' and ref['value'] == physical['package_id']
                        and ref['evidence'] == physical['package_evidence'] for ref in row['references'])]
            row = matches[0] if len(matches) == 1 else None
            link = links.get(row['line_id']) if row else None
            if not link or link['state'] != 'unassigned' or link['invoice_line_ids']:
                unresolved.append({'packing_logical_id': analysis['logical_document_id'],
                    'package_id': physical['package_id'], 'reason': 'exact_unassigned_source_anchor_unavailable'})
                continue
            link.update(state='operator_confirmed', basis='reviewed_saved_goods_pallet_assignment',
                saved_goods_line_ids=[saved['line_id']], goods_receipt_sha256=receipt)
            resolved.append({'source_line_id': row['line_id'], 'saved_goods_line_id': saved['line_id'],
                'invoice_logical_id': saved['logical_document_id'], 'package_id': physical['package_id'],
                'physical_package_id': f"pallet:{analysis['source_sha256'][:16]}:{physical['package_id']}",
                'source_evidence': deepcopy(physical['package_evidence']), 'goods_receipt_sha256': receipt,
                'basis': 'operator_confirmed', 'is_automatic': False})
    settled = {item['source_line_id'] for item in resolved}
    proposal['tasks'] = [task for task in proposal['tasks'] if not
        (task['code'] == 'line_relationship_unassigned' and task['subject_id'] in settled)]
    proposal['operator_packing_assignments'] = resolved
    proposal['operator_packing_unresolved'] = unresolved
    from app.domain.document_register.cross_document import _digest
    proposal['proposal_fingerprint'] = _digest({key: value for key, value in proposal.items() if key != 'proposal_fingerprint'})
