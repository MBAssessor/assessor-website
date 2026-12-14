"""Source-bound issuer proposals, without participant-role substitution or writes.

Call only after authenticating the CLEAN source receipt. This function additionally
validates the complete OCR layout itself; a caller-created page index is insufficient.
"""
import re
from statistics import median

VERSION = 'issuer_layout_v1'
LEGAL = re.compile(r'^(?:AB|UAB|MB|JOINT STOCK COMPANY|PUBLIC LIMITED COMPANY|АО|ООО)\s+\S', re.I)
TITLE = {
    'invoice': re.compile(r'\bINVOICE\b', re.I),
    'proforma_invoice': re.compile(r'\bPRO.?FORMA\b', re.I),
    'packing_list': re.compile(r'PACKING LIST|УПАКОВОЧНЫЙ ЛИСТ', re.I),
    'origin_certificate': re.compile(r'CERTIFICATE OF ORIGIN|СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ', re.I),
}
EXPLICIT = re.compile(r'^(?:ISSUED BY|ISSUER|IŠDAVĖJAS|ВЫДАН КЕМ|ОРГАН ВЫДАЧИ)\s*:', re.I)


def _oriented(words, size, angle):
    result = []
    for w in words:
        x,y,dx,dy = (w[k] for k in ('left','top','width','height'))
        if angle == 90:
            x,y,dx,dy = size['height']-y-dy,x,dy,dx
        elif angle == 180:
            x,y = size['width']-x-dx,size['height']-y-dy
        elif angle == 270:
            x,y,dx,dy = y,size['width']-x-dx,dy,dx
        result.append(dict(w,x=x,y=y,dx=dx,dy=dy))
    return result


def _lines(words):
    """Geometric lines split at wide column/logo gaps; never flatten columns."""
    bands=[]
    for w in sorted(words,key=lambda w:w['y']+w['dy']/2):
        cy=w['y']+w['dy']/2
        band=next((b for b in bands if abs(cy-median(v['y']+v['dy']/2 for v in b)) <= .55*median(v['dy'] for v in b)),None)
        if band is None: bands.append([w])
        else: band.append(w)
    result=[]
    for band in bands:
        part=[]
        for w in sorted(band,key=lambda w:w['x']):
            if part and w['x']-part[-1]['x']-part[-1]['dx'] > 5*median(v['dy'] for v in part):
                result.append(part);part=[]
            part.append(w)
        if part: result.append(part)
    return sorted(result,key=lambda b:(min(w['y'] for w in b),min(w['x'] for w in b)))


def _text(line):
    return ' '.join(w['text'] for w in line)


def _result(review, words, *, source_sha256, size, role, anchors):
    selected=sorted(words,key=lambda w:w['start'])
    if not selected or any(w['confidence'] < 55 for w in selected): return None
    start,end=selected[0]['start'],selected[-1]['end']
    # A source interval cannot silently swallow words from another column.
    raw=review['text'][start:end]
    interleaved = re.sub(r'\s+','',raw) != ''.join(w['text'] for w in selected)
    if interleaved:
        all_words=review.get('_issuer_all_words',[])
        omitted=[w for w in all_words if start<=w['start'] and w['end']<=end
                 and not any(w['start']==v['start'] for v in selected)]
        left=min(w['left'] for w in selected);right=max(w['left']+w['width'] for w in selected)
        if not omitted or any(w['left']<right and w['left']+w['width']>left for w in omitted): return None
    value=' '.join(w['text'] for w in selected).strip().rstrip(',')
    if not 3 <= len(value) <= 200 or not any(c.isalpha() for c in value): return None
    keys=('text','page','start','end','left','top','width','height','confidence')
    return {'field_name':'issuer','raw_value':raw,'normalized_value':value,
        'page':selected[0]['page'],'start':start,'end':end,'source_sha256':source_sha256,
        'method':VERSION,'uncertainties':['issuer_role_requires_review']+(['ocr_columns_interleaved'] if interleaved else []),
        'layout_evidence':{'profile':VERSION,'coordinate_space':'ocr_oriented_pixels',
            'page_size':dict(size),'role':role,
            'words':[{k:w[k] for k in keys} for w in selected],
            'source_segments':[{'start':w['start'],'end':w['end'],'raw_value':w['text']} for w in selected],
            'anchors':[{k:w[k] for k in keys} for w in anchors]}}


