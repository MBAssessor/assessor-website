"""Versioned customs field catalog for draft entry, not a customs submission validator."""
from functools import lru_cache
from pathlib import Path
import json,re
from decimal import Decimal,InvalidOperation
from fastapi import HTTPException

BASE=Path(__file__).resolve().parents[1]/'customs/forms'

def _exact_ex_mass_decimal(spec):
    """Three original EX decimal facets; no unit or business-rule inference."""
    bindings={
        'IE515.Declaration.GoodsShipment.Consignment.grossMass':
            (133,0,['R581LT','R757LT','R758LT'],'18 04 000 000','minExclusive'),
        'IE515.Declaration.GoodsShipment.GoodsItem.netMass':
            (141,1,['R581LT','R907LT','R1212LT'],'18 01 000 000','minExclusive'),
        'IE515.Declaration.GoodsShipment.GoodsItem.grossMass':
            (141,0,['R582LT','R758LT','R908LT','R909LT','R910LT'],'18 04 000 000','minInclusive'),
    }
    binding=bindings.get(spec.get('path'))
    if binding is None:return False
    page,minimum,rules,de,bound=binding
    return (type(spec.get('source_page')) is int and spec['source_page']==page
            and type(spec.get('min')) is int and spec['min']==minimum
            and type(spec.get('max')) is int and spec['max']==1
            and spec.get('rules')==rules and spec.get('de')==de
            and spec.get('system') is False and spec.get('children')==[]
            and spec.get('facets')=={'base':'decimal','totalDigits':'16','fractionDigits':'6',bound:'0'})

@lru_cache(maxsize=1)
def _supporting_date_schema():
    # Both original EX SupportingDocumentDateOfValidityST uses restrict only
    # xs:date. Let the existing XML Schema engine handle its calendar/lexical
    # space (including timezone and extended years), never normalize a draft.
    from lxml import etree
    parser=etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False)
    return etree.XMLSchema(etree.fromstring(
        b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
        b'<xs:element name="dateOfValidity" type="xs:date"/></xs:schema>',parser))

def _supporting_date_valid(value):
    from lxml import etree
    try:
        node=etree.Element('dateOfValidity')
        # xs:date has fixed XML whitespace=collapse. Apply it only to this
        # validation witness: libxml2 does not collapse all date literals.
        node.text=re.sub(r'[ \t\r\n]+',' ',value).strip(' ')
        return _supporting_date_schema().validate(node)
    except (ValueError,UnicodeError):
        # Canonical draft strings can contain non-XML characters. Report the
        # field issue rather than failing the existing partial-draft check.
        return False

@lru_cache
def profiles():return json.loads((BASE/'index.json').read_text(encoding='utf8'))
@lru_cache
def profile(identifier):
    if identifier not in {p['id'] for p in profiles()}:raise HTTPException(404,'Muitinės šablonas nerastas.')
    return json.loads((BASE/(identifier+'.json')).read_text(encoding='utf8'))

def blank(schema):
    children=[]
    for c in schema['children']:
        if c['system']:continue
        for _ in range(c['min'] if c['children'] else 1):children.append(blank(c))
    return {'tag':schema['tag'],'text':'','children':children}

