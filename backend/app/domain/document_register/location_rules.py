"""Bounded source-only customs-place proposals; no carrier or address inference."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
import re

from app.domain.declarations import attachment_packager as packages

TARGETS = ('goods_location', 'presentation_office', 'export_office', 'exit_office')
LABELS = {'goods_location':'Prekių buvimo / pateikimo vieta', 'presentation_office':'Pateikimo muitinės įstaiga',
          'export_office':'Eksporto muitinės įstaiga', 'exit_office':'Išvežimo muitinės įstaiga'}
GOODS_PATHS = {'type_of_location':('typeOfLocation',), 'qualifier_of_identification':('qualifierOfIdentification',),
 'authorisation_number':('authorisationNumber',), 'additional_identifier':('additionalIdentifier',),
 'un_locode':('unLocode',), 'customs_office':('CustomsOffice','referenceNumber'),
 'country':('Address','country'), 'city':('Address','city'), 'street_and_number':('Address','streetAndNumber'),
 'postcode':('Address','postcode')}
OFFICE_PATHS = {'presentation_office':('CustomsOfficeOfPresentation','referenceNumber'),
 'export_office':('CustomsOfficeOfExport','referenceNumber'), 'exit_office':('CustomsOfficeOfExit','referenceNumber')}
OFFICE = re.compile(r'[A-Z]{2}[A-Z0-9]{6}\Z', re.ASCII)
_HEADERS = {'presentation_office':r'(?:pateikimo muitinės įstaiga|pateikimo muitines istaiga|customs office of presentation)',
 'export_office':r'(?:eksporto muitinės įstaiga|eksporto muitines istaiga|customs office of export)',
 'exit_office':r'(?:išvežimo muitinės įstaiga|isvezimo muitines istaiga|customs office of exit)'}

def safe_text(value, maximum=300, empty=False):
    if type(value) is not str or len(value)>maximum or value!=value.strip() or (not empty and not value) or any(ord(c)<32 for c in value):
        raise ValueError('locations_text_invalid')
    return value

def value(target, raw):
    if target not in TARGETS:raise ValueError('locations_target_invalid')
    if target!='goods_location':
        if type(raw) is not str or not OFFICE.fullmatch(raw):raise ValueError('locations_office_format')
        return raw
    if type(raw) is not dict or not raw or set(raw)-set(GOODS_PATHS):raise ValueError('locations_place_shape')
    out={k:safe_text(v,{'type_of_location':1,'qualifier_of_identification':1,'authorisation_number':35,'additional_identifier':8,'un_locode':17,'country':2,'city':35,'street_and_number':70,'postcode':17,'customs_office':8}.get(k,300)) for k,v in raw.items() if v!=''}
    if not all(re.fullmatch('[A-Z]',out.get(k,''),re.ASCII) for k in ('type_of_location','qualifier_of_identification')):
        raise ValueError('locations_place_type_and_qualifier_required')
    if 'customs_office' in out and not OFFICE.fullmatch(out['customs_office']):raise ValueError('locations_office_format')
    if 'country' in out and not re.fullmatch('[A-Z]{2}',out['country'],re.ASCII):raise ValueError('locations_country_format')
    if not any(out.get(k) for k in ('authorisation_number','un_locode','customs_office','street_and_number')):
        raise ValueError('locations_place_identifier_required')
    return out

def _veterinary_route_candidates(text, source):
    """Bounded BG/TR route hint, not an assertion of customs-office competence.

    Veterinary entry posts are not generally customs exit offices. Only the
    explicitly paired Bulgarian Andreevo / Turkish Kapikule route is supported.
    Other routes and missing/unreadable codes remain for operator review.
    """
    if source.get('kind') != 'document' or not re.search(
            r'veterinary\s+health\s+certificate|veterinarinis\s+sertifikatas', text, re.I):
        return []
    header = re.compile(r'(?i)\b[I1]\.15\.?\s*Entry\s+border\s+control\s+post\b')
    out = []
    for match in header.finditer(text):
        tail = text[match.end():match.end()+500]
        following = re.search(r'(?i)\b[I1]\.16\b', tail)
        if following is None:
            continue
        end = match.end()+following.start()
        quote = text[match.start():end].strip()
        if not all(re.search(pattern, quote, re.I) for pattern in (
                r'\bBulgaria\b', r'\bAndreevo\b', r'\bTurkey\b|\bT[uü]rkiye\b',
                r'\bKap[iı]kule\b')):
            continue
        codes = list(re.finditer(r'\bBG[A-Z0-9]{6}\b', text[match.start():end], re.ASCII))
        if len(codes) != 1:
            continue
        code = codes[0]
        evidence = {**deepcopy(source), 'field':'I.15',
                    'start':match.start()+code.start(), 'end':match.start()+code.end(),
                    'raw_value':code.group(), 'quote':quote,
                    'quote_start':match.start(), 'quote_end':end,
                    'source_role':'veterinary_entry_border_control_post',
                    'rule':'veterinary_bg_tr_route_v1'}
        row = {'target':'exit_office', 'value':code.group(), 'source':evidence,
               'requires_review':True, 'official_codes_verified':False,
               'review_note':'Veterinarinio sertifikato maršruto pasiūlymas. Patikrinkite, ar šis postas tinka muitinės išvežimo įstaigos vaidmeniui.'}
        row['candidate_id'] = packages._digest(row)
        out.append(row)
        if len(out) >= 10:
            break
    return out


def candidates(text, source):
    """Explicit office labels or bounded, review-only veterinary route evidence."""
    out=[]
    for target,header in _HEADERS.items():
        pattern=re.compile(r'(?im)^\s*'+header+r'\s*[:=]\s*([A-Z]{2}[A-Z0-9]{6})[ \t]*$',re.IGNORECASE)
        for match in pattern.finditer(text):
            raw=match.group(1)
            if not OFFICE.fullmatch(raw):continue
            evidence={**deepcopy(source),'start':match.start(1),'end':match.end(1),'raw_value':raw}
            row={'target':target,'value':raw,'source':evidence}
            row['candidate_id']=packages._digest(row);out.append(row)
            if len(out)>=40:return out
    place_header=re.compile(r'(?im)^[ \t]*(?:prekių buvimo vieta|prekiu buvimo vieta|prekių pateikimo vieta|location of goods)[ \t]*:[ \t]*(.*)$')
    leaves={'vietos tipas':'type_of_location','identifikavimo žymuo':'qualifier_of_identification','identifikavimo zymuo':'qualifier_of_identification','leidimo numeris':'authorisation_number','papildomas identifikatorius':'additional_identifier','un/locode':'un_locode','vietos muitinės įstaiga':'customs_office','šalis':'country','salis':'country','miestas':'city','adresas':'street_and_number','pašto kodas':'postcode','pasto kodas':'postcode'}
    for match in place_header.finditer(text):
        raw=match.group(1).strip();place={}
        if raw and len(raw)<=70:place['street_and_number']=raw
        end=match.end()
        for line in text[match.end():].splitlines()[1:12]:
            if not line.strip():break
            pair=line.split(':',1)
            if len(pair)!=2 or pair[0].strip().lower() not in leaves:break
            key=leaves[pair[0].strip().lower()];raw_value=pair[1].strip()
            if len(raw_value)>70:break
            place[key]=raw_value;end=text.find(line,end)+len(line)
        if not place:continue
        row={'target':'goods_location','value':place,'source':{**deepcopy(source),'start':match.start(),'end':end,'raw_value':text[match.start():end]},'requires_review':True}
        row['candidate_id']=packages._digest(row);out.append(row)
    out.extend(_veterinary_route_candidates(text, source))
    return out[:40]

def matching(rule, context, today=None):
    day=today or datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
    return bool(rule['enabled'] and rule['valid_from']<=day<=rule['valid_to'] and
                all(rule[k]==context[k] for k in ('carrier','transport_mode','direction')))

def questions(selected, proposed):
    out=[]
    for target in TARGETS:
        differing=any(c['target']==target and c['conflicts_with_selected'] for c in proposed)
        if target not in selected or differing:
            if target=='exit_office':
                # A request for a name/country is usable by a client who does
                # not know customs codes. Never turn a destination-country
                # veterinary entry post into an EU exit office.
                out.append({'target':target,'channel':'email','status':'prepared_not_sent',
                    'subject':'Prašymas patikslinti prekių išvežimo iš Europos Sąjungos punktą',
                    'text':('Laba diena,\n\nPrašome patikslinti, per kurį punktą šio užsakymo prekės '
                            'išvažiuos iš Europos Sąjungos. Nurodykite punkto pavadinimą ir šalį; '
                            'jei žinote, pridėkite muitinės įstaigos kodą. '
                            +('Turimuose šaltiniuose nurodyti duomenys nesutampa.' if differing else
                              'Pagal šiuo metu patikrintus šaltinius ES išvežimo punktas dar nepatvirtintas.')
                            +' Jei ši informacija pateikta kitame laiške ar dokumente, prašome jį persiųsti.\n\nAčiū.'),
                    'search_sources':['order_correspondence','veterinary_documents','other_order_documents'],
                    'reason':'conflicting_sources' if differing else 'no_confirmed_eu_exit_office',
                    'recipient_resolution_required':True,'send_requires_operator_approval':True,'can_send':False})
            else:
                out.append({'target':target,'text':('Prašome patikslinti prieštaringus duomenis: ' if differing else 'Prašome nurodyti: ')+LABELS[target]+'. Nurodykite vietos / įstaigos kodą ir šio užsakymo pagrindimą; fizinei vietai — jos identifikatorių arba tikslų adresą.'})
    return out
