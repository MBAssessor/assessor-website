"""Narrow IE515 v3.10 relationships, III pp504,505,507,483.

R1045 and R1153 are local presence checks. R1131 needs an authoritative dated
46LT correlation; R974 needs MRN context not represented in DeclarationCT.
Neither is inferred from the machine clock, operator consent or tree metadata.
"""
import hashlib
import json

from app.services.ex_goods_validation import FieldChecks, rows

PAGES = {'R1045LT':[504], 'R1131LT':[505], 'R1153LT':[507], 'R974LT':[483]}
PROFILE_SHA256 = 'cf34693ecb68f27aa426f0316aa4a8ac1da2b3c03b865181c6c1caecaa8f9677'
KNOWN_ADDITIONAL = frozenset('ABCDEFRXYZUV')
NOTE = ('R1045/R1153 tikrina tik vietinį laukų buvimą. R1131 datuotas 46LT '
        'code1=HS+CN+00, code6=1, code2+code3 ir R974 tikras MRN kontekstas '
        'nepatvirtinti; rankinis sutikimas šių faktų nepatvirtina.')


def _leaf(node, tag):
    found = rows(node,tag)
    if not found:return 'absent', None
    if len(found)!=1 or found[0].get('children') or not isinstance(found[0].get('text'),str):
        return 'unknown', None
    raw=found[0]['text']
    if raw=='':return 'absent', None
    if not raw.strip():return 'unknown', None
    return 'present', raw


def validate_additional_relations(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec.get('id')!='ex-ie515-3.10':
        return [],[],{'rules':[],'complete':False,'notes':[]}
    try:
        bound=hashlib.sha256(json.dumps(spec,ensure_ascii=True,sort_keys=True,
            separators=(',',':')).encode()).hexdigest()==PROFILE_SHA256
    except (ValueError,TypeError,UnicodeError):bound=False
    if not bound:
        return [],[{'path':'Declaration','label':'Papildomos EX sąlygos','de':None,
            'rules':[rule],'status':'pending','reason':'Pasikeitęs profilio / šaltinio ryšys; sąlygos išvada nenustatyta.',
            'source_pages':[]} for rule in PAGES],{'rules':list(PAGES),'complete':False,'notes':[NOTE], 'pending_fields':1}
    checks=FieldChecks(spec,existing_issues,unavailable_lists,PAGES)
    def condition(path,rule,status,reason):
        return checks.condition(path,rule,status,reason)
    kind_state,kind=_leaf(tree,'additionalDeclarationType')
    # Literal R/D/E/F presence remains known even if another relationship
    # reports an error on the same field; that error cannot waive this rule.
    kind_known=kind_state=='present' and kind in KNOWN_ADDITIONAL
    presentation,_=_leaf(tree,'dateAndTimeOfPresentationOfGoods')
    if presentation!='absent':
        # mrn is not an editable IE515 field; absence in this partial tree is
        # not evidence about the saved declaration/customs case's MRN state.
        condition('Declaration/dateAndTimeOfPresentationOfGoods[1]','R974LT',
            'optional' if kind_known and kind not in 'DEF' else 'pending',
            'R974 D/E/F šakai reikia tikro šios deklaracijos MRN buvimo konteksto; '
            'IE515 ruošinyje MRN lauko nėra. Datos leistinumas nenuspręstas.'
            if not kind_known or kind in 'DEF' else
            'Žinoma rūšis nėra D/E/F; R974 draudimo sąlyga neįjungta. Kitos datos patikros lieka atskiros.')
    shipments=rows(tree,'GoodsShipment')
    for sn,shipment in enumerate(shipments,1):
        sp=f'Declaration/GoodsShipment[{sn}]'
        header,_=_leaf(shipment,'dateOfAcceptance')
        for gi,item in enumerate(rows(shipment,'GoodsItem'),1):
            gp=sp+f'/GoodsItem[{gi}]'
            acceptance,_=_leaf(item,'dateOfAcceptance')
            if header!='absent' or acceptance!='absent':
                status=('pending' if 'unknown' in (header,acceptance) or len(shipments)!=1 else
                        'prohibited' if header=='present' else 'optional')
                c=condition(gp+'/dateOfAcceptance[1]','R1045LT',status,
                    'Siuntos priėmimo data draudžia prekės priėmimo datą toje pačioje siuntoje; '
                    'tai buvimo, o ne datos formato ar jos teisingumo patikra.')
                if status=='prohibited' and acceptance=='present':
                    checks.issue(c,'Priėmimo data nurodyta ir siuntos, ir prekės lygiu.')
            for ti,tax in enumerate(rows(item,'DutiesAndTaxes'),1):
                tp=gp+f'/DutiesAndTaxes[{ti}]'
                tax_state,tax_type=_leaf(tax,'taxType')
                bases=rows(tax,'TaxBase')
                unit_state,unit=_leaf(bases[0],'measurementUnitAndQualifier') if bases else ('unknown',None)
                if tax_type=='100' and unit_state!='absent':
                    condition(tp+'/TaxBase[1]/measurementUnitAndQualifier[1]','R1131LT','pending',
                        'Pirmos 100 mokesčio bazės vienetas turi sutapti su taikytino datuoto 46LT '
                        'code2+code3, kur code1=HS+CN+00 ir code6=1. Patvirtinto datos / '
                        'vienareikšmio koreliacijos įrašo nėra; vienetas nespėjamas.')
                elif unit_state!='absent' and (tax_state=='unknown' or
                      tp+'/taxType[1]' in checks.invalid or
                      tax_type is not None and (tax_type!=tax_type.strip() or len(tax_type)!=3)):
                    condition(tp+'/TaxBase[1]/measurementUnitAndQualifier[1]','R1131LT','pending',
                        'Mokesčio rūšis dviprasmė; R1131 pirmos bazės vieneto sąlyga nenuspręsta.')
        path=sp+'/SupportingDocument'
        if not kind_known or len(shipments)!=1:
            condition(path,'R1153LT','pending','Nežinoma papildomos deklaracijos rūšis arba siuntos struktūra; 9ED0 sąlyga nenuspręsta.')
        elif kind=='R':
            types=[_leaf(doc,'type') for doc in rows(shipment,'SupportingDocument')]
            found=any(state=='present' and value=='9ED0' for state,value in types)
            uncertain=any(state!='present' or len(value)!=4 for state,value in types)
            c=condition(path,'R1153LT','pending' if not found and uncertain else 'required',
                'Retrospektyviai R deklaracijai reikia siuntos SupportingDocument su type=9ED0; '
                'tai buvimo patikra, o ne leidimo galiojimo ar tinkamumo patvirtinimas.')
            if not found and not uncertain:checks.issue(c,'R rūšies deklaracijoje trūksta siuntos lydimojo dokumento 9ED0.')
        else:
            condition(path,'R1153LT','optional','Žinoma papildoma rūšis nėra R; R1153 nereikalauja 9ED0.')
    return checks.issues,checks.conditions,{'rules':list(PAGES),'complete':False,'notes':[NOTE],
        'pending_fields':len({c['path'] for c in checks.conditions if c['status']=='pending'})}
