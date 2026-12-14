"""Conservative review-only PDF text table candidates, never trusted OCR facts."""
import re
from app.domain.document_register.candidates import _validate

_ALIASES = {
    'description':'description','goods description':'description','prekė':'description','aprašymas':'description',
    'наименование':'description','наименование товара':'description',
    'qty':'quantity','quantity':'quantity','kiekis':'quantity','количество':'quantity',
    'unit':'unit','uom':'unit','vnt':'unit','ед.':'unit','ед':'unit',
    'amount':'line_amount','line amount':'line_amount','value':'line_amount','suma':'line_amount','сумма':'line_amount',
    'currency':'currency','valiuta':'currency','валюта':'currency',
    'origin':'origin','kilmė':'origin','страна происхождения':'origin',
    'hs':'hs_code','hs code':'hs_code','kn':'hs_code','код тн вэд':'hs_code',
    'net weight kg':'net_weight','netto kg':'net_weight','net kg':'net_weight',
}
_TOTAL = re.compile(r'^(?:total|subtotal|grand total|iš viso|suma|итого|всего)\b',re.IGNORECASE)


def _cells(line, offset):
    result=[];position=0
    for part in re.split(r'\t+| {2,}',line):
        index=line.find(part,position);position=index+len(part)
        value=part.strip()
        if not value:continue
        start=offset+index+len(part)-len(part.lstrip())
        result.append({'raw_value':value,'start':start,'end':start+len(value)})
    return result


def extract_invoice_table_candidates(text, pages, *, document_id, logical_document_id, page_start, page_end):
    _validate(text,pages)
    if (type(document_id) is not int or document_id<=0 or type(logical_document_id) is not str
            or type(page_start) is not int or type(page_end) is not int
            or not 1<=page_start<=page_end<=len(pages)):
        raise ValueError('invalid_pdf_table_context')
    candidates=[];warnings=set()
    for page in pages[page_start-1:page_end]:
        header=None;offset=page['start']
        for line_no,physical in enumerate(text[page['start']:page['end']].splitlines(keepends=True),1):
            line=physical.rstrip('\r\n');cells=_cells(line,offset);offset+=len(physical)
            if not cells:header=None;continue
            mapping=[_ALIASES.get(cell['raw_value'].strip().lower().rstrip(':')) for cell in cells]
            recognized=[field for field in mapping if field is not None]
            if ('description' in recognized and 'line_amount' in recognized and len(cells)>=3):
                if len(recognized)!=len(set(recognized)):
                    header=None;warnings.add('pdf_table_duplicate_headers');continue
                header=mapping;continue
            if header is None:continue
            if len(cells)!=len(header):
                warnings.add('pdf_table_row_structure_uncertain');header=None;continue
            fields=[]
            for field,cell in zip(header,cells):
                if field is None:continue
                fields.append({'field_name':field,'raw_value':cell['raw_value'],
                    'normalized_value':cell['raw_value'] if field not in {'quantity','line_amount','net_weight'}
                       or re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,6})?',cell['raw_value'],re.ASCII) else None,
                    'source':{'document_id':document_id,'page':page['page'],'start':cell['start'],
                              'end':cell['end'],'raw_value':cell['raw_value']}})
            desc=next((field['raw_value'] for field in fields if field['field_name']=='description'),None)
            if desc is None or _TOTAL.search(desc):
                header=None;continue
            candidates.append({'candidate_id':f'{logical_document_id}:{page["page"]}:{line_no}',
                'logical_document_id':logical_document_id,'document_id':document_id,'page':page['page'],
                'fields':fields,'status':'proposed','requires_review':True,
                'issues':['pdf_ocr_table_requires_human_review']})
            if len(candidates)>200:raise ValueError('pdf_table_candidate_limit')
    if not candidates:warnings.add('pdf_table_structure_unavailable')
    return {'scope':'document_register_pdf_table_candidates','candidates':candidates,'warnings':sorted(warnings),
            'complete':False,'eligible_for_mapping':False,'ready_for_submission':False}


def inspect_pdf_lines(draft_id,actor_id):
    from app.domain.declarations import attachment_packager as packages
    from app.domain.document_register import preview,reviews
    with packages.SessionLocal() as db:
        draft,docs,client_id=packages._context(db,draft_id,actor_id)
        source=preview.inspect_register_in_session(db,draft_id=draft_id,actor_user_id=actor_id)
        ledger=reviews._ledger(draft,client_id);state=reviews._response(draft,ledger,source)
        result={'scope':'document_register_pdf_table_candidates','registry_revision':state['revision'],
                'source_fingerprint':source['source_fingerprint'],'source_current':state['source_current'],
                'candidates':[],'warnings':[],'complete':False,'eligible_for_mapping':False,'ready_for_submission':False}
        if not state['source_current']:
            result['warnings']=['registry_review_required'];return result
        lookup={doc.id:doc for doc in docs};available={file['document_id'] for file in source['files'] if file['state']=='available'}
        for row in state['documents']:
            if not row['confirmed'] or row['document_kind']!='invoice':continue
            doc=lookup.get(row['document_id'])
            if doc is None or doc.id not in available:
                result['warnings'].append('invoice_source_unavailable');continue
            raw,_=preview._source(db,draft,doc,client_id)
            parsed=extract_invoice_table_candidates(raw['text'],raw['pages'],document_id=doc.id,
                logical_document_id=row['logical_id'],page_start=row['page_start'],page_end=row['page_end'])
            result['candidates'].extend(parsed['candidates']);result['warnings'].extend(parsed['warnings'])
            if len(result['candidates'])>200:raise ValueError('pdf_table_candidate_limit')
        result['warnings']=sorted(set(result['warnings']));return result