def issuer_fields(review, layout, *, source_sha256, document_kind, page_start, page_end):
    """Return source proposals only. Invalid/missing geometry fails closed.

    Quality manufacturer/supplier alone is deliberately NOT an issuer rule.
    Invoice seller is an issuer-role proposal only on that invoice's own page.
    Packing/origin letterheads require an own title and a nearby address.
    """
    from app.domain.document_register.layout_tables import validate_layout
    checked=validate_layout(review,layout,source_sha256=source_sha256)
    if (type(page_start) is not int or type(page_end) is not int
            or not 1 <= page_start <= page_end <= len(review['pages'])):
        raise ValueError('issuer_page_range_invalid')
    review={**review,'_issuer_all_words':layout['words']}
    found=[]
    for page in range(page_start,page_end+1):
        size=checked['page_sizes'].get(page)
        if not size: continue
        original=checked['words_by_page'][page]
        # Orientation must itself be witnessed by a readable own title/label.
        for angle in (0,90,180,270):
            lines=_lines(_oriented(original,size,angle))
            own=TITLE.get(document_kind)
            titles=[line for line in lines if own and own.search(_text(line))]
            candidates=[]
            for i,line in enumerate(lines):
                text=_text(line)
                explicit=EXPLICIT.match(text)
                if explicit:
                    colon=next((j for j,w in enumerate(line) if ':' in w['text']),None)
                    if colon is not None: candidates.append((line[colon+1:],'explicit_issuer',line[:colon+1]))
                if document_kind in ('invoice','proforma_invoice') and titles and re.fullmatch(r'Seller\s*:?',text,re.I):
                    x=min(w['x'] for w in line);bottom=max(w['y']+w['dy'] for w in line);h=median(w['dy'] for w in line)
                    nextlines=[b for b in lines if bottom <= min(w['y'] for w in b) <= bottom+4*h
                        and abs(min(w['x'] for w in b)-x)<=2*h and LEGAL.match(_text(b))]
                    if len(nextlines)==1: candidates.append((nextlines[0],'invoice_seller',line))
                if document_kind in ('packing_list','origin_certificate') and titles and LEGAL.match(text):
                    title_y=min(min(w['y'] for w in b) for b in titles)
                    if min(w['y'] for w in line)>=title_y: continue
                    y=min(w['y'] for w in line);x=min(w['x'] for w in line);h=median(w['dy'] for w in line)
                    if any(re.search(r'^(?:CONSIGNEE|RECIPIENT|BUYER|MANUFACTURER|PRODUCER|SUPPLIER|ГРУЗОПОЛУЧАТЕЛЬ|ПРОИЗВОДИТЕЛЬ)\b',_text(b),re.I)
                           and y-4*h<=min(w['y'] for w in b)<y and abs(min(w['x'] for w in b)-x)<3*h for b in lines): continue
                    # Explicit address token on the letterhead or following line.
                    nearby=[b for b in lines if min(w['y'] for w in line)<=min(w['y'] for w in b)<title_y]
                    if not any(re.search(r'\b(?:LT-?\d{5}|\d{5}\s+\S+|ADDRESS|ADRESAS|STREET|STR\.)\b',_text(b),re.I) for b in nearby): continue
                    chosen=[]
                    for w in line:
                        if re.match(r'LT-?\d{5}',w['text'],re.I): break
                        if not any(c.isalpha() for c in w['text']): break
                        chosen.append(w)
                    candidates.append((chosen,'own_letterhead_requires_review',line))
            if document_kind=='veterinary_certificate':
                # Section label plus its own geometric column; 1.6/consignor
                # cannot supply the issuer. Capture value after the translated
                # issuer label, stopping before slash/next section.
                anchors=[b for b in lines if re.search(r'^1\.7\..*Organisation issuing this certificate',_text(b),re.I)]
                for anchor in anchors:
                    x=min(w['x'] for w in anchor);y=min(w['y'] for w in anchor);h=median(w['dy'] for w in anchor)
                    region=[b for b in lines if y<=min(w['y'] for w in b)<=y+8*h and min(w['x'] for w in b)>=x-2*h]
                    value=[];active=False
                    for b in region:
                        s=_text(b)
                        if re.match(r'1\.8\.',s): break
                        if not active and re.search(r'Учреждение,?\s+выдавшее\s+сертификат\s*:',s,re.I):
                            j=next((j for j,w in enumerate(b) if ':' in w['text']),None)
                            if j is not None: value.extend(b[j+1:]);active=True
                        elif active:
                            if any(w['text']=='/' for w in b):
                                value.extend(b[:next(j for j,w in enumerate(b) if w['text']=='/')]);break
                            if re.search('[А-Яа-я]',s): break
                            value.extend(b)
                    if value: candidates.append((value,'veterinary_issuing_organisation',anchor))
            for words,role,anchors in candidates:
                item=_result(review,words,source_sha256=source_sha256,size=size,role=role,anchors=anchors)
                if item and not any((r['start'],r['end'])==(item['start'],item['end']) for r in found): found.append(item)
    if len({item['normalized_value'].casefold() for item in found})>1:
        for item in found: item['uncertainties'].append('multiple_issuer_candidates')
    return found