def inspect(identifier,tree):
    """Reject forged structure; report incomplete/invalid draft values without marking ready."""
    spec=profile(identifier);issues=[];count=0
    from app.services.ex_reference_warehouse_format import _bindings as reference_format_bindings
    raw_reference_rules=reference_format_bindings(spec)[0] if identifier=='ex-ie515-3.10' else {}
    from app.services.ex_trader_identifier_format import _bindings as trader_identifier_bindings
    raw_trader_fields=trader_identifier_bindings(spec) if identifier=='ex-ie515-3.10' else {}
    def check(s,n,path):
        nonlocal count
        count+=1
        if count>20000 or not isinstance(n,dict) or set(n)-{'tag','text','children','registry_snapshot','paper_data'}:raise HTTPException(422,'Netinkama arba per didelė šablono struktūra.')
        if 'paper_data' in n:
            from app.schemas.paper_data import validate_paper_data
            try:validate_paper_data(n.get('tag'),n['paper_data'],identifier)
            except ValueError:raise HTTPException(422,'Netinkami vietiniai EX blanko duomenys.')
        if 'registry_snapshot' in n:
            from app.schemas.party_registry import validate_snapshot
            try:validate_snapshot(n.get('tag'),n['registry_snapshot'])
            except ValueError:raise HTTPException(422,'Netinkama registro rekvizitų kopija.')
        if n.get('tag')!=s['tag'] or not isinstance(n.get('text',''),str) or not isinstance(n.get('children',[]),list) or len(n.get('text',''))>20000:raise HTTPException(422,'Netinkamas šablono laukas.')
        def issue(message):issues.append({'path':path,'label':s['label'],'message':message,'de':s.get('de'),'rules':s['rules']})
        if s['children']:
            if n.get('text'):raise HTTPException(422,'Duomenų grupė negali turėti tekstinės reikšmės.')
            allowed={c['tag']:c for c in s['children'] if not c['system']};grouped={}
            for child in n.get('children',[]):
                if not isinstance(child,dict) or child.get('tag') not in allowed:raise HTTPException(422,'Nežinomas arba sistemos valdomas laukas.')
                grouped.setdefault(child['tag'],[]).append(child)
            for tag,c in allowed.items():
                rows=grouped.get(tag,[])
                if len(rows)>c['max']:raise HTTPException(422,'Viršytas leistinas grupės kartojimas: '+tag)
                if len(rows)<c['min']:issues.append({'path':path+'/'+tag,'label':c['label'],'message':'Trūksta privalomo elemento.','de':c.get('de'),'rules':c['rules']})
                for i,child in enumerate(rows):check(c,child,path+'/'+tag+f'[{i+1}]')
        else:
            if n.get('children'):raise HTTPException(422,'Paprastas laukas negali turėti papildomų elementų.')
            value=n.get('text','').strip();f=s.get('facets',{})
            # These pinned xs:string facets preserve raw whitespace, including
            # a legal WarehouseIdentifierST space. This is no registry verdict.
            raw_reference_paths={
                'IE515.Declaration.GoodsShipment.Warehouse.identifier':'R1250LT',
                'IE515.Declaration.GoodsShipment.GoodsItem.referenceNumberUCR':'R939LT',
            }
            if raw_reference_rules.get(raw_reference_paths.get(s.get('path'))):
                value=n.get('text','')
            if raw_trader_fields.get(s.get('path')):
                value=n.get('text','')
            # Pinned original xs:decimal fields use XML whitespace collapse
            # and exact value facets. Raw drafts are never normalized.
            payable_decimal=(identifier=='ex-ie515-3.10'
                    and s.get('path')=='IE515.Declaration.GoodsShipment.GoodsItem.DutiesAndTaxes.payableTaxAmount'
                    and s.get('source_page')==148 and s.get('min')==1 and s.get('max')==1
                    and s.get('rules')==['R582LT']
                    and f=={'base':'decimal','totalDigits':'16','fractionDigits':'2','minInclusive':'0'})
            exact_decimal=payable_decimal or (identifier=='ex-ie515-3.10' and _exact_ex_mass_decimal(s))
            decimal_lexical=re.sub(r'[ \t\r\n]+',' ',n.get('text','')).strip(' ') if exact_decimal else None
            # One pinned ContainerIndicatorST facet, with xs:boolean XML
            # whitespace collapse. Do not infer general XSD regex support.
            if (identifier=='ex-ie515-3.10'
                    and s.get('path')=='IE515.Declaration.GoodsShipment.Consignment.containerIndicator'
                    and s.get('source_page')==133 and s.get('min')==0 and s.get('max')==1
                    and s.get('rules')==['R752LT']
                    and f=={'base':'boolean','pattern':['0|1']}):
                lexical=re.sub(r'[ \t\r\n]+',' ',n.get('text','')).strip(' ')
                if lexical not in ('0','1'):
                    issue('Konteinerio požymiui schema leidžia tik 0 arba 1.')
            if not value:
                # Preserve the existing required-empty diagnostic. A present
                # non-XML separator is additionally invalid decimal syntax.
                if exact_decimal and decimal_lexical:
                    issue('Reikia skaičiaus; trupmenai naudokite tašką.')
                if s['min']:issue('Privaloma užpildyti, kai ši grupė naudojama.')
                return
            # DescriptionOfGoodsST is xs:string (whitespace preserved).
            # R580/R596 text checks run separately; maxLength512 must also
            # see the original text, without inferring R911's TPendDate.
            if (identifier=='ex-ie515-3.10'
                    and s.get('path')=='IE515.Declaration.GoodsShipment.GoodsItem.descriptionOfGoods'):
                value=n.get('text','')
            # R941LT is this exact finite character range, not a general
            # translation of XSD patterns to Python regular expressions.
            # Blank optional input remains unused; nonblank xs:string keeps
            # its original whitespace for the pattern and maxLength checks.
            if (identifier=='ex-ie515-3.10'
                    and s.get('path')=='IE515.Declaration.GoodsShipment.GoodsItem.regionOfDispatch'
                    and f.get('pattern')==['[!-~]{1,}']):
                value=n.get('text','')
                if any(not 33<=ord(char)<=126 for char in value):
                    issue('Regionas gali turėti tik simbolius nuo „!“ iki „~“, be tarpų.')
            if 'length' in f and len(value)!=int(f['length']):issue('Reikia tiksliai '+f['length']+' simbolių.')
            if (identifier=='ex-ie515-3.10'
                    and s.get('path') in (
                        'IE515.Declaration.GoodsShipment.SupportingDocument.dateOfValidity',
                        'IE515.Declaration.GoodsShipment.GoodsItem.SupportingDocument.dateOfValidity')
                    and s.get('source_page') in (131,144) and s.get('min')==0 and s.get('max')==1
                    and s.get('rules')==[] and f=={'base':'date'}
                    and not _supporting_date_valid(n.get('text',''))):
                issue('Neteisingas datos formatas arba kalendorinė data (schemos xs:date tipas).')
            if 'maxLength' in f and len(value)>int(f['maxLength']):issue('Daugiausia '+f['maxLength']+' simbolių.')
            if 'minLength' in f and len(value)<int(f['minLength']):issue('Mažiausiai '+f['minLength']+' simbolių.')
            if f.get('enumeration') and value not in f['enumeration']:issue('Reikšmė neatitinka leistinų schemos reikšmių.')
            if f.get('base')=='boolean' and value not in ('true','false','0','1'):issue('Leidžiama true, false, 0 arba 1.')
            if f.get('base') in ('decimal','integer','int','nonNegativeInteger','positiveInteger'):
                try:
                    numeric=decimal_lexical if exact_decimal else value
                    pattern=r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)' if exact_decimal else r'[+-]?\d+(?:\.\d+)?'
                    if not re.fullmatch(pattern,numeric):raise InvalidOperation
                    num=Decimal(numeric)
                    if f['base']!='decimal' and num!=num.to_integral_value():issue('Reikia sveikojo skaičiaus.')
                    for bound,op in [('minInclusive',lambda a,b:a<b),('maxInclusive',lambda a,b:a>b),
                                     ('minExclusive',lambda a,b:a<=b),('maxExclusive',lambda a,b:a>=b)]:
                        if bound in f and op(num,Decimal(f[bound])):issue('Reikšmė viršija schemos ribas: '+bound+' '+f[bound])
                    if exact_decimal:
                        # Exact decimal value facets, independent of the
                        # active Decimal context: never normalize/round raw.
                        parts=num.as_tuple();digits=parts.digits;exponent=parts.exponent
                        if not any(digits):
                            fractional=0;total=1
                        else:
                            end=len(digits)
                            while digits[end-1]==0:
                                end-=1;exponent+=1
                            fractional=max(0,-exponent)
                            total=max(end+max(0,exponent),fractional)
                        if total>int(f['totalDigits']):issue('Per daug skaitmenų; iš viso leidžiama '+f['totalDigits']+'.')
                        if fractional>int(f['fractionDigits']):issue('Per daug skaitmenų po kablelio.')
                    else:
                        if 'fractionDigits' in f and max(0,-num.as_tuple().exponent)>int(f['fractionDigits']):issue('Per daug skaitmenų po kablelio.')
                except InvalidOperation:issue('Reikia skaičiaus; trupmenai naudokite tašką.')
    check(spec['tree'],tree,'Declaration')
    from app.services.ex_recipient_list import validate_recipient_list
    issues.extend(validate_recipient_list(identifier,tree))
    from app.services.ex_tax_editor import validate_tax_editor
    issues.extend(validate_tax_editor(identifier,tree))
    from app.services.ex_mif import validate_mif
    issues.extend(validate_mif(identifier,tree))
    from app.services.ex_date_context_validation import validate_date_context_conditions
    date_context_issues,date_context_conditions,date_context_coverage=validate_date_context_conditions(spec,tree,issues)
    from app.services.ex_eu_context_validation import validate_eu_context_conditions
    eu_context_issues,eu_context_conditions,eu_context_coverage=validate_eu_context_conditions(spec,tree,issues)
    from app.services.ex_office_context_validation import validate_office_context_conditions,requested_procedure_reference
    office_context_issues,office_context_conditions,office_context_coverage=validate_office_context_conditions(spec,tree,issues,procedure_reference=requested_procedure_reference() if identifier=='ex-ie515-3.10' else None)
    from app.services.ex_transition_length_validation import validate_transition_length_conditions
    transition_length_issues,transition_length_conditions,transition_length_coverage=validate_transition_length_conditions(spec,tree,issues)
    from app.services.ex_excise_external_context import validate_excise_external_context
    excise_external_issues,excise_external_conditions,excise_external_coverage=validate_excise_external_context(spec,tree,issues)
    from app.services.ex_authorisation_external_context import validate_authorisation_external_context
    authorisation_external_issues,authorisation_external_conditions,authorisation_external_coverage=validate_authorisation_external_context(spec,tree,issues)
    from app.services.ex_certex_external_context import validate_certex_external_context
    certex_external_issues,certex_external_conditions,certex_external_coverage=validate_certex_external_context(spec,tree,issues)
    from app.services.ex_transition_transport_context import validate_transition_transport_context
    transition_transport_issues,transition_transport_conditions,transition_transport_coverage=validate_transition_transport_context(spec,tree,issues)
    from app.services.ex_transition_mass_context import validate_transition_mass_context
    transition_mass_issues,transition_mass_conditions,transition_mass_coverage=validate_transition_mass_context(spec,tree,issues)
    from app.services.ex_transition_destination_procedure_context import validate_transition_destination_procedure_context
    transition_destination_issues,transition_destination_conditions,transition_destination_coverage=validate_transition_destination_procedure_context(spec,tree,issues)
    from app.services.ex_reference_warehouse_format import validate_reference_warehouse_format
    reference_format_issues,reference_format_conditions,reference_format_coverage=validate_reference_warehouse_format(spec,tree,issues)
    from app.services.ex_trader_identifier_format import validate_trader_identifier_format
    trader_format_issues,trader_format_conditions,trader_format_coverage=validate_trader_identifier_format(spec,tree,issues)
    from app.services.customs_code_validation import validate_codes
    code_issues,coverage=validate_codes(spec,tree)
    issues.extend(code_issues)
    from app.services.ex_conditional_validation import validate_conditions
    conditional_issues,conditions,conditional_coverage=validate_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_goods_validation import validate_goods_conditions
    goods_issues,goods_conditions,goods_coverage=validate_goods_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_special_validation import validate_special_conditions
    special_issues,special_conditions,special_coverage=validate_special_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_fgas_validation import validate_fgas_conditions
    fgas_issues,fgas_conditions,fgas_coverage=validate_fgas_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_certificate_validation import validate_certificate_conditions
    certificate_issues,certificate_conditions,certificate_coverage=validate_certificate_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_duplicate_validation import validate_duplicate_conditions
    duplicate_issues,duplicate_conditions,duplicate_coverage=validate_duplicate_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_information_validation import validate_information_conditions
    information_issues,information_conditions,information_coverage=validate_information_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_document_validation import validate_document_conditions
    document_issues,document_conditions,document_coverage=validate_document_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_excise_validation import validate_excise_conditions
    excise_issues,excise_conditions,excise_coverage=validate_excise_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_tax_validation import validate_tax_conditions
    tax_issues,tax_conditions,tax_coverage=validate_tax_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_sequence_validation import validate_sequence_conditions
    sequence_issues,sequence_conditions,sequence_coverage=validate_sequence_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_commodity_validation import validate_commodity_conditions,validate_supplementary_conditions
    commodity_issues,commodity_conditions,commodity_coverage=validate_commodity_conditions(spec,tree,issues,coverage['unavailable_lists'],on=coverage['on'])
    supplementary_issues,supplementary_conditions,supplementary_coverage=validate_supplementary_conditions(spec,tree,issues,coverage['unavailable_lists'],on=coverage['on'])
    from app.services.ex_origin_validation import validate_origin_conditions,validate_region_conditions
    origin_issues,origin_conditions,origin_coverage=validate_origin_conditions(spec,tree,issues,coverage['unavailable_lists'],on=coverage['on'])
    region_issues,region_conditions,region_coverage=validate_region_conditions(spec,tree,issues,coverage['unavailable_lists'],on=coverage['on'])
    from app.services.ex_acceptance_validation import validate_acceptance_conditions
    acceptance_issues,acceptance_conditions,acceptance_coverage=validate_acceptance_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_statistical_validation import validate_statistical_conditions
    statistical_issues,statistical_conditions,statistical_coverage=validate_statistical_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_positive_validation import validate_positive_conditions
    positive_issues,positive_conditions,positive_coverage=validate_positive_conditions(spec,tree,issues,coverage['unavailable_lists'])
    from app.services.ex_national_units_validation import validate_national_units_conditions
    national_units_issues,national_units_conditions,national_units_coverage=validate_national_units_conditions(spec,tree,issues,coverage['unavailable_lists'],on=coverage['on'])
    issues.extend(conditional_issues)
    issues.extend(goods_issues)
    issues.extend(special_issues)
    issues.extend(fgas_issues)
    issues.extend(certificate_issues)
    issues.extend(duplicate_issues)
    issues.extend(information_issues)
    issues.extend(document_issues)
    issues.extend(excise_issues)
    issues.extend(tax_issues)
    issues.extend(sequence_issues)
    issues.extend(commodity_issues)
    conditions.extend(goods_conditions)
    conditions.extend(special_conditions)
    conditions.extend(fgas_conditions)
    conditions.extend(certificate_conditions)
    conditions.extend(duplicate_conditions)
    conditions.extend(information_conditions)
    conditions.extend(document_conditions)
    conditions.extend(excise_conditions)
    conditions.extend(tax_conditions)
    conditions.extend(sequence_conditions)
    conditions.extend(commodity_conditions)
    conditional_coverage['rules']+=goods_coverage['rules']+special_coverage['rules']+fgas_coverage['rules']+certificate_coverage['rules']+duplicate_coverage['rules']+information_coverage['rules']+document_coverage['rules']+excise_coverage['rules']+tax_coverage['rules']
    conditional_coverage['notes']=special_coverage['notes']+fgas_coverage['notes']+certificate_coverage['notes']+duplicate_coverage['notes']+information_coverage['notes']+document_coverage['notes']+excise_coverage['notes']+tax_coverage['notes']
    conditional_coverage['rules']+=sequence_coverage['rules']
    conditional_coverage['notes']+=sequence_coverage['notes']
    conditional_coverage['rules']+=commodity_coverage['rules']
    conditional_coverage['notes']+=commodity_coverage['notes']
    issues.extend(origin_issues)
    conditions.extend(origin_conditions)
    conditional_coverage['rules']+=origin_coverage['rules']
    conditional_coverage['notes']+=origin_coverage['notes']
    issues.extend(region_issues)
    conditions.extend(region_conditions)
    conditional_coverage['rules']+=region_coverage['rules']
    issues.extend(supplementary_issues)
    conditions.extend(supplementary_conditions)
    conditional_coverage['rules']+=supplementary_coverage['rules']
    issues.extend(acceptance_issues)
    conditions.extend(acceptance_conditions)
    conditional_coverage['rules']+=acceptance_coverage['rules']
    conditional_coverage['notes']+=acceptance_coverage['notes']
    issues.extend(statistical_issues)
    conditions.extend(statistical_conditions)
    conditional_coverage['rules']+=statistical_coverage['rules']
    conditional_coverage['notes']+=statistical_coverage['notes']
    issues.extend(positive_issues)
    conditions.extend(positive_conditions)
    conditional_coverage['rules']+=positive_coverage['rules']
    conditional_coverage['notes']+=positive_coverage['notes']
    issues.extend(national_units_issues)
    conditions.extend(national_units_conditions)
    conditional_coverage['rules']+=national_units_coverage['rules']
    conditional_coverage['notes']+=national_units_coverage['notes']
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(national_units_coverage.get('unavailable_lists',[])))
    issues.extend(date_context_issues)
    conditions.extend(date_context_conditions)
    conditional_coverage['rules']+=date_context_coverage['rules']
    conditional_coverage['notes']+=date_context_coverage['notes']
    issues.extend(eu_context_issues)
    conditions.extend(eu_context_conditions)
    conditional_coverage['rules']+=eu_context_coverage['rules']
    conditional_coverage['notes']+=eu_context_coverage['notes']
    issues.extend(office_context_issues)
    conditions.extend(office_context_conditions)
    conditional_coverage['rules']+=office_context_coverage['rules']
    conditional_coverage['notes']+=office_context_coverage['notes']
    issues.extend(transition_length_issues)
    conditions.extend(transition_length_conditions)
    conditional_coverage['rules']+=transition_length_coverage['rules']
    conditional_coverage['notes']+=transition_length_coverage['notes']
    issues.extend(excise_external_issues)
    conditions.extend(excise_external_conditions)
    conditional_coverage['rules']+=excise_external_coverage['rules']
    conditional_coverage['notes']+=excise_external_coverage['notes']
    issues.extend(authorisation_external_issues)
    conditions.extend(authorisation_external_conditions)
    conditional_coverage['rules']+=authorisation_external_coverage['rules']
    conditional_coverage['notes']+=authorisation_external_coverage['notes']
    issues.extend(certex_external_issues)
    conditions.extend(certex_external_conditions)
    conditional_coverage['rules']+=certex_external_coverage['rules']
    conditional_coverage['notes']+=certex_external_coverage['notes']
    issues.extend(transition_transport_issues)
    conditions.extend(transition_transport_conditions)
    conditional_coverage['rules']+=transition_transport_coverage['rules']
    conditional_coverage['notes']+=transition_transport_coverage['notes']
    issues.extend(transition_mass_issues)
    conditions.extend(transition_mass_conditions)
    conditional_coverage['rules']+=transition_mass_coverage['rules']
    conditional_coverage['notes']+=transition_mass_coverage['notes']
    issues.extend(transition_destination_issues)
    conditions.extend(transition_destination_conditions)
    conditional_coverage['rules']+=transition_destination_coverage['rules']
    conditional_coverage['notes']+=transition_destination_coverage['notes']
    issues.extend(reference_format_issues)
    conditions.extend(reference_format_conditions)
    conditional_coverage['rules']+=reference_format_coverage['rules']
    conditional_coverage['notes']+=reference_format_coverage['notes']
    issues.extend(trader_format_issues)
    conditions.extend(trader_format_conditions)
    conditional_coverage['rules']+=trader_format_coverage['rules']
    conditional_coverage['notes']+=trader_format_coverage['notes']
    # Additional source-reconciled EX checks keep incomplete/external-context
    # diagnostics separate from readiness; raw lexical validators read tree.
    from app.services.ex_additional_lexical_validation import validate_additional_lexical
    from app.services.ex_additional_relations_validation import validate_additional_relations
    from app.services.ex_totals_validation import validate_totals_conditions
    from app.services.ex_cross_level_validation import validate_cross_level_conditions
    for validator in (validate_additional_lexical, validate_additional_relations,
                      validate_totals_conditions, validate_cross_level_conditions):
        extra_issues,extra_conditions,extra_coverage=validator(spec,tree,issues,coverage['unavailable_lists'])
        issues.extend(extra_issues)
        conditions.extend(extra_conditions)
        conditional_coverage['rules']+=extra_coverage['rules']
        conditional_coverage['notes']+=extra_coverage['notes']
    # Preserve E-specific classifier, party, origin-region and safety checks
    # alongside the newer source-reconciled checks. No readiness is inferred.
    from app.services.ex_taric_validation import validate_taric_conditions
    from app.services.ex_national_units_registry_validation import validate_national_units
    from app.services.ex_party_validation import validate_party_conditions
    from app.services.ex_origin_region_validation import validate_region_conditions as validate_local_region
    from app.services.ex_security_validation import validate_security_conditions
    for extra_validator in (validate_taric_conditions, validate_national_units,
                            validate_party_conditions, validate_security_conditions):
        cooperative_args={'evaluated_conditions':conditions} if extra_validator in (validate_party_conditions,validate_security_conditions) else {}
        local_issues,local_conditions,local_coverage=extra_validator(spec,tree,issues,coverage['unavailable_lists'],**cooperative_args)
        issues.extend(local_issues)
        conditions.extend(local_conditions)
        conditional_coverage['rules']+=local_coverage['rules']
        conditional_coverage['notes']+=local_coverage['notes']
        coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(local_coverage.get('unavailable_lists',[])))
    local_issues,local_conditions,local_coverage=validate_local_region(spec,tree,issues,coverage['unavailable_lists'],on=coverage['on'])
    issues.extend(local_issues)
    conditions.extend(local_conditions)
    conditional_coverage['rules']+=local_coverage['rules']
    conditional_coverage['notes']+=local_coverage['notes']
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(local_coverage.get('unavailable_lists',[])))
    from app.services.ex_shipment_completeness import validate_shipment_completeness
    shipment_issues,shipment_conditions,shipment_coverage=validate_shipment_completeness(spec,tree,issues,coverage['unavailable_lists'])
    issues.extend(shipment_issues)
    conditions.extend(shipment_conditions)
    conditional_coverage['rules']+=shipment_coverage['rules']
    conditional_coverage['notes']+=shipment_coverage['notes']
    conditional_coverage['pending_fields']=len({c['path'] for c in conditions if c['status']=='pending'})
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(goods_coverage.get('unavailable_lists',[]))|set(special_coverage.get('unavailable_lists',[]))|set(fgas_coverage.get('unavailable_lists',[]))|set(certificate_coverage.get('unavailable_lists',[]))|set(duplicate_coverage.get('unavailable_lists',[]))|set(information_coverage.get('unavailable_lists',[]))|set(document_coverage.get('unavailable_lists',[]))|set(excise_coverage.get('unavailable_lists',[]))|set(tax_coverage.get('unavailable_lists',[])))
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(commodity_coverage['unavailable_lists']))
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(origin_coverage['unavailable_lists']))
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(region_coverage['unavailable_lists']))
    coverage['unavailable_lists']=sorted(set(coverage['unavailable_lists'])|set(supplementary_coverage['unavailable_lists']))
    # Identical diagnostics produced by both retained validator families are
    # displayed once. Distinct messages/statuses/evidence are never collapsed.
    def distinct(values):
        seen=set();result=[]
        for value in values:
            key=json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))
            if key not in seen:seen.add(key);result.append(value)
        return result
    issues=distinct(issues)
    conditions=distinct(conditions)
    conditional_coverage['rules']=distinct(conditional_coverage['rules'])
    conditional_coverage['notes']=distinct(conditional_coverage['notes'])
    conditional_coverage['pending_fields']=len({c['path'] for c in conditions if c['status']=='pending'})
    from app.services.customs_instruction_catalog import evaluate as instruction_evaluate
    instruction_report=instruction_evaluate(spec,tree,{'issues':issues,'issue_count':len(issues),'field_conditions':conditions})
    return {'classifier_checks':coverage,'conditional_checks':conditional_coverage,'field_conditions':conditions,
            'instruction_report':instruction_report,
            'issues':issues,'issue_count':len(issues),'business_rules_checked':False,'ready_for_submission':False,
            'notice':'Tikrinami struktūriniai privalomi laukai ir dalis formatų. Tikrinami įdiegti galiojantys klasifikatoriai ir 30LT/20LT procedūrų deriniai. Likusios sąlyginės taisyklės ir visa XSD atitiktis dar nepatikrintos. Pastabos netrukdo išsaugoti juodraščio.'}
