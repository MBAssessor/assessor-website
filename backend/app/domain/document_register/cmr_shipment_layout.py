"""Bounded CMR common-field observations; no OCR, item facts or country inference."""
from copy import deepcopy
import re
from app.domain.document_register.layout_tables import validate_layout

VERSION='cmr_shipment_grid_v1'
TERMS={'EXW','FCA','CPT','CIP','DAP','DPU','DDP','FAS','FOB','CFR','CIF'}


def _labelled_invoice_reference(review, document, words, size):
    """Box5 text anchors stand independently of unreadable numbered boxes.

    Deliberately narrow: bilingual header, explicit Invoice/No marker, one
    contiguous high-confidence number, fixed left-column band, no fuzzy match.
    This proves only the invoice reference, never other transport fields.
    """
    width,height=size['width'],size['height']
    labels=[w for w in words if w['text'].casefold()=='documents' and w['confidence']>=85
            and .08*width<w['left']<.45*width and .32*height<w['top']<.44*height]
    if len(labels)!=1:return None
    label=labels[0]
    heading=[w for w in words if w['text'].casefold() in {'pridedami','dokumentai'}
             and w['confidence']>=85 and .08*width<w['left']<.45*width
             and 0<label['top']-w['top']<=2*max(label['height'],w['height'])]
    if {w['text'].casefold() for w in heading}!={'pridedami','dokumentai'} or len(heading)!=2:return None
    invoices=[w for w in words if w['text'].casefold()=='invoice' and w['confidence']>=85
              and .03*width<w['left']<.45*width
              and 0<w['top']-label['top']<=3*max(w['height'],label['height'])]
    if len(invoices)!=1:return None
    word=invoices[0]
    row=sorted([w for w in words if w['left']>=word['left']+word['width'] and w['left']+w['width']<.48*width
                and abs((w['top']+w['height']/2)-(word['top']+word['height']/2))<=.65*max(w['height'],word['height'])],key=lambda w:w['left'])
    if len(row)!=2 or any(w['confidence']<85 for w in row):return None
    marker,number=row
    if marker['text'].upper().strip('.:') not in {'NO','NR','№'} or invoice_number(number['text']) is None:return None
    start,end=number['start'],number['end'];raw=review['text'][start:end]
    if raw!=number['text']:return None
    return {'value':raw,'role':'cmr_box5_labelled_invoice_reference',
            'evidence':{'document_id':document['document_id'],'source_sha256':document['source_sha256'],
                        'page':document['page_start'],'start':start,'end':end,'raw_value':raw},
            'layout_evidence':{'profile':'cmr_box5_text_labels_v1','page_size':deepcopy(size),
                               'anchors':deepcopy([*heading,label,word,marker]),'value_words':[deepcopy(number)]}}


def invoice_number(value):
    if not isinstance(value,str):return None
    value=value.upper().replace('№',' NO ')
    value=re.sub(r'\b(?:INVOICE|NO|NR)(?=\s|[.:])\s*[.:]?\s*','',value)
    value=re.sub(r'\s+','',value)
    return value if re.fullmatch(r'[A-Z0-9][A-Z0-9./-]{0,69}',value) and re.search('[0-9]',value) else None


