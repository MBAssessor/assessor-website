"""Current CMR -> tenant registry -> EX carrier; internal questions, never sending."""
from copy import deepcopy
from typing import Annotated
from pydantic import Field,StrictInt,StrictStr
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview,reviews,shipment,cmr_carrier,carrier_registry
from app.domain.document_register.contracts import StrictContract
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile,inspect

PROFILE='ex-ie515-3.10'
PATH=('GoodsShipment','Consignment','Carrier','identificationNumber')
class CarrierPrepareIn(StrictContract):
    expected_report_fingerprint: Annotated[StrictStr,Field(pattern=r'^[0-9a-f]{64}$')]
    expected_shipment_revision: Annotated[StrictInt,Field(gt=0)]

def _fail(code):
    raise packages.DeclarationAttachmentConflictError('document_register_carrier_'+code)

def current_report(db,draft,docs,client,actor,*,lock=False):
    if lock:
        from app.services.exporter_archive import lock as registry_lock
        registry_lock(db,client)
    source,registry,goods,_=shipment._states(db,draft,actor,client,lock=lock,lock_context=lock)
    ledger=shipment._ledger(draft,client)
    base={'version':'carrier_preparation_v1','draft_id':draft.id,'client_id':client,
          'binding':{'source_fingerprint':source['source_fingerprint'],'registry_revision':registry['revision'],
                     'goods_revision':goods['revision'],'shipment_revision':ledger['revision'],
                     'shipment_receipt_sha256':ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None},
          'state':'source_unavailable','reason':'carrier_current_shipment_required',
          'observation':None,'resolution':None,'question_draft':None,'automatic_write':False,
          'can_send':False,'ready_for_submission':False,'model_invoked':False}
    def finish():
        base['source_report_fingerprint']=packages._digest(base)
        if base.get('scope_verified'):
            from app.domain.document_register.carrier_decisions import decorate
            decorate(db,draft,client,base)
        base['report_fingerprint']=packages._digest(base)
        return base
    if not ledger['entries'] or not shipment._current(draft,ledger['entries'][-1],source,registry,goods):return finish()
    applied=registry.get('applied') or {}
    cmrs=[r for r in registry['documents'] if r['confirmed'] and r['document_kind']=='cmr'
          and r['logical_id'] in applied.get('logical_ids',[])]
    if len(cmrs)!=1:
        base['reason']='carrier_transport_documents_require_scope_review';return finish()
    row=cmrs[0];doc=next((d for d in docs if d.id==row['document_id']),None)
    if doc is None or not any(f['document_id']==doc.id and f['state']=='available' for f in source['files']):return finish()
    review,job=preview._source(db,draft,doc,client,lock=lock)
    from app.domain.document_register.reconciliation_jobs import load_current_layouts
    layout=(job.extraction or {}).get('layout_v1') or load_current_layouts(db,draft,docs,client).get(doc.id)
    if layout is None:
        from app.domain.document_register.reconciliation_layout import cached_layout
        layout=cached_layout(doc.sha256,review['text'])
    if layout is None:
        base['reason']='carrier_cmr_layout_unavailable';return finish()
    core={'logical_document_id':row['logical_id'],'document_kind':'cmr','document_id':doc.id,
          'source_sha256':doc.sha256,'page_start':row['page_start'],'page_end':row['page_end']}
    from app.domain.document_register.cmr_shipment_layout import extract,invoice_number
    link=extract(review,core,layout).get('invoice_reference')
    selected={v['logical_document_id'] for v in ledger['entries'][-1]['projection']['lines']}
    invoices=[r for r in registry['documents'] if r['confirmed'] and r['document_kind']=='invoice'
              and r['logical_id'] in selected and r['logical_id'] in applied.get('logical_ids',[])]
    if len(selected)!=1 or len(invoices)!=1:
        base['reason']='carrier_cmr_invoice_scope_unconfirmed';return finish()
    invoice=invoices[0]
    automatic_number=invoice_number(link['value']) if link else None
    target_number=invoice_number(invoice.get('document_number'))
    if link is not None and automatic_number is None:
        base['reason']='carrier_cmr_invoice_scope_contradiction';return finish()
    if automatic_number is not None and automatic_number!=target_number:
        base['reason']='carrier_cmr_invoice_scope_contradiction';return finish()
    if automatic_number is None:
        # Reuse the same source/registry/receipt/evidence validation as the
        # reconciliation consumer. A manual document association is never a
        # confirmation of carrier identity, EORI or OCR geometry quality.
        from app.domain.document_register.document_links import trusted_links
        links=[item for item in trusted_links(draft,client,source,reviews._ledger(draft,client),registry)
               if item['packing_logical_id']==row['logical_id']]
        if len(links)!=1 or links[0]['invoice_logical_id']!=invoice['logical_id']:
            base['reason']='carrier_cmr_invoice_scope_unconfirmed';return finish()
        base['scope_basis']={'kind':'operator_confirmed_document_link',
                             'cmr_logical_id':row['logical_id'],'invoice_logical_id':invoice['logical_id'],
                             'receipt_sha256':links[0]['receipt_sha256']}
    base['scope_verified']=True
    base['source_document']={'document_id':doc.id,'source_sha256':doc.sha256,'page':row['page_start']}
    observation=cmr_carrier.extract(review,core,layout)
    resolution=carrier_registry.lookup_carrier(db,client,observation)
    base.update(observation=observation,resolution=resolution,state=resolution['state'],reason=resolution['reason'])
    question=resolution.get('question_draft')
    if question:
        # Stable server text includes the exact source; no client-supplied name/EORI.
        q=deepcopy(question)
        q['text']+=f" Šaltinis: CMR {row.get('document_number') or 'B/N'}, dokumentas #{doc.id}, {row['page_start']} psl.; SHA {doc.sha256}."
        if not q.get('carrier_address'):q['text']+=' Spaudo adresas nepakankamai įskaitomas — prašome patikslinti adresą.'
        q['customer_text']=q['text'].replace(f"; SHA {doc.sha256}.",'.')
        base['question_draft']=q
    return finish()

