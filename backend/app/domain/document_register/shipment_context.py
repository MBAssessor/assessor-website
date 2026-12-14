"""Read-only, source-bound worksheet gaps; never infer customs roles or readiness."""
from copy import deepcopy
import hashlib
import json
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import saved_forms, record_adapter
from app.domain.document_register import preview, reviews
from app.services.customs_forms import profile, inspect


PROFILE = 'ex-ie515-3.10'
COMMON = (
    ('Eksportuotojas', ('Exporter',), ('name', 'identificationNumber')),
    ('Deklarantas', ('Declarant',), ('name', 'identificationNumber')),
    ('Atstovas', ('Representative',), ('name', 'identificationNumber', 'status')),
    ('Eksporto muitinės įstaiga', ('CustomsOfficeOfExport',), ('referenceNumber',)),
    ('Išvežimo muitinės įstaiga', ('CustomsOfficeOfExit',), ('referenceNumber',)),
    ('Pateikimo muitinės įstaiga', ('CustomsOfficeOfPresentation',), ('referenceNumber',)),
)
PARTIES = ('name', 'identificationNumber', 'country', 'city', 'streetAndNumber', 'postcode')
MAX_EXCERPT = 600
MAX_EXCERPTS = 30


def _conflict():
    raise packages.DeclarationAttachmentConflictError('document_register_context_unavailable')


def _decode_dataset(raw, expected_sha):
    # Existing Records JSONB uses the spaced UTF-8 digest also verified by
    # saved_forms._verified_row. Validate its exact representation, then reuse
    # the bounded strict decoder. Do not recompute and trust an arbitrary SHA.
    if isinstance(raw, dict):
        record_adapter._bounded_json(raw)
        legacy = json.dumps(raw, ensure_ascii=False, sort_keys=True, allow_nan=False)
        if hashlib.sha256(legacy.encode('utf-8')).hexdigest() == expected_sha:
            return record_adapter._decode_frozen_dataset(legacy, expected_sha)
    return record_adapter._decode_frozen_dataset(raw, expected_sha)


def _children(node, tag):
    return [c for c in node.get('children', []) if c['tag'] == tag]


def _fields(node, tag, fields, label, path):
    rows = _children(node, tag)
    result = []
    for i, row in enumerate(rows, 1):
        values = {f: next((c.get('text', '') for c in row.get('children', []) if c['tag'] == f), '')
                  for f in fields} if fields else {'value': row.get('text', '')}
        result.append({'label': label, 'path': f'{path}/{tag}[{i}]', 'values': values,
                       'state': 'entered' if any(v.strip() for v in values.values()) else 'TODO'})
    return result or [{'label': label, 'path': f'{path}/{tag}', 'values': {}, 'state': 'TODO'}]


def declaration_gaps(tree):
    """All actual shipments/items; empty/partial input is never a validation verdict."""
    fields = []
    for label, tags, leaves in COMMON:
        fields.extend(_fields(tree, tags[0], leaves, label, 'Declaration'))
    goods_count = 0
    shipments = _children(tree, 'GoodsShipment')
    if not shipments:
        fields.append({'label': 'Siunta ir prekės', 'path': 'Declaration/GoodsShipment',
                       'values': {}, 'state': 'TODO'})
    for si, shipment in enumerate(shipments, 1):
        base = f'Declaration/GoodsShipment[{si}]'
        for tag, label in [('countryOfDestination', 'Paskirties šalis'), ('countryOfExport', 'Eksporto šalis')]:
            fields.extend(_fields(shipment, tag, (), label, base))
        consignments = _children(shipment, 'Consignment')
        if not consignments:
            fields.append({'label': 'Siuntos gavėjas', 'path': base + '/Consignment/Consignee', 'values': {}, 'state': 'TODO'})
        for ci, consignment in enumerate(consignments, 1):
            fields.extend(_fields(consignment, 'Consignee', PARTIES, 'Siuntos gavėjas', base + f'/Consignment[{ci}]'))
            location_path=base+f'/Consignment[{ci}]'
            fields.extend(_fields(consignment,'LocationOfGoods',('typeOfLocation','qualifierOfIdentification','authorisationNumber','additionalIdentifier','unLocode'),'Prekių buvimo / pateikimo vieta',location_path))
            for li,location in enumerate(_children(consignment,'LocationOfGoods'),1):
                fields.extend(_fields(location,'CustomsOffice',('referenceNumber',),'Prekių vietos muitinės įstaiga',location_path+f'/LocationOfGoods[{li}]'))
                fields.extend(_fields(location,'Address',('country','city','streetAndNumber','postcode'),'Faktinis prekių vietos adresas',location_path+f'/LocationOfGoods[{li}]'))
        items = _children(shipment, 'GoodsItem')
        if not items:
            fields.append({'label': 'Prekės', 'path': base + '/GoodsItem', 'values': {}, 'state': 'TODO'})
        for gi, item in enumerate(items, 1):
            goods_count += 1
            ip = base + f'/GoodsItem[{gi}]'
            for tag, label in [('goodsItemNumber', 'Prekės numeris'), ('descriptionOfGoods', 'Prekės aprašymas'),
                               ('countryOfOrigin', 'Prekės kilmė'), ('countryOfExport', 'Prekės eksporto šalis'),
                               ('countryOfDestination', 'Prekės paskirties šalis')]:
                fields.extend(_fields(item, tag, (), label, ip))
            fields.extend(_fields(item, 'Consignee', PARTIES, 'Prekės gavėjas (jei taikoma)', ip))
            fields.extend(_fields(item, 'Procedure', ('requestedProcedure', 'previousProcedure'), 'Prekės procedūra', ip))
            fields.extend(_fields(item, 'Packaging', ('typeOfPackages', 'numberOfPackages', 'shippingMarks'), 'Prekės pakuotė', ip))
    return fields, goods_count