def extract(review,document,layout):
    parsed=validate_layout(review,layout,source_sha256=document['source_sha256'])
    result={'version':VERSION,**deepcopy(document),'fields':{},'invoice_reference':None,'todo':[],
        'requires_review':True,'can_apply':False,'can_send':False,'country_inferred':False}
    if document['document_kind']!='cmr' or document['page_start']!=document['page_end']:
        result['todo']=['cmr_single_page_profile_required'];return result
    page=document['page_start'];size=parsed['page_sizes'].get(page);words=parsed['words_by_page'].get(page,[])
    if not size or size['rotation_degrees']!=0 or not .65<=size['width']/size['height']<=.78:
        result['todo']=['cmr_grid_unavailable'];return result
    width,height=size['width'],size['height'];anchors={}
    result['invoice_reference']=_labelled_invoice_reference(review,document,words,size)
    bands={'2':(.08,.22),'3':(.18,.31),'4':(.26,.40),'6':(.40,.60),'21':(.65,.82),'25':(.82,.95)}
    for number,(low,high) in bands.items():
        found=[w for w in words if w['text'].strip('.,:')==number and w['confidence']>=80
            and .03*width<=w['left']<=.13*width and low*height<=w['top']<=high*height]
        if len(found)!=1:result['todo']=['cmr_grid_unavailable'];return result
        anchors[number]=found[0]
    if (max(w['left'] for w in anchors.values())-min(w['left'] for w in anchors.values())>.04*width
            or [w['top'] for w in anchors.values()]!=sorted(w['top'] for w in anchors.values())
            or max(w['height'] for w in anchors.values())>2*min(w['height'] for w in anchors.values())):
        result['todo']=['cmr_grid_unavailable'];return result
    def evidence(selected):
        selected=sorted(selected,key=lambda w:w['left']);start=min(w['start'] for w in selected);end=max(w['end'] for w in selected)
        raw=review['text'][start:end]
        if raw.split()!=[w['text'] for w in selected]:return None
        return {'document_id':document['document_id'],'source_sha256':document['source_sha256'],
            'page':page,'start':start,'end':end,'raw_value':raw}
    def located(value,selected,role,extra=()):
        cite=evidence(selected)
        return None if cite is None else {'value':value,'evidence':cite,'role':role,
            'layout_evidence':{'profile':VERSION,'page_size':deepcopy(size),'anchors':deepcopy(anchors),
                'value_words':deepcopy(selected),'corroboration':deepcopy(list(extra))}}
    # Box5 is bounded by the independently located loading and goods grids.
    labels=[w for w in words if w['text'].casefold()=='documents' and w['confidence']>=85
        and anchors['4']['top']+anchors['4']['height']<w['top']<anchors['6']['top']
        and .08*width<w['left']<.45*width]
    if len(labels)==1:
        label=labels[0]
        invoices=[w for w in words if w['text'].casefold()=='invoice' and w['confidence']>=85
            and label['top']<w['top']<anchors['6']['top'] and .03*width<w['left']<.45*width]
        references=[]
        for word in invoices:
            possible=[w for w in words if w['confidence']>=85 and invoice_number(w['text'])
                and word['left']+word['width']<w['left']<.48*width
                and abs(w['top']-word['top'])<=max(w['height'],word['height'])]
            if len(possible)==1:references.append(located(possible[0]['text'],possible,'cmr_box5_invoice_reference',[label,word]))
        if len(references)==1:
            if (result['invoice_reference'] and invoice_number(result['invoice_reference']['value'])
                    !=invoice_number(references[0]['value'])):
                result['invoice_reference']=None
            else:result['invoice_reference']=references[0]
    if not result['invoice_reference']:result['todo'].append('cmr_box5_invoice_reference_unavailable')
    # Box15 is the short left-hand strip immediately above21 in this exact
    # six-anchor template. Low OCR FCA is ONLY lexical corroboration of INV's
    # independently known term; the new place words themselves require85.
    a=anchors['21'];top,bottom=a['top']-3.2*a['height'],a['top']-.6*a['height']
    terms=[w for w in words if w['text'] in TERMS and w['confidence']>=70
        and top<=w['top']<bottom and .20*width<=w['left']<.44*width]
    if len(terms)==1:
        term=terms[0]
        tail=sorted([w for w in words if term['left']+term['width']<w['left']
            and w['left']+w['width']<=.44*width and top<=w['top']<bottom
            and abs((w['top']+w['height']/2)-(term['top']+term['height']/2))<=max(w['height'],term['height'])],key=lambda w:w['left'])
        if (tail and all(w['confidence']>=85 for w in tail)
                and tail[0]['left']-term['left']-term['width']<=3*max(term['height'],tail[0]['height'])):
            value=' '.join(w['text'] for w in tail)
            if len(value)<=128 and re.fullmatch(r'[\w][\w .,/()\-]{0,127}',value,re.UNICODE):
                found=located(value,tail,'cmr_box15_named_delivery_place',[term])
                if found:result['fields']['incoterm_place']=found;result['incoterm_corroboration']=term['text']
    if 'incoterm_place' not in result['fields']:result['todo'].append('cmr_box15_place_unavailable')
    a=anchors['25'];top,bottom=a['top']+a['height'],a['top']+3.5*a['height']
    labels=[w for w in words if w['text'].casefold()=='registration' and w['confidence']>=85
        and a['top']<=w['top']<top and .10*width<w['left']<.30*width]
    label_numbers=[w for w in words if w['text'].casefold()=='number' and w['confidence']>=85
        and a['top']<=w['top']<top and .10*width<w['left']<.30*width]
    plate=[w for w in words if top<=w['top']<bottom and .035*width<=w['left']
        and w['left']+w['width']<=.30*width and re.fullmatch(r'[A-Z0-9][A-Z0-9/-]{1,39}',w['text']) and re.search('[0-9]',w['text'])]
    if len(labels)==1 and len(label_numbers)==1 and len(plate)==1 and plate[0]['confidence']>=85:
        found=located(plate[0]['text'],plate,'cmr_box25_departure_registration')
        if found:result['fields']['vehicle']=found
    if 'vehicle' not in result['fields']:result['todo'].append('cmr_box25_registration_low_confidence_or_unavailable')
    return result