def _node(tree,path):
    for tag in path:
        values=[c for c in tree.get('children',[]) if c['tag']==tag]
        if len(values)>1:return None,'ambiguous'
        if not values:return {},None
        tree=values[0]
    return tree,None

def apply_to_proposal(proposal,report):
    result=deepcopy(proposal);result['carrier_preparation']=deepcopy(report)
    match=(report.get('resolution') or {}).get('proposal')
    if report['state'] not in {'matched','operator_confirmed'} or not match:return result
    tree=result['declaration'];carrier,issue=_node(tree,PATH[:-1])
    if issue:
        result['carrier_preparation'].update(state='conflict',reason='carrier_existing_group_ambiguous');return result
    expected={'identificationNumber':match['identification_number'],'name':match['party_snapshot']['name']}
    # A different existing identity/name/address is never silently replaced.
    for child in carrier.get('children',[]):
        if child.get('tag')=='identificationNumber' and child.get('text') not in (None,'',expected['identificationNumber']):issue='carrier_existing_eori_conflict'
        if child.get('tag')=='name' and child.get('text') not in (None,'',expected['name']):issue='carrier_existing_name_conflict'
        if child.get('tag') not in {'identificationNumber','name'} and any(n.get('text') for n in child.get('children',[])):issue='carrier_existing_details_require_review'
    if issue:
        result['carrier_preparation'].update(state='conflict',reason=issue);return result
    spec=profile(PROFILE);_set_leaf(tree,spec['tree'],PATH,match['identification_number'])
    # The schema uses EORI for the carrier; archive name/details remain provenance,
    # not invented extra XML children unsupported by that profile.
    result['inspection']=inspect(PROFILE,tree)
    result['carrier_preparation']['projected_fields']=[{'path':'Declaration/'+'/'.join(PATH),'value':match['identification_number']}]
    return result

def augment_proposal(db,draft,docs,client,actor,proposal):
    return apply_to_proposal(proposal,current_report(db,draft,docs,client,actor,lock=True))

def prepare_question(draft_id,actor,payload):
    request=CarrierPrepareIn.model_validate(payload)
    with packages.SessionLocal() as db:
        draft,docs,client=packages._context(db,draft_id,actor)
        report=current_report(db,draft,docs,client,actor,lock=True)
        if report['binding']['shipment_revision']!=request.expected_shipment_revision or report['report_fingerprint']!=request.expected_report_fingerprint:_fail('report_changed')
        q=report.get('question_draft')
        if not q:return {'report':report,'question':None,'sent':False}
        # Re-read registry and byte-verified CMR before any audit helper commits.
        fresh=current_report(db,draft,docs,client,actor,lock=True)
        if fresh['report_fingerprint']!=report['report_fingerprint']:_fail('source_changed')
        from app.domain.preparation import clarifications
        fp=clarifications._source_context_fingerprint(db,draft,docs,client)
        result=clarifications.create_clarification_in_session(db,draft,docs,client,actor,
                  q['requested_fields'],q['text'],fp)
        # Existing helper performs audit+commit. No writes/validation after it.
        return {'report':report,'question':result,'sent':False}
