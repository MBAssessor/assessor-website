"""Source-bound transport proposals; never writes a declaration or guesses a leg."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import re
import sqlite3

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile, inspect
from app.services.customs_code_validation import BASE

PATHS = {
    'border': ('GoodsShipment', 'Consignment', 'modeOfTransportAtBorder'),
    'inland': ('GoodsShipment', 'Consignment', 'inlandModeOfTransport'),
}
MODAL_CHANGE = re.compile(r'\b(?:multimodal\s+(?:transport|carriage)|combined\s+transport|rail\s+consignment|SMGS)\b', re.I)
OTHER_HEADER = re.compile(r'\b(?:air\s*waybill|bill\s+of\s+lading)\b', re.I)


def road_reference():
    path = BASE / 'imdas-20260925.sqlite'
    if not path.is_file():
        return None
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        day = date.today().isoformat()
        row = db.execute("SELECT 1 FROM entries WHERE list_id='465COM' AND code='3' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?) LIMIT 1", (day, day)).fetchone()
    return {'list_id': '465COM', 'code': '3', 'on': day, 'snapshot_sha256': sha256(path.read_bytes()).hexdigest()} if row else None


def invoice_shipment_scope(registry, source, selected_lines, ocr, layouts):
    """Bind one current CMR to the selected INV through verified box5 geometry.

    This proves shipment membership, not a vehicle identifier or a transport leg.
    Inputs are server-authorized reviews and the current saved projection only.
    """
    if (not selected_lines or not registry.get('source_current')
            or not (registry.get('applied') or {}).get('current')):
        return None
    selected = {line.get('logical_document_id') for line in selected_lines}
    if len(selected) != 1 or None in selected:
        return None
    transports = [r for r in registry.get('documents', []) if r['document_kind'] in ('cmr', 'awb')]
    if len(transports) != 1 or transports[0]['document_kind'] != 'cmr':
        return None
    row = transports[0]
    applied = registry['applied']['logical_ids']
    file = next((f for f in source.get('files', [])
                 if f['document_id'] == row['document_id'] and f.get('state') == 'available'), None)
    review, layout = ocr.get(row['document_id']), layouts.get(row['document_id'])
    if not row.get('confirmed') or row['logical_id'] not in applied or not file or not review or not layout:
        return None
    core = {'logical_document_id': row['logical_id'], 'document_kind': 'cmr',
            'document_id': row['document_id'], 'source_sha256': file['sha256'],
            'page_start': row['page_start'], 'page_end': row['page_end']}
    from app.domain.document_register.cmr_shipment_layout import extract, invoice_number
    try:
        link = extract(review, core, layout).get('invoice_reference')
    except (ValueError, OSError):
        return None
    number = invoice_number(link['value']) if link else None
    if not number:
        return None
    matches = [r for r in registry.get('documents', []) if r['document_kind'] == 'invoice'
               and invoice_number(r.get('document_number')) == number]
    if (len(matches) != 1 or not matches[0].get('confirmed')
            or matches[0]['logical_id'] not in selected or matches[0]['logical_id'] not in applied):
        return None
    return {'binding': 'cmr_box5_selected_invoice_v1', 'logical_document_id': row['logical_id'],
            'page': row['page_start'], 'invoice_logical_document_id': matches[0]['logical_id'],
            'invoice_reference': deepcopy(link)}


def candidates(registry, source, reviewed_fields, ocr, reference, shipment_scope=None):
    """Called only with server-authorized, byte-verified current source reviews.

    A reviewed CMR and its selected vehicle or verified selected INV must belong to this
    shipment. Other transport documents or modal-change evidence fail closed.
    AWB/rail/sea and multiple CMR need leg-specific review; no global default.
    """
    result = {'status': 'todo', 'todo': [], 'sources': [], 'fields': []}
    def todo(reason):
        return {**result, 'todo': [reason]}
    if not registry.get('source_current') or not (registry.get('applied') or {}).get('current'):
        return todo('transport_sources_stale')
    if not source.get('files') or any(f.get('state') != 'available' for f in source['files']):
        return todo('transport_source_unavailable')
    rows = [r for r in registry.get('documents', []) if r['document_kind'] in ('cmr', 'awb')]
    if not rows:
        return todo('transport_document_missing')
    if any(r['document_kind']=='other' for r in registry.get('documents', [])):
        return todo('transport_unclassified_document_requires_review')
    if len(rows) != 1 or rows[0]['document_kind'] != 'cmr':
        return todo('transport_legs_or_documents_require_review')
    row = rows[0]
    if not row['confirmed'] or row['logical_id'] not in registry['applied']['logical_ids']:
        return todo('transport_document_unconfirmed')
    vehicle = reviewed_fields.get('vehicle') or {}
    vehicle_scope = (vehicle.get('logical_document_id') == row['logical_id']
                     and row['page_start'] <= vehicle.get('page', 0) <= row['page_end'])
    invoice_scope = (shipment_scope and shipment_scope.get('binding') == 'cmr_box5_selected_invoice_v1'
                     and shipment_scope.get('logical_document_id') == row['logical_id']
                     and shipment_scope.get('page') == row['page_start'])
    if not vehicle_scope and not invoice_scope:
        return todo('transport_shipment_scope_not_reviewed')
    review = ocr.get(row['document_id'])
    if not review or not review.get('complete'):
        return todo('transport_ocr_incomplete')
    if any(MODAL_CHANGE.search(r.get('text', '')) for r in ocr.values()):
        return todo('transport_modal_change_requires_review')
    # Veterinary footnotes list possible accompanying documents. Only an actual
    # page header, not a mention deep in a certificate, can flag AWB/B/L here.
    if any(OTHER_HEADER.search(r['text'][p['start']:min(p['end'],p['start']+200)])
           for r in ocr.values() for p in r.get('pages', [])):
        return todo('transport_other_document_header_requires_review')
    pages = [p for p in review['pages'] if row['page_start'] <= p['page'] <= row['page_end']]
    if len(pages) != row['page_end'] - row['page_start'] + 1 or any(not p.get('text_available') for p in pages):
        return todo('transport_page_evidence_missing')
    excerpts = [review['text'][p['start']:p['end']] for p in pages]
    if not re.search(r'\bCMR\b', ' '.join(excerpts), re.I):
        return todo('transport_cmr_header_unreadable')
    if not reference or reference.get('list_id') != '465COM' or reference.get('code') != '3':
        return todo('transport_classifier_unavailable')
    file = next((f for f in source['files'] if f['document_id'] == row['document_id']), None)
    if not file:
        return todo('transport_source_unavailable')
    citation = {'logical_document_id': row['logical_id'], 'document_id': row['document_id'],
                'document_kind': 'cmr', 'document_number': row.get('document_number'),
                'page_start': row['page_start'], 'page_end': row['page_end'],
                'sha256': file['sha256'], 'review_sha256': preview._digest(review),
                'scope_source': deepcopy(vehicle if vehicle_scope else shipment_scope), 'excerpt': ' '.join(excerpts)[:300]}
    return {'status': 'proposed', 'todo': [], 'sources': [citation], 'classifier': deepcopy(reference),
            'fields': [{'field': name, 'path': 'Declaration/' + '/'.join(path), 'value': '3', 'source': deepcopy(citation)} for name, path in PATHS.items()],
            'notice': 'CMR kelių transporto pasiūlymas pasirinktai siuntai; jei atkarpos keičiasi, palikti TODO. Išsaugoti tik per esamą peržiūros srautą.'}


def apply_to_proposal(proposal, report):
    next_proposal = deepcopy(proposal)
    next_proposal['transport_modes'] = deepcopy(report)
    if report['status'] != 'proposed':
        return next_proposal
    tree = deepcopy(proposal['declaration'])
    # All-or-nothing: never replace a previously entered different transport mode.
    for item in report['fields']:
        node = tree
        for tag in PATHS[item['field']]:
            matches = [n for n in node.get('children', []) if n['tag'] == tag]
            if len(matches) > 1:
                next_proposal['transport_modes'].update(status='todo', todo=['transport_target_ambiguous'], fields=[])
                return next_proposal
            node = matches[0] if matches else {}
        if node.get('text') not in (None, '', item['value']):
            next_proposal['transport_modes'].update(status='todo', todo=['transport_existing_value_conflict'], fields=[])
            return next_proposal
    spec = profile('ex-ie515-3.10')
    for item in report['fields']:
        _set_leaf(tree, spec['tree'], PATHS[item['field']], item['value'])
    next_proposal['declaration'] = tree
    next_proposal['inspection'] = inspect('ex-ie515-3.10', tree)
    return next_proposal


VEHICLE_PATHS = {
    'sequence': ('GoodsShipment', 'Consignment', 'DepartureTransportMeans', 'sequenceNumber'),
    'departure_identification': ('GoodsShipment', 'Consignment', 'DepartureTransportMeans', 'identificationNumber'),
    'departure_identification_type': ('GoodsShipment', 'Consignment', 'DepartureTransportMeans', 'typeOfIdentification'),
}


def vehicle_candidates(registry, source, reviewed_fields, ocr, reference, transport_report=None):
    """Copy only the reviewed departure identifier, never nationality or border vehicle.

    A slash-separated identifier remains exactly as reviewed. It does not establish
    which registration is a tractor/trailer, their countries, or the border vehicle.
    Identification-type semantics require separate review, not a code guessed from
    the character pattern. This report never authorizes customs submission.
    """
    road = transport_report if transport_report is not None else candidates(registry, source, reviewed_fields, ocr, reference)
    result = {'status': 'todo', 'fields': [], 'sources': deepcopy(road.get('sources', [])),
              'todo': list(road.get('todo', [])), 'ready_for_submission': False}
    if road.get('status') != 'proposed':
        return result
    vehicle = reviewed_fields.get('vehicle') or {}
    value = vehicle.get('value')
    if (not isinstance(value, str) or not 1 <= len(value) <= 35 or value != value.strip()
            or any(ord(c) < 32 for c in value)):
        return {**result, 'todo': ['transport_departure_identifier_invalid']}
    citation = deepcopy(road['sources'][0])
    if (vehicle.get('logical_document_id') != citation['logical_document_id']
            or not citation['page_start'] <= vehicle.get('page', 0) <= citation['page_end']):
        return {**result, 'todo': ['transport_departure_identifier_scope_not_reviewed']}
    review = ocr[citation['document_id']]
    selected_page = vehicle['page']
    page = next((p for p in review['pages'] if p['page'] == selected_page), None)
    content = review['text'][page['start']:page['end']] if page else ''
    # Case and OCR whitespace may differ; do not modify the selected identifier.
    compact = lambda s: re.sub(r'\s+', '', s).casefold()
    if compact(value) not in compact(content):
        return {**result, 'todo': ['transport_departure_identifier_not_in_selected_page']}
    citation.update(selected_page=selected_page, reviewed_identifier=value)
    fields = [{'field': key, 'path': 'Declaration/' + '/'.join(VEHICLE_PATHS[key]),
               'value': '1' if key == 'sequence' else value, 'source': deepcopy(citation)}
              for key in ('sequence', 'departure_identification')]
    todo = ['transport_identification_type_requires_review',
            'transport_nationality_not_inferred', 'transport_border_vehicle_requires_review']
    from app.domain.document_register.transport_identification import identification_proposal
    identification = identification_proposal(content, value)
    if identification is not None:
        fields.append({'field': 'departure_identification_type',
                       'path': 'Declaration/' + '/'.join(VEHICLE_PATHS['departure_identification_type']),
                       'value': identification['value'],
                       'source': {**deepcopy(citation), 'identification_evidence': identification}})
        todo.remove('transport_identification_type_requires_review')
    return {**result, 'status': 'proposed', 'sources': [citation], 'fields': fields,
            'todo': todo,
            'notice': '18 laukelio identifikatorius iš patvirtinto CMR; registracijos tipas tik esant aiškiai originalo antraštei ir galiojančiam kodui. Šalis ir pasienio priemonė nespėjami.'}


def apply_vehicle_to_proposal(proposal, report):
    result = deepcopy(proposal)
    result['transport_vehicle'] = deepcopy(report)
    if report.get('status') != 'proposed':
        return result
    tree = deepcopy(proposal['declaration'])
    for item in report['fields']:
        node = tree
        for tag in VEHICLE_PATHS[item['field']]:
            matches = [n for n in node.get('children', []) if n['tag'] == tag]
            if len(matches) > 1:
                result['transport_vehicle'].update(status='todo', fields=[], todo=['transport_departure_target_ambiguous'])
                return result
            node = matches[0] if matches else {}
        if node.get('text') not in (None, '', item['value']):
            result['transport_vehicle'].update(status='todo', fields=[], todo=['transport_departure_existing_value_conflict'])
            return result
    spec = profile('ex-ie515-3.10')
    for item in report['fields']:
        _set_leaf(tree, spec['tree'], VEHICLE_PATHS[item['field']], item['value'])
    result['declaration'] = tree
    result['inspection'] = inspect('ex-ie515-3.10', tree)
    return result


def augment_proposal(db, draft, docs, client, registry, source, fields, proposal, selected_lines=None):
    ocr, jobs = {}, {}
    # preview._source enforces client/job ownership, CLEAN status, current review
    # hashes, original bytes and safe paths. Never read filenames or guessed paths.
    for doc in docs:
        try:
            review, job = preview._source(db, draft, doc, client)
            ocr[doc.id] = review
            jobs[doc.id] = job
        except (ValueError, OSError):
            report = {'status': 'todo', 'todo': ['transport_source_unavailable'], 'sources': [], 'fields': []}
            return apply_to_proposal(proposal, report)
    layouts = {}
    cmrs = [r for r in registry.get('documents', []) if r['document_kind'] == 'cmr']
    if selected_lines and len(cmrs) == 1:
        doc = next((d for d in docs if d.id == cmrs[0]['document_id']), None)
        if doc is not None:
            layout = (getattr(jobs.get(doc.id), 'extraction', None) or {}).get('layout_v1')
            if layout is None:
                from app.domain.document_register.reconciliation_jobs import load_current_layouts
                layout = load_current_layouts(db, draft, docs, client).get(doc.id)
            if layout is None:
                from app.domain.document_register.reconciliation_layout import cached_layout
                layout = cached_layout(doc.sha256, ocr[doc.id]['text'])
            if layout is not None:
                layouts[doc.id] = layout
    scope = invoice_shipment_scope(registry, source, selected_lines, ocr, layouts)
    report = candidates(registry, source, fields, ocr, road_reference(), scope)
    report['binding'] = {'source_fingerprint': source['source_fingerprint'], 'registry_revision': registry['revision']}
    result = apply_to_proposal(proposal, report)
    vehicle = vehicle_candidates(registry, source, fields, ocr, road_reference(), result['transport_modes'])
    if 'vehicle' not in fields and report['status'] == 'proposed' and scope:
        invoice = next((row for row in registry['documents']
                        if row['logical_id'] == scope.get('invoice_logical_document_id')), None)
        doc = next((doc for doc in docs if invoice and doc.id == invoice['document_id']), None)
        if doc is not None and doc.id not in layouts:
            layout = (getattr(jobs.get(doc.id), 'extraction', None) or {}).get('layout_v1')
            if layout is None:
                from app.domain.document_register.reconciliation_jobs import load_current_layouts
                layout = load_current_layouts(db, draft, docs, client).get(doc.id)
            if layout is None:
                from app.domain.document_register.reconciliation_layout import cached_layout
                layout = cached_layout(doc.sha256, ocr[doc.id]['text'])
            if layout is not None:
                layouts[doc.id] = layout
        from app.domain.document_register.invoice_transport import candidates as invoice_vehicle
        vehicle = invoice_vehicle(registry, source, selected_lines, ocr, layouts, report)
    vehicle['binding'] = deepcopy(report['binding'])
    result = apply_vehicle_to_proposal(result, vehicle)
    from app.domain.document_register.shipment_countries import candidates as country_candidates, reference as country_reference, apply_to_proposal as apply_countries
    countries = country_candidates(report, ocr, country_reference())
    countries['binding'] = deepcopy(report['binding'])
    return apply_countries(result, countries)
