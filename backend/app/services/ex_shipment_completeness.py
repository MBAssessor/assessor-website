"""IE515 shipment/item placement and transport completeness; never infer values.

Official v3.10 vol III pp450–456,465–466. Transition phase uses the existing
dated AES policy; unknown phase/dependencies require review, never optionality.
"""
from datetime import date
from app.services.ex_goods_validation import FieldChecks,rows,value,dated_lists
from app.services.ex_security_validation import AES_TRANSITION,transition_phase

PAGES={'R736LT':[450,451],'R737LT':[451],'R738LT':[451],'R739LT':[452],
       'R740LT':[452,453],'R743LT':[453],'R752LT':[456],'R777LT':[465],'R779LT':[465,466]}

def validate_shipment_completeness(spec,tree,existing_issues=(),unavailable_lists=(),*,on=None,transition_end=AES_TRANSITION['end_date']):
    if spec['id']!='ex-ie515-3.10':return [],[],{'rules':[],'notes':[],'complete':False}
    day=on or date.today().isoformat();phase=transition_phase(day,transition_end)
    lists,missing=dated_lists({'446COM','445COM','465COM'},day)
    c=FieldChecks(spec,existing_issues,set(unavailable_lists)|set(missing),PAGES)
    additional=c.known(tree,'Declaration','additionalDeclarationType')
    additional=additional if additional in {'A','B','C','D','E','F','X','Y','Z'} else None
    security=c.known(tree,'Declaration','security')
    for si,shipment in enumerate(rows(tree,'GoodsShipment'),1):
        sp=f'Declaration/GoodsShipment[{si}]';items=rows(shipment,'GoodsItem')
        requested=[];previous=[]
        for i,item in enumerate(items,1):
            proc=rows(item,'Procedure');ip=sp+f'/GoodsItem[{i}]/Procedure[1]'
            requested.append(c.known(proc[0] if len(proc)==1 else {},ip,'requestedProcedure'))
            previous.append(c.known(proc[0] if len(proc)==1 else {},ip,'previousProcedure'))
        procedures_known=bool(items) and all(v in lists.get('446COM',set()) for v in requested) and all(v in lists.get('445COM',set()) for v in previous)
        simplified=additional in {'B','C','E','F'}
        prohibited_nature=simplified or any(v in {'76','77'} for v in requested+previous)
        for tag,rule,uniform in [('countryOfExport','R738LT','R739LT'),('countryOfDestination','R740LT','R743LT'),('natureOfTransaction','R736LT','R737LT')]:
            head=value(shipment,tag);unknown=phase=='unknown'
            if tag=='natureOfTransaction':unknown=unknown or additional is None or (not prohibited_nature and not procedures_known)
            if tag=='countryOfDestination':unknown=unknown or additional is None or (phase=='after_end' and simplified and security not in {'0','1','2','3'})
            c.field(shipment,sp,tag,rule,'pending' if unknown else 'prohibited' if tag=='natureOfTransaction' and prohibited_nature else 'optional',
                    'Siuntos ir prekių lygmens reikšmės nedubliuojamos; neaiškios priklausomybės tikslinamos.')
            vals=[]
            for i,item in enumerate(items,1):
                ip=sp+f'/GoodsItem[{i}]';v=value(item,tag);vals.append(v)
                if unknown:state='pending'
                elif tag=='natureOfTransaction' and (prohibited_nature or phase=='before_or_at_end'):state='prohibited'
                elif head:state='prohibited'
                elif tag=='countryOfExport' and phase=='before_or_at_end' and value(tree,'specificCircumstanceIndicator')=='A20':state='optional'
                elif tag=='countryOfDestination' and phase=='before_or_at_end' and previous[i-1] is None:state='pending'
                elif tag=='countryOfDestination' and phase=='before_or_at_end' and previous[i-1] in {'71','78'}:state='optional'
                elif tag=='countryOfDestination' and phase=='after_end' and simplified and security=='2':state='optional'
                else:state='required'
                c.field(item,ip,tag,rule,state,'Reikšmė turi būti siuntos lygmenyje arba, kai taikoma, visoms prekėms. Tuščia reikšmė nėra patvirtintas pasirinkimas.')
            if vals and all(vals) and len(set(vals))==1:
                cond=c.condition(sp+'/GoodsItem[1]/'+tag+'[1]',uniform,'pending','Vienodą visų prekių reikšmę reikia pateikti siuntos lygmenyje.')
                c.issue(cond,'Vienodos prekių reikšmės turi būti perkeltos į siuntos lygmenį; automatiškai neperrašoma.')
        for ci,con in enumerate(rows(shipment,'Consignment'),1):
            cp=sp+f'/Consignment[{ci}]'
            state='pending' if additional is None else 'prohibited' if simplified else 'optional' if additional=='D' else 'required'
            c.field(con,cp,'containerIndicator','R752LT',state,'Konteinerio požymį reikia pagrįsti dokumentais; jo nebuvimas nereiškia „ne“.')
            for i,departure in enumerate(rows(con,'DepartureTransportMeans'),1):
                state='required' if phase=='after_end' else 'optional' if phase=='before_or_at_end' else 'pending'
                c.field(departure,cp+f'/DepartureTransportMeans[{i}]','nationality','R777LT',state,'Registracijos šalies negalima nustatyti vien iš vežėjo adreso ar numerio formato.')
            mode=c.known(con,cp,'modeOfTransportAtBorder');decl=value(tree,'declarationType')
            known_mode=mode in lists.get('465COM',set())
            if phase=='unknown' or not procedures_known or (mode and not known_mode):state='pending'
            elif phase=='before_or_at_end':state='optional'
            elif not mode:state='prohibited'
            elif decl=='EX' and any(v in {'10','11','23','31'} for v in requested):state='required' if mode not in {'2','5','7'} else 'optional'
            elif decl=='CO' and any(v in {'76','77'} for v in requested):state='prohibited' if mode in {'5','7'} else 'required'
            elif decl not in {'EX','CO'}:state='pending'
            else:state='prohibited'
            path=cp+'/ActiveBorderTransportMeans[1]'
            cond=c.condition(path,'R779LT',state,'Aktyvi transporto priemonė pasienyje tikrinama atskirai; išvykimo duomenys automatiškai nekopijuojami.')
            border=rows(con,'ActiveBorderTransportMeans')
            if state=='required' and not border:c.issue(cond,'Privaloma nurodyti aktyvią transporto priemonę pasienyje.')
            if state=='prohibited' and border:c.issue(cond,'Aktyvios transporto priemonės pasienyje grupė šiomis sąlygomis neleistina.')
    return c.issues,c.conditions,{'rules':list(PAGES),'notes':['Tik nurodytų taisyklių aprėptis; likę ryšių ir turinio reikalavimai nepatvirtinti.'],'complete':False,'transition_phase':phase}
