"""IE515 3.10 party rules, original volume III pp.427,430,432,441,445,446,483,509.

No mutation; no external EORI-registration or BAP-authorization assertion.
Registry snapshots are local metadata and do not satisfy XML data requirements.
"""
import re
from datetime import date
from app.services.ex_goods_validation import FieldChecks,dated_lists,rows,value

PAGES={'R590LT':[427],'R613LT':[430,431],
       'R675LT':[441],'R706LT':[445],'R720LT':[446],'R972LT':[483],'R1189LT':[509]}
EORI=re.compile(r'[A-Z]{2}[!-~]{1,15}')
def used(node):return bool(node.get('text','').strip()) or any(used(c) for c in node.get('children',[]))

def validate_party_conditions(spec,tree,existing_issues=(),unavailable_lists=(),*,evaluated_conditions=()):
    if spec['id']!='ex-ie515-3.10':return [],[],{'rules':[],'complete':False,'notes':[]}
    # The source-reconciled validator owns its explicit R720 address bindings,
    # including pending results. Keep standalone/unbound legacy checks, without
    # evaluating an already handled field twice or masking another rule.
    handled_postcodes={c.get('path') for c in evaluated_conditions
        if c.get('rules')==['R720LT'] and c.get('status') in {'required','optional','pending'}}
    codes,missing={},[]
    postcode_lists_loaded=False
    checks=FieldChecks(spec,existing_issues,set(unavailable_lists)|set(missing),PAGES)
    address_used=False
    def check_party(s,node,path,rule):
        ident=value(node,'identificationNumber')
        valid=bool(EORI.fullmatch(ident)) if ident else False
        status='pending' if ident and not valid else 'required' if not ident else 'prohibited'
        reason='Pirmiausia nurodykite tinkamo formato EORI.' if status=='pending' else 'Šiuo atveju būtinas pavadinimas ir adresas.' if status=='required' else 'Nurodžius šį EORI, pavadinimas ir adresas pranešime neteikiami; pilni rekvizitai gali likti vietinėje kortelės kopijoje.'
        checks.field(node,path,'name',rule,status,reason)
        condition=checks.condition(path+'/Address',rule,status,reason)
        addresses=rows(node,'Address')
        if status=='required' and not any(used(a) for a in addresses):checks.issue(condition,'Reikia adreso. '+reason)
        if status=='prohibited' and any(used(a) for a in addresses):checks.issue(condition,'Adreso grupė šiame pranešime neteikiama. '+reason)
    def walk(s,node,path):
        nonlocal address_used,codes,missing,postcode_lists_loaded
        names=next((c for c in s['children'] if c['tag']=='name'),{})
        # R645LT root parties are evaluated once by ex_conditional_validation.
        if 'R613LT' in names.get('rules',[]):check_party(s,node,path,'R613LT')
        if (s['tag']=='Address' and any('R720LT' in c['rules'] for c in s['children'])
                and path+'/postcode[1]' not in handled_postcodes):
            if not postcode_lists_loaded:
                codes,missing=dated_lists({'515COM'},date.today().isoformat())
                checks.unavailable.update(missing)
                postcode_lists_loaded=True
            address_used=True;country=checks.known(node,path,'country')
            pending=not country or bool(missing) or '515COM' in unavailable_lists or 'snapshot' in unavailable_lists
            status='pending' if pending else 'optional' if country in codes['515COM'] else 'required'
            checks.field(node,path,'postcode','R720LT',status,'Pašto kodą leidžiama praleisti tik oficialaus išimčių sąrašo šalims. Nežinomos reikšmės nespėjamos.' if not pending else 'Pašto kodo privalomumui nustatyti reikia galiojančios šalies ir oficialaus išimčių žinyno.')
        for child_schema in s['children']:
            for index,child in enumerate(rows(node,child_schema['tag']),1):
                cp=path+'/'+child_schema['tag']+f'[{index}]'
                raw=child.get('text','')
                if 'R590LT' in child_schema['rules'] and raw:
                    condition=checks.condition(cp,'R590LT','constraint','EORI turi prasidėti dviem didžiosiomis lotyniškomis raidėmis, po jų – nuo 1 iki 15 leistinų ASCII simbolių be tarpų.')
                    if not EORI.fullmatch(raw):checks.issue(condition,'Netinkamas identifikavimo numerio / EORI formatas.')
                if 'R1189LT' in child_schema['rules'] and raw:
                    condition=checks.condition(cp,'R1189LT','constraint','Šiam kontaktiniam telefonui reikia +370 ir 8 skaitmenų, be tarpų.')
                    if not re.fullmatch(r'\+370[0-9]{8}',raw):checks.issue(condition,'Telefono numeris neatitinka +370xxxxxxxx formato.')
                if child_schema['children']:walk(child_schema,child,cp)
    walk(spec['tree'],tree,'Declaration')
    declarant=next(iter(rows(tree,'Declarant')),{})
    office=next(iter(rows(tree,'CustomsOfficeOfPresentation')),{})
    office_raw=value(office,'referenceNumber')
    office_known=checks.known(office,'Declaration/CustomsOfficeOfPresentation[1]','referenceNumber') if office else None
    for i,rep in enumerate(rows(tree,'Representative'),1):
        rp=f'Declaration/Representative[{i}]';rid=value(rep,'identificationNumber');did=value(declarant,'identificationNumber')
        valid_ids=bool(EORI.fullmatch(rid) and EORI.fullmatch(did))
        condition=checks.condition(rp+'/identificationNumber[1]','R675LT','constraint' if valid_ids else 'pending','Atstovo ir deklaranto EORI negali sutapti.' if valid_ids else 'Palyginimui reikia abiejų tinkamo formato EORI.')
        if valid_ids and rid==did:checks.issue(condition,'Atstovo EORI sutampa su deklaranto EORI.')
        status=value(rep,'status');pending=bool(office_raw and not office_known)
        condition=checks.condition(rp+'/status[1]','R972LT','pending' if pending else 'constraint','Kai pateikimo muitinė ne LT, galimas tik tiesioginis atstovavimas (2); kitu atveju – 2 arba 3.' if not pending else 'Pirmiausia patikslinkite pateikimo muitinės kodą.')
        allowed={'2'} if office_known and not office_known.startswith('LT') else {'2','3'}
        if not pending and status and status not in allowed:checks.issue(condition,'Atstovavimo statusas neatitinka pateikimo muitinės šalies sąlygos.')
        if status in {'2','3'}:
            checks.condition(rp+'/identificationNumber[1]','R706LT','pending','Atstovavimo įgaliojimą reikia patvirtinti BAP. Vien įrašas organizacijų registre įgaliojimo nepatvirtina.')
    return checks.issues,checks.conditions,{'rules':[r for r in PAGES if r != 'R706LT'],'external_rules':['R706LT'],'complete':False,'unavailable_lists':missing if address_used else [],'notes':['R706LT: BAP įgaliojimas lokaliai nepatvirtinamas. EORI formatas nereiškia jo registracijos patvirtinimo. R733LT/R735LT pereinamojo laikotarpio ribos šiame modulyje nevertinamos.']}