def _latest(db, pointer, draft_id, client_id, *, allow_compatible_history=False):
    from app.models.order_draft import OrderDraft
    from app.domain.preparation.form_updates import current_pointer
    pointer=current_pointer(db,db.get(OrderDraft,draft_id),pointer['record_id'],client_id)
    link = saved_forms._verified_row(db, pointer, draft_id, client_id)
    if link is None:
        _conflict()
    row = db.execute(text('SELECT id,version_no,status,dataset_json,dataset_sha256 FROM record_datasets '
                          'WHERE record_id=:id ORDER BY version_no DESC LIMIT 1'),
                     {'id': pointer['record_id']}).mappings().first()
    if row is None or row['id'] != link['latest_dataset_id']:
        _conflict()
    data = _decode_dataset(row['dataset_json'], row['dataset_sha256'])
    meta = data.get('metadata', {})
    spec = profile(PROFILE)
    if (not isinstance(meta, dict) or meta.get('customs_form_id') != PROFILE
            or not isinstance(meta.get('preparation_source_v1'), dict)):
        _conflict()
    origin_catalog_sha256=meta['preparation_source_v1'].get('catalog_sha256')
    current_catalog_sha256=packages._digest(spec)
    revision={'origin_catalog_sha256':origin_catalog_sha256,
              'current_catalog_sha256':current_catalog_sha256,
              'schema_equal':True,'rules_review_required':False,
              'catalog_revision_status':'current'}
    if origin_catalog_sha256 != current_catalog_sha256:
        if allow_compatible_history is not True:
            _conflict()
        from app.services.customs_profile_history import compatible_history
        try:
            revision=compatible_history(origin_catalog_sha256,spec)
        except (ValueError,OSError):
            _conflict()
    tree = meta.get('declaration_template')
    # Existing catalog verifies shape/limits, while ordinary missing field issues remain visible.
    inspect(PROFILE, tree)
    fields, count = declaration_gaps(tree)
    return {**link, 'dataset_sha256': row['dataset_sha256'], 'catalog_sha256': origin_catalog_sha256, **revision,
            'fields': fields, 'goods_count': count}


def inspect_context(draft_id, actor_id, record_id=None):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=False)
        ledger = saved_forms._ledger(draft)
        initial_ledger = deepcopy(ledger)
        # All link/owner/dataset checks precede original byte access.
        if record_id is not None and (type(record_id) is not int or record_id <= 0
                or not any(p['record_id'] == record_id for p in ledger['items'])):
            raise packages.DeclarationAttachmentAccessError('document_register_record_not_linked')
        pointers = ledger['items'] if record_id is None else [p for p in ledger['items'] if p['record_id'] == record_id]
        records = [_latest(db, p, draft.id, client_id) for p in pointers]
        source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor_id, lock_context=False)
        registry = reviews._response(draft, reviews._ledger(draft, client_id), source)
        excerpts = []
        if registry['source_current']:
            confirmed = [d for d in registry['documents'] if d['confirmed']]
            for doc in docs:
                segments = [d for d in confirmed if d['document_id'] == doc.id]
                if not segments:
                    continue
                try:
                    review, _ = preview._source(db, draft, doc, client_id)
                except (ValueError, OSError):
                    _conflict()
                for page in review['pages']:
                    segments_on_page = [s for s in segments if s['page_start'] <= page['page'] <= s['page_end']]
                    if not segments_on_page or not page['text_available']:
                        continue
                    if len(excerpts) >= MAX_EXCERPTS:
                        break
                    start = page['start']; end = min(page['end'], start + MAX_EXCERPT)
                    excerpts.append({'document_id': doc.id, 'page': page['page'], 'sha256': doc.sha256,
                                     'start': start, 'end': end, 'text': review['text'][start:end],
                                     'logical_ids': [s['logical_id'] for s in segments_on_page],
                                     'truncated': end < page['end'], 'verified_fact': False})
        # Re-read metadata and evidence after private I/O; reject mixed snapshots.
        db.expire_all()
        fresh_draft, _, fresh_client = packages._context(db, draft_id, actor_id, lock=False)
        if fresh_client != client_id or saved_forms._ledger(fresh_draft) != initial_ledger:
            _conflict()
        fresh_source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor_id, lock_context=False)
        fresh_registry = reviews._response(fresh_draft, reviews._ledger(fresh_draft, client_id), fresh_source)
        if fresh_source['source_fingerprint'] != source['source_fingerprint'] or fresh_registry != registry:
            _conflict()
        # A concurrent update must not silently produce a mixed-version response.
        for record in records:
            latest = db.execute(text('SELECT id,dataset_sha256 FROM record_datasets WHERE record_id=:id '
                                     'ORDER BY version_no DESC LIMIT 1'), {'id': record['record_id']}).mappings().first()
            if latest is None or latest['id'] != record['latest_dataset_id'] or latest['dataset_sha256'] != record['dataset_sha256']:
                _conflict()
        return {'contract_version': 1, 'scope': 'document_shipment_context', 'draft_id': draft.id,
                'records': records, 'registry_revision': registry['revision'], 'source_current': registry['source_current'],
                'source_fingerprint': source['source_fingerprint'], 'excerpts': excerpts,
                'changed': False, 'ready_for_submission': False, 'handoff_available': False}
