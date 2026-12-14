"""Document-level source facts only; never commodity classification or allocation.

CMR statistical column and veterinary section1.5 are separate roles. Neither
party addresses nor a convenient numeric token can establish these facts.
"""
from copy import deepcopy
import re
from app.domain.document_register.layout_tables import validate_layout
from app.domain.document_register.cross_document import reconcile_documents
from app.domain.document_register.issuer_candidates import _lines,_oriented,_text

VERSION='document_layout_facts_v1'


def extract_document_layout_facts(review,document,layout,*,country_reference=None):
    parsed=validate_layout(review,layout,source_sha256=document['source_sha256'])
    reconcile_documents(scope_id='document-facts-validation',source_fingerprint='0'*64,
        documents=[document],lines=[],required_fields=[])
    if document['page_end']>len(review['pages']):raise ValueError('document_fact_segment_invalid')
    report={'fields':{},'proposals':[],'warnings':[],'analyzer_version':VERSION,
        'requires_review':True,'can_apply':False,'can_send':False,'scope':'document_level_only'}
    if document['document_kind'] not in ('cmr','veterinary_certificate'):return report

    def warn(code,page,**extra):report['warnings'].append({'code':code,'page':page,**extra})
    def citation(word):
        return {'document_id':document['document_id'],'source_sha256':document['source_sha256'],
            **{k:word[k] for k in ('page','start','end')},'raw_value':word['text']}
    def geometry(words):
        return [{k:w[k] for k in ('text','page','start','end','left','top','width','height','confidence')} for w in words]
    def propose(field,value,word,size,role,anchors,reference=None):
        proposal={'field':field,'value':value,'evidence':citation(word),'method':VERSION,
            'role':role,'scope':'document_level_only','requires_review':True,
            'layout_evidence':{'coordinate_space':'ocr_oriented_pixels','page_size':dict(size),
                'anchors':geometry(anchors),'value_words':geometry([word])}}
        if reference:proposal['reference']=reference
        report['proposals'].append(proposal)

    for page in range(document['page_start'],document['page_end']+1):
        size=parsed['page_sizes'].get(page);words=parsed['words_by_page'].get(page)
        if not size or not words:
            warn('document_fact_layout_unavailable',page);continue
        if size['rotation_degrees']!=0:
            warn('document_fact_orientation_unsupported',page);continue
        lines=_lines(_oriented(words,size,0))
        if document['document_kind']=='cmr':
            # Independently recognize the standard6/7/8/10(statistical)/11/12
            # header row. The10 glyph may be damaged; the explicit Statistical
            # No label and neighbouring headers must independently bind it.
            if not .65<=size['width']/size['height']<=.78:
                warn('cmr_statistics_template_unavailable',page);continue
            checked = [w for w in words if w.get('crop_check', {}).get('kind') == 'cmr_header']
            if checked:
                if len(checked) != 1:
                    warn('cmr_statistics_column_ambiguous', page);continue
                word = checked[0]
                # Other high-confidence codes in the same physical body column
                # remain ambiguous; a header receipt cannot select one of them.
                others = [w for w in words if w is not word and w['confidence'] >= 85
                    and re.fullmatch(r'(?:[0-9]{6}|[0-9]{8}|[0-9]{10})', w['text'])
                    and abs(w['left']-word['left']) <= 2*word['height']
                    and word['top'] <= w['top'] <= word['top']+.1*size['height']]
                if others:
                    warn('cmr_statistics_code_ambiguous', page);continue
                propose('hs_code', word['text'], word, size, 'cmr_box10_printed_statistical_code', [])
                report['proposals'][-1]['layout_evidence']['header_crop_check'] = deepcopy(word['crop_check'])
                continue
            # _lines may combine adjacent header cells: find the exact labelled
            # word pair instead, then use physical neighbouring form anchors.
            pairs=[]
            for w in words:
                if w['text'].casefold()!='statistical' or w['confidence']<80:continue
                matches=[v for v in words if v['text'].strip('.').casefold()=='no' and v['confidence']>=80
                    and 0<=v['left']-w['left']-w['width']<=2*w['height'] and abs(v['top']-w['top'])<=w['height']]
                if len(matches)==1:pairs.append([w,matches[0]])
            if len(pairs)!=1:
                warn('cmr_statistics_header_unavailable',page);continue
            pair=pairs[0];y=pair[0]['top'];h=max(w['height'] for w in pair)
            anchors={}
            for number in ('6','7','8','12'):
                values=[w for w in words if w['text'].strip('.,')==number and w['confidence']>=70
                    and abs(w['top']-y)<=3*h and .30*size['height']<=w['top']<=.65*size['height']]
                if len(values)==1:anchors[number]=values[0]
            gross=[w for w in words if w['text'].casefold()=='gross' and w['confidence']>=75
                   and abs(w['top']-y)<=2*h and w['left']>pair[-1]['left']]
            if set(anchors)!=set(('6','7','8','12')) or len(gross)!=1:
                warn('cmr_statistics_template_unavailable',page);continue
            ordered=[anchors[n]['left'] for n in ('6','7','8')]+[pair[0]['left'],gross[0]['left'],anchors['12']['left']]
            if ordered!=sorted(ordered) or len(set(ordered))!=6:
                warn('cmr_statistics_column_ambiguous',page);continue
            # Column edges are bounded by adjacent package-description and
            # gross-weight cells, not a chosen code's own position.
            previous=[w for w in words if w['text'].strip('.,').casefold()=='packages'
                and w['confidence']>=75 and anchors['8']['left']<w['left']<pair[0]['left']
                and abs(w['top']-y)<=h]
            if not previous:
                warn('cmr_statistics_column_ambiguous',page);continue
            previous=max(previous,key=lambda w:w['left'])
            left=(previous['left']+previous['width']+pair[0]['left'])/2
            right=(pair[-1]['left']+pair[-1]['width']+gross[0]['left'])/2
            stops=[w['top'] for w in words if w['text'].strip('.,') in ('13','14')
                   and w['confidence']>=50 and w['left']<.15*size['width'] and w['top']>y+4*h]
            if not stops:
                warn('cmr_statistics_body_boundary_unavailable',page);continue
            bottom=min(stops)
            numeric=[w for w in words if w['top']>y+1.2*h and w['top']<bottom
                and left<=w['left'] and w['left']+w['width']<=right and re.fullmatch(r'[0-9]+',w['text'])]
            if len(numeric)!=1 or not re.fullmatch(r'(?:[0-9]{6}|[0-9]{8}|[0-9]{10})',numeric[0]['text']) or numeric[0]['confidence']<85:
                warn('cmr_statistics_code_ambiguous',page);continue
            propose('hs_code',numeric[0]['text'],numeric[0],size,'cmr_box10_printed_statistical_code',
                [*anchors.values(),previous,*pair,gross[0]])
        else:
            anchor_lines=[b for b in lines if re.match(r'^1\.5\.',_text(b)) and re.search(r'Country\s+of\s+origin',_text(b),re.I)]
            if len(anchor_lines)!=1:
                if not anchor_lines and page>document['page_start']:continue
                warn('veterinary_origin_section_unavailable',page);continue
            anchor=anchor_lines[0];x=min(w['left'] for w in anchor);y=min(w['top'] for w in anchor)
            end=[w for w in words if w['text'].strip('.')=='1.6' and abs(w['left']-x)<=.03*size['width'] and w['top']>y]
            if len(end)!=1:
                warn('veterinary_origin_section_boundary_unavailable',page);continue
            region=[w for w in words if w['left']>=x-.01*size['width'] and y<w['top']<end[0]['top']]
            if country_reference is None:
                from app.domain.document_register.shipment_countries import reference
                country_reference=reference()
            ref=country_reference
            if not ref or ref.get('list_id')!='419COM' or not re.fullmatch(r'[0-9a-f]{64}',ref.get('sha256','')):
                warn('veterinary_origin_country_reference_unavailable',page);continue
            from app.domain.document_register.shipment_countries import fold
            values=[]
            for word in region:
                # Exact country token aliases only. No partial-word/address
                # inference and no replacement of destination/manufacture roles.
                matches=[code for code,names in ref['aliases'].items() if re.fullmatch(r'[A-Z]{2}',code)
                    and (word['text']==code or fold(word['text'].strip('.,')) in {fold(n) for n in names})]
                if matches:values.append((word,matches))
            if len(values)!=1 or len(values[0][1])!=1 or values[0][0]['confidence']<85:
                warn('veterinary_origin_country_unknown_or_ambiguous',page);continue
            word,codes=values[0]
            propose('origin',codes[0],word,size,'veterinary_section1.5_country_of_origin',anchor+[end[0]],
                {k:deepcopy(ref[k]) for k in ('list_id','on','sha256')})
    for field in ('hs_code','origin'):
        proposals=[p for p in report['proposals'] if p['field']==field]
        if len({p['value'] for p in proposals})==1:
            report['fields'][field]={'value':proposals[0]['value'],'evidence':deepcopy(proposals[0]['evidence'])}
        elif proposals:
            report['warnings'].append({'code':'document_layout_fact_conflict','field':field})
    return report
