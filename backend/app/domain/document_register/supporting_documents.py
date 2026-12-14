"""Additive document-reference proposals, never a customs file selection or send plan."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import re
import sqlite3

from app.domain.document_register import preview, reviews
from app.domain.document_register.contracts import ReviewedDocument, validate_number_absence, validate_document_date
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile, blank, inspect
from app.services.customs_code_validation import BASE

# Exact semantic mappings verified in the dated local classifier; no generic
# "certificate" mapping, and no packing list forced into SupportingDocument.
MAPPINGS = {
    'invoice': ('SupportingDocument', '3CMP', 'N380', 'Sąskaita faktūra'),
    'cmr': ('TransportDocument', '4CMP', 'N730', 'Kelių transporto važtaraštis'),
    'packing_list': ('TransportDocument', '4CMP', 'N271', 'Pakuotės turinio apyrašas'),
    'quality_certificate': ('SupportingDocument', '3CMP', 'N003', 'Kokybės sertifikatas'),
    'veterinary_certificate': ('SupportingDocument', '3CMP', 'C657', 'Sanitarinis sertifikatas'),
}
LEAVES = frozenset({'sequenceNumber', 'referenceNumber', 'type'})

def _document_date(row, review, source, code):
    """A local reference date with exact OCR evidence, never dateOfValidity."""
    from app.schemas.paper_data import DocumentReferenceDate
    field='document_date' if row.get('document_date') else 'issue_date'
    value=row.get(field);role=row.get('document_date_role') if field=='document_date' else 'issue'
    evidence=(row.get('field_provenance') or {}).get(field)
    if not value or role not in {'issue','loading'} or not evidence:return None
    try:
        page=next(p for p in review['pages'] if p['page']==evidence['page'])
        start,end=evidence['start'],evidence['end']
        if not row['page_start']<=page['page']<=row['page_end'] or not page['start']<=start<end<=page['end']:return None
        if review['text'][start:end]!=evidence['raw_value']:return None
        raw=evidence['raw_value'].strip()
        # The approved register supplies date role; verify printed calendar
        # normalization separately without interpreting a loading date as issue.
        parts=re.split(r'[-./\s]+',raw)
        if len(parts)!=3 or not all(p.isascii() and p.isdigit() for p in parts):return None
        a,b,c=map(int,parts)
        normalized=date(a,b,c) if len(parts[0])==4 else date(c,b,a) if len(parts[2])==4 else None
        if normalized is None or normalized.isoformat()!=value:return None
        return DocumentReferenceDate.model_validate({'value':value,'role':role,'reference_number':row['document_number'],'type':code,
            'source':{k:source[k] for k in ('logical_document_id','document_id','sha256','review_sha256','registry_revision')}|deepcopy(evidence)}).model_dump()
    except (ValueError,KeyError,TypeError,StopIteration):return None


def reference():
    path = BASE/'imdas-20260925.sqlite'
    if not path.is_file():
        return None
    day = date.today().isoformat()
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            codes = []
            for _, list_id, code, label in MAPPINGS.values():
                rows = db.execute("SELECT label FROM entries WHERE list_id=? AND code=? AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)", (list_id, code, day, day)).fetchall()
                if not rows or any(row[0] != label for row in rows):
                    continue
                codes.append({'list_id': list_id, 'code': code, 'label': label})
        return {'on': day, 'snapshot_sha256': sha256(path.read_bytes()).hexdigest(), 'codes': codes}
    except (OSError, sqlite3.Error):
        return None


def candidates(registry, source, ocr, catalog):
    result = {'status': 'todo', 'candidates': [], 'fields': [], 'todo': [],
              'requires_review': True, 'customs_selection_confirmed': False,
              'ready_for_submission': False,
              'notice': 'Tik deklaracijos dokumentų nuorodų pasiūlymas. Originalų atranka ir pateikimas muitinei nepatvirtinti.'}
    if not registry.get('source_current') or not (registry.get('applied') or {}).get('current'):
        result['todo'].append('document_reference_sources_stale')
        return result
    files = {f['document_id']: f for f in source.get('files', []) if f.get('state') == 'available'}
    applied = set(registry['applied']['logical_ids'])
    for row in registry.get('documents', []):
        item = {key: deepcopy(row.get(key)) for key in ('logical_id', 'document_id', 'document_kind', 'document_number', 'issue_date', 'document_date', 'document_date_role', 'issuer')}
        item.update(status='todo', reason='document_reference_type_requires_review')
        result['candidates'].append(item)
        if not row.get('confirmed') or row.get('logical_id') not in applied:
            item['reason'] = 'document_reference_not_confirmed'
            continue
        review = ocr.get(row['document_id'])
        file = files.get(row['document_id'])
        pages = [p for p in (review or {}).get('pages', []) if row['page_start'] <= p['page'] <= row['page_end']]
        if (not file or not review or not review.get('complete')
                or len(pages) != row['page_end'] - row['page_start'] + 1
                or any(not p.get('text_available') for p in pages)):
            item['reason'] = 'document_reference_evidence_unavailable'
            continue
        try:
            parsed = ReviewedDocument.model_validate(row)
            validate_number_absence(parsed)
            validate_document_date(parsed)
        except ValueError:
            item['reason'] = 'document_reference_number_or_date_unconfirmed'
            continue
        number = row.get('document_number')
        if not isinstance(number, str) or number != number.strip() or not 1 <= len(number) <= 70:
            item['reason'] = 'document_reference_number_unrepresentable'
            continue
        mapping = MAPPINGS.get(row['document_kind'])
        # Only the reviewed export certificate is covered by this mapping.
        # Transit/import certificates and unspecified purposes require review.
        if row['document_kind'] == 'veterinary_certificate' and row.get('purpose') != 'export':
            item['reason'] = 'veterinary_document_purpose_requires_review'
            continue
        if not mapping:
            continue
        tag, list_id, code, label = mapping
        if not catalog or not any(c == {'list_id': list_id, 'code': code, 'label': label} for c in catalog.get('codes', [])):
            item['reason'] = 'document_reference_classifier_unavailable'
            continue
        item.update(status='proposed', reason='confirmed_document_reference_metadata', tag=tag,
                    type=code, list_id=list_id,
                    source={'logical_document_id': row['logical_id'], 'document_id': row['document_id'],
                            'page_start': row['page_start'], 'page_end': row['page_end'],
                            'sha256': file['sha256'], 'review_sha256': preview._digest(review),
                            'registry_revision': registry['revision']},
                    classifier={'list_id': list_id, 'code': code, 'on': catalog['on'], 'snapshot_sha256': catalog['snapshot_sha256']})
        item['date_receipt']=_document_date(row,review,item['source'],code)
        # A source date is local paper metadata. IE515 dateOfValidity is not issue_date.
    result['todo'] = sorted({c['reason'] for c in result['candidates'] if c['status'] == 'todo'})
    result['status'] = 'proposed' if any(c['status'] == 'proposed' for c in result['candidates']) else 'todo'
    return result


def _value(n, tag):
    return next((c.get('text', '') for c in n.get('children', []) if c['tag'] == tag), '')


def _empty_reference(node):
    # Catalog-created empty groups are placeholders, not entered references.
    if any(key not in {'tag', 'text', 'children'} for key in node):
        return False
    return not node.get('text') and all(_empty_reference(n) for n in node.get('children', []))


def apply_to_proposal(proposal, report):
    output = deepcopy(proposal)
    report = deepcopy(report)
    report['local_dates']=[]
    tree = deepcopy(proposal['declaration'])
    spec = profile('ex-ie515-3.10')
    shipments = [n for n in tree['children'] if n['tag'] == 'GoodsShipment']
    if len(shipments) != 1:
        report.update(status='todo', fields=[], todo=sorted(set(report['todo']+['document_reference_shipment_ambiguous'])))
        output['document_references'] = report
        return output
    shipment = shipments[0]
    shipment_spec = next(n for n in spec['tree']['children'] if n['tag'] == 'GoodsShipment')
    items = [n for n in shipment['children'] if n['tag'] == 'GoodsItem']
    # Header references describe this selected shipment. Invoice projection
    # must be backed by every item, never spill another invoice onto a subset.
    invoice_ids = {g.get('logical_document_id') for g in proposal.get('register_goods', [])}
    for entry in report['candidates']:
        if entry['status'] != 'proposed':
            continue
        if entry['document_kind'] == 'invoice' and invoice_ids != {entry['logical_id']}:
            entry.update(status='todo', reason='document_reference_invoice_item_scope_requires_review')
            continue
        tag = entry['tag']
        parent = shipment
        parent_spec = shipment_spec
        parent_path = 'Declaration/GoodsShipment[1]'
        if tag == 'TransportDocument':
            groups = [n for n in shipment['children'] if n['tag'] == 'Consignment']
            if len(groups) != 1:
                entry.update(status='todo', reason='document_reference_consignment_ambiguous')
                continue
            parent = groups[0]
            parent_spec = next(n for n in shipment_spec['children'] if n['tag'] == 'Consignment')
            parent_path += '/Consignment[1]'
        existing = [n for p in [shipment, *items, *[n for n in shipment['children'] if n['tag'] == 'Consignment']]
                    for n in p.get('children', []) if n['tag'] == tag]
        same_number = [n for n in existing if _value(n, 'referenceNumber') == entry['document_number']]
        matching=[n for n in same_number if _value(n,'type')==entry['type']]
        def attach_date(node,path):
            receipt=entry.get('date_receipt')
            if not receipt:return
            data=node.get('paper_data') or {'version':1,'profile':'ex-ie515-3.10'}
            old=data.get('document_reference_date')
            if old is not None and old!=receipt:
                entry['date_reason']='document_reference_existing_date_conflict';return
            node['paper_data']={**data,'document_reference_date':deepcopy(receipt)}
            report['local_dates'].append({'path':path,'value':deepcopy(receipt),'source':deepcopy(entry['source'])})
        if matching:
            if len(matching)==1:
                for pnode,ppath in [(shipment,'Declaration/GoodsShipment[1]'),*[(n,'Declaration/GoodsShipment[1]/Consignment[1]') for n in shipment['children'] if n['tag']=='Consignment'],*[(n,f'Declaration/GoodsShipment[1]/GoodsItem[{i+1}]') for i,n in enumerate(items)]]:
                    siblings=[n for n in pnode['children'] if n['tag']==tag]
                    if any(n is matching[0] for n in siblings):attach_date(matching[0],ppath+f'/{tag}[{next(i for i,n in enumerate(siblings) if n is matching[0])+1}]')
            entry.update(status='preserved', reason='document_reference_already_present')
            continue
        if same_number:
            entry.update(status='todo', reason='document_reference_existing_type_conflict')
            continue
        rows = [n for n in parent['children'] if n['tag'] == tag and not _empty_reference(n)]
        numbers = [_value(n, 'sequenceNumber') for n in rows]
        if len(rows) >= 99 or any(not re.fullmatch(r'[1-9][0-9]{0,4}', v) for v in numbers) or len(set(numbers)) != len(numbers):
            entry.update(status='todo', reason='document_reference_sequence_requires_review')
            continue
        sequence = max([int(v) for v in numbers], default=0)+1
        if sequence > 99999:
            entry.update(status='todo', reason='document_reference_sequence_requires_review')
            continue
        schema = next(n for n in parent_spec['children'] if n['tag'] == tag)
        node = blank(schema)
        values = {'sequenceNumber': str(sequence), 'referenceNumber': entry['document_number'], 'type': entry['type']}
        for key, value in values.items():
            _set_leaf(node, schema, (key,), value)
        parent['children'] = [n for n in parent['children'] if n['tag'] != tag or not _empty_reference(n)]
        position = next((i for i, n in enumerate(parent['children'])
                         if next((j for j, s in enumerate(parent_spec['children']) if s['tag'] == n['tag']), -1)
                         > parent_spec['children'].index(schema)), len(parent['children']))
        parent['children'].insert(position, node)
        entry['target_path'] = parent_path+f'/{tag}[{len(rows)+1}]'
        attach_date(node,entry['target_path'])
        report['fields'].extend({'field': key, 'path': entry['target_path']+'/'+key,
                                 'value': value, 'source': deepcopy(entry['source'])} for key, value in values.items())
    report['todo'] = sorted(set(report['todo']) | {c['reason'] for c in report['candidates'] if c['status'] == 'todo'})
    report['status'] = 'proposed' if report['fields'] else 'preserved' if any(c['status'] == 'preserved' for c in report['candidates']) else 'todo'
    output['document_references'] = report
    output['declaration'] = tree
    output['inspection'] = inspect('ex-ie515-3.10', tree)
    return output


def augment_proposal(db, draft, docs, client_id, actor_id, proposal):
    source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor_id)
    registry = reviews._response(draft, reviews._ledger(draft, client_id), source)
    ocr = {}
    for doc in docs:
        try:
            review, _ = preview._source(db, draft, doc, client_id)
            ocr[doc.id] = review
        except (ValueError, OSError):
            pass
    report = candidates(registry, source, ocr, reference())
    report['binding'] = {'source_fingerprint': source['source_fingerprint'], 'registry_revision': registry['revision']}
    return apply_to_proposal(proposal, report)
