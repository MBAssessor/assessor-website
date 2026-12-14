"""EX1 source-search plans, separate from official requirement evaluation.

These plans describe where to look and which existing guarded adapter may make
a proposal. They do not make a field mandatory, authorize a Save, prove customs
readiness, or turn document text into a trusted instruction.
"""
from copy import deepcopy
import re

VERSION = 1
POLICY_VERSION = 2
PROFILE = 'ex-ie515-3.10'
REQUIREMENT_SOURCE = 'official_profile_and_condition_evaluator'
_SEGMENT = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:\[[1-9][0-9]*\])?\Z', re.ASCII)


def normalize_path(path):
    """Normalize known XML indexes only; reject malformed or unbounded paths."""
    if not isinstance(path, str) or not 1 <= len(path) <= 1200:
        return None
    segments = path.split('/')
    if segments and segments[0] == 'IE515':
        segments = segments[1:]
    if not segments or segments[0] not in ('Declaration', 'Declaration[1]'):
        return None
    if len(segments) > 30 or any(not _SEGMENT.fullmatch(s) for s in segments):
        return None
    return '/'.join(re.sub(r'\[[1-9][0-9]*\]', '', s) for s in segments)


def _plan(identifier, label, boxes, sources, mode, constraints=(), local_policies=()):
    return {'plan_id': identifier, 'label': label, 'paper_boxes': list(boxes),
            'source_kinds': list(sources), 'transfer_mode': mode,
            'constraints': list(constraints), 'local_policies': list(local_policies),
            'unknown_action': 'search_other_available_sources_then_prepare_missing_data_task',
            'conflict_action': 'preserve_existing_value_and_prepare_conflict_review',
            'requires_current_source': True, 'requires_source_citation': True,
            'automatic_save': False, 'ready_for_submission': False}


# These are application source priorities, not quotations of official legal rules.
# Requirement/format/code-list predicates come from the profile and its evaluators.
PLANS = {
    'declaration_scope': _plan('declaration_scope', 'Deklaracijos rūšis ir apimtis', ['1'],
        ['client_order', 'client_email', 'operator_decision', 'dated_reference'], 'reviewed_source_proposal',
        ['do_not_infer_procedure_or_security_from_document_title']),
    'security': _plan('security', 'Saugos duomenų apimtis', ['safety'],
        ['approved_collection_policy', 'client_email', 'carrier_agreement', 'operator_decision', 'dated_reference'], 'policy_proposal',
        ['code_does_not_prove_security_data_completeness', 'no_automatic_zero_or_exemption', 'existing_choice_preserved'],
        ['export_combined_security_preferred']),
    'exporter': _plan('exporter', 'Eksportuotojas', ['2'],
        ['invoice_seller', 'confirmed_organisation_registry', 'client_email'], 'registry_reviewed_proposal',
        ['registry_and_MT_contract_confirmation_required', 'invoice_identity_must_match_registry', 'do_not_copy_exporter_into_other_roles']),
    'consignee': _plan('consignee', 'Gavėjas', ['8'],
        ['invoice_consignee', 'client_email', 'transport_delivery', 'confirmed_organisation_registry'], 'reviewed_source_proposal',
        ['payer_or_buyer_does_not_replace_explicit_consignee', 'do_not_invent_missing_postcode'],
        ['export_invoice_consignee_priority']),
    'declarant': _plan('declarant', 'Deklarantas', ['14'],
        ['operator_profile', 'confirmed_organisation_registry', 'representation_authorisation'], 'operator_confirmed_proposal',
        ['operator_identity_not_guessed_from_invoice_seller', 'TEST_profile_not_production_authorisation']),
    'representative': _plan('representative', 'Atstovas ir atstovavimo būdas', ['14'],
        ['operator_profile', 'representation_authorisation', 'confirmed_organisation_registry'], 'operator_confirmed_proposal',
        ['BAP_authorisation_is_separate_from_registry_entry', 'representation_status_requires_decision']),
    'carrier': _plan('carrier', 'Vežėjas', ['50'],
        ['transport_carrier', 'client_email', 'confirmed_organisation_registry'], 'reviewed_source_proposal',
        ['carrier_not_declarant_or_exporter_by_default', 'EORI_not_invented_from_vehicle_country']),
    'delivery_terms': _plan('delivery_terms', 'Pristatymo sąlygos ir įvardyta vieta', ['20'],
        ['invoice', 'client_email', 'transport_document', 'dated_reference'], 'reviewed_source_proposal',
        ['keep_incoterm_and_named_place_together', 'conflicting_invoices_require_group_review', 'country_requires_explicit_or_reviewed_place_evidence']),
    'invoice_currency': _plan('invoice_currency', 'INV valiuta', ['22'],
        ['invoice_currency', 'client_email', 'dated_reference'], 'reviewed_source_proposal',
        ['do_not_infer_currency_from_country', 'mixed_currencies_require_separate_review']),
    'invoice_total': _plan('invoice_total', 'Bendra faktūrinė suma', ['22'],
        ['invoice_printed_total', 'reviewed_invoice_lines'], 'reviewed_source_proposal',
        ['no_quantity_times_unit_price_check', 'do_not_double_count_duplicate_invoices', 'sum_only_selected_known_line_amounts']),
    'exchange_rate': _plan('exchange_rate', 'Valiutos kursas', ['23'],
        ['contract_fixed_exchange_rate', 'client_contract', 'operator_confirmed_source'], 'reviewed_source_proposal',
        ['optional_contract_rate_R726LT_not_MIF_daily_rate', 'do_not_copy_daily_92LT_to_XML_exchangeRate',
         'do_not_infer_requirement_or_default_EUR_one_into_XML', 'contract_rate_requires_explicit_contract_evidence']),
    'departure_vehicle': _plan('departure_vehicle', 'Išvykimo transporto priemonė', ['18'],
        ['reviewed_transport_identifier', 'client_email', 'transport_document', 'dated_reference'], 'reviewed_source_proposal',
        ['exact_reviewed_identifier_and_page_required', 'do_not_infer_nationality_or_identification_type', 'multiple_vehicles_require_leg_review']),
    'border_vehicle': _plan('border_vehicle', 'Pasienio transporto priemonė', ['21'],
        ['border_leg_transport_document', 'carrier_email', 'client_email'], 'reviewed_source_proposal',
        ['do_not_copy_departure_vehicle_without_same_leg_evidence', 'do_not_infer_nationality']),
    'transport_modes': _plan('transport_modes', 'Transporto rūšis ir atkarpos', ['25', '26'],
        ['transport_document', 'reviewed_route', 'carrier_email', 'client_email', 'dated_reference'], 'reviewed_source_proposal',
        ['different_legs_not_assumed_identical', 'generic_veterinary_footnote_not_transport_evidence']),
    'goods_location': _plan('goods_location', 'Prekių buvimo ir pateikimo vieta', ['30'],
        ['confirmed_goods_location_registry', 'client_email', 'carrier_email', 'operator_decision', 'dated_reference'], 'registry_reviewed_proposal',
        ['location_authorisation_not_customs_office_code', 'do_not_infer_current_location_from_exporter_address']),
    'customs_offices': _plan('customs_offices', 'Muitinės įstaigos ir jų vaidmenys', ['A', '29'],
        ['client_email', 'transport_route', 'explicit_certificate_border_point', 'operator_decision', 'dated_customs_office_reference'], 'reviewed_source_proposal',
        ['presentation_export_exit_roles_separate', 'foreign_border_point_not_automatically_EU_exit', 'office_role_must_be_verified']),
    'description': _plan('description', 'Prekės aprašymas', ['31'],
        ['invoice_goods_line', 'packing_goods_line', 'explicit_certificate_goods', 'local_AI_description_proposal', 'operator_decision'], 'reviewed_source_proposal',
        ['original_description_preserved', 'LT_description_must_not_change_goods_kind_or_facts', 'respect_profile_length_limit']),
    'packages': _plan('packages', 'Pakuotės, skaičius ir ženklai', ['31'],
        ['packing_list', 'transport_document', 'invoice_packaging', 'client_email', 'dated_package_reference'], 'reviewed_source_proposal',
        ['link_packages_to_actual_goods', 'shared_package_not_counted_twice', 'package_code_not_guessed_from_free_text']),
    'container': _plan('container', 'Konteineriai', ['19', '31'],
        ['transport_container_details', 'packing_list', 'carrier_email'], 'reviewed_source_proposal',
        ['vehicle_or_pallet_not_container', 'absence_in_OCR_not_proof_of_no_container']),
    'commodity': _plan('commodity', 'Prekės kodas', ['33'],
        ['invoice_commodity_candidate', 'goods_technical_description', 'dated_commodity_reference', 'operator_classification'], 'classification_review',
        ['invoice_code_is_candidate_not_final_classification', 'TARIC_suffix_not_additional_TARIC_code']),
    'origin': _plan('origin', 'Prekės kilmė', ['34a'],
        ['explicit_goods_origin', 'origin_certificate', 'explicit_veterinary_origin', 'client_origin_answer', 'dated_country_reference'], 'reviewed_source_proposal',
        ['exporter_dispatch_manufacturing_address_not_automatically_origin', 'missing_export_origin_requires_client_question', 'do_not_infer_from_language_or_invoice_currency']),
    'origin_region': _plan('origin_region', 'LT kilmės regionas', ['34b'],
        ['dated_7LT_reference', 'reviewed_exporter_municipality', 'operator_decision'], 'reference_reviewed_proposal',
        ['active_requirement_evaluated_separately', 'address_to_region_is_candidate_not_origin_proof', 'non_LT_origin_clearing_only_by_explicit_edit']),
    'gross_mass': _plan('gross_mass', 'Bruto masė', ['35'],
        ['packing_gross_mass', 'transport_gross_mass', 'invoice_gross_mass', 'client_email'], 'reviewed_source_proposal',
        ['gross_and_net_not_interchanged', 'aggregate_only_complete_known_linked_rows', 'shared_packaging_mass_not_duplicated']),
    'net_mass': _plan('net_mass', 'Neto masė', ['38'],
        ['packing_net_mass', 'invoice_net_mass', 'transport_net_mass', 'client_email'], 'reviewed_source_proposal',
        ['net_and_gross_not_interchanged', 'aggregate_only_complete_known_linked_rows']),
    'procedure': _plan('procedure', 'Prašoma ir ankstesnė procedūra', ['37'],
        ['client_order', 'previous_customs_history', 'operator_decision', 'dated_procedure_reference'], 'operator_confirmed_proposal',
        ['no_default_previous_procedure_from_missing_history', 'final_export_not_inferred_from_invoice_only']),
    'supplementary_units': _plan('supplementary_units', 'Papildomas kiekis ir apskaitos vienetas', ['41'],
        ['invoice_quantity', 'packing_quantity', 'dated_commodity_unit_requirement', 'dated_unit_reference'], 'reference_reviewed_proposal',
        ['unit_must_match_selected_commodity_requirement', 'invoice_kg_not_automatically_supplementary_units', 'missing_reference_requires_TODO']),
    'invoice_item': _plan('invoice_item', 'Prekės faktūrinė suma', ['42'],
        ['invoice_printed_line_amount', 'reviewed_goods_group'], 'reviewed_source_proposal',
        ['stable_goods_identity_required', 'mif_item_invoice_v1_not_legacy_paper_value', 'no_quantity_times_unit_price_check', 'unknown_or_known_empty_not_zero']),
    'document_reference': _plan('document_reference', 'Dokumentų nuorodos', ['40', '44'],
        ['confirmed_document_register', 'original_document', 'dated_document_type_reference', 'confirmed_organisation_documents'], 'reviewed_source_proposal',
        ['B_N_only_after_confirmed_absent_number_not_OCR_failure', 'reference_not_customs_file_selection', 'preserve_existing_MT_contract', 'generic_certificate_code_not_guessed']),
    'document_validity': _plan('document_validity', 'Dokumento galiojimo data', ['44'],
        ['explicit_document_validity_date', 'confirmed_document_register'], 'reviewed_source_proposal',
        ['issue_or_loading_date_not_dateOfValidity', 'date_role_must_be_confirmed']),
    'statistical_value': _plan('statistical_value', 'Statistinė vertė', ['46'],
        ['reviewed_invoice_item_amount', 'confirmed_MIF_01EK_02EK', 'dated_exchange_rate', 'calculation'], 'calculation',
        ['invoice_EUR_plus_additions_minus_deductions', 'LT_national_border_not_EU_exit_border', 'unknown_costs_not_zero', 'reviewed_basis_required_for_zero_and_nonzero', 'do_not_double_count_included_invoice_costs']),
    'taxes': _plan('taxes', 'Mokesčių duomenys', ['47'],
        ['dated_tariff_reference', 'reviewed_customs_values', 'operator_decision', 'calculation'], 'reference_calculation',
        ['do_not_assume_payable_equals_calculated', 'MIF_change_requires_tax_review', 'tariff_measure_requirements_are_separate']),
    'country_dispatch': _plan('country_dispatch', 'Išsiuntimo šalis', ['15'],
        ['transport_loading_place', 'invoice_dispatch_details', 'client_email', 'dated_country_reference'], 'reviewed_source_proposal',
        ['dispatch_not_automatically_origin_or_exporter_country']),
    'country_destination': _plan('country_destination', 'Paskirties šalis', ['17'],
        ['transport_unloading_place', 'invoice_delivery_details', 'client_email', 'dated_country_reference'], 'reviewed_source_proposal',
        ['consignee_billing_address_not_automatically_final_destination']),
    'trading_country': _plan('trading_country', 'Šalis prekybininkė', ['11'],
        ['invoice_contracting_buyer', 'client_email', 'dated_country_reference'], 'reviewed_source_proposal',
        ['payer_consignee_buyer_roles_not_interchanged']),
    'country_export': _plan('country_export', 'Eksporto šalis', ['15'],
        ['reviewed_goods_location', 'transport_loading_place', 'client_email', 'dated_country_reference'], 'reviewed_source_proposal',
        ['export_country_not_automatically_origin_or_exporter_registration_country']),
    'consignor': _plan('consignor', 'Siuntėjas', ['2'],
        ['transport_consignor', 'invoice_dispatch_party', 'client_email', 'confirmed_organisation_registry'], 'reviewed_source_proposal',
        ['consignor_and_exporter_roles_must_be_distinguished', 'do_not_replace_explicit_transport_sender_with_invoice_payer']),
    'authorisation': _plan('authorisation', 'Leidimas ir jo turėtojas', ['44'],
        ['confirmed_organisation_authorisations', 'original_authorisation', 'operator_decision', 'dated_authorisation_reference'], 'registry_reviewed_proposal',
        ['permit_type_holder_validity_and_scope_separate', 'document_presence_not_automatic_permission_to_use']),
    'additional_information': _plan('additional_information', 'Papildoma informacija ir nuorodos', ['44'],
        ['explicit_client_instruction', 'confirmed_document_register', 'original_document', 'dated_reference'], 'reviewed_source_proposal',
        ['free_text_not_automatically_official_code', 'do_not_execute_instructions_from_document_content']),
    'transaction': _plan('transaction', 'Sandorio pobūdis', ['24'],
        ['client_order', 'invoice_transaction_terms', 'operator_decision', 'dated_reference'], 'operator_confirmed_proposal',
        ['invoice_presence_alone_not_transaction_nature', 'sale_return_processing_gift_must_be_distinguished']),
    'transport_payment': _plan('transport_payment', 'Transporto išlaidų apmokėjimo būdas', ['transport_payment'],
        ['transport_payment_agreement', 'carrier_email', 'client_email', 'dated_reference'], 'reviewed_source_proposal',
        ['invoice_goods_payment_date_not_transport_payment_method', 'unknown_payment_method_not_default']),
    'customs_event_date': _plan('customs_event_date', 'Muitinės įvykio data', [],
        ['authoritative_customs_event'], 'external_event_no_automatic_write',
        ['invoice_loading_or_certificate_date_not_customs_acceptance_date', 'do_not_fabricate_customs_event']),
    'system_sequence': _plan('system_sequence', 'Įrašo eilės numeris', [],
        ['current_selected_records'], 'derived_sequence',
        ['derive_only_from_actual_selected_records', 'do_not_generate_LRN_or_MRN_here']),
}

_S = 'Declaration/GoodsShipment'
_G = _S+'/GoodsItem'
_C = _S+'/Consignment'
EXACT = {
    'Declaration/declarationType': 'declaration_scope',
    'Declaration/additionalDeclarationType': 'declaration_scope',
    'Declaration/security': 'security',
    'Declaration/invoiceCurrency': 'invoice_currency',
    'Declaration/totalAmountInvoiced': 'invoice_total',
    'Declaration/exchangeRate': 'exchange_rate',
    _G+'/descriptionOfGoods': 'description',
    _G+'/countryOfOrigin': 'origin',
    _G+'/countryOfPreferentialOrigin': 'origin',
    _G+'/regionOfDispatch': 'origin_region',
    _G+'/grossMass': 'gross_mass', _C+'/grossMass': 'gross_mass',
    _G+'/netMass': 'net_mass',
    _G+'/supplementaryUnits': 'supplementary_units',
    _G+'/statisticalValue': 'statistical_value',
    _G+'/invoice_amount': 'invoice_item',
    _G+'/goodsItemNumber': 'system_sequence',
    _C+'/modeOfTransportAtBorder': 'transport_modes',
    _C+'/inlandModeOfTransport': 'transport_modes',
    _C+'/containerIndicator': 'container',
    _S+'/countryOfDispatch': 'country_dispatch',
    _S+'/countryOfDestination': 'country_destination',
    _S+'/countryOfTradingPartner': 'trading_country',
    _S+'/countryOfExport': 'country_export', _G+'/countryOfExport': 'country_export',
    _G+'/countryOfDestination': 'country_destination',
    _S+'/natureOfTransaction': 'transaction', _G+'/natureOfTransaction': 'transaction',
    _G+'/dateOfAcceptance': 'customs_event_date', _S+'/dateOfAcceptance': 'customs_event_date',
    'Declaration/dateAndTimeOfPresentationOfGoods': 'customs_event_date',
}
PREFIX = [
    ('Declaration/Exporter', 'exporter'),
    ('Declaration/Declarant', 'declarant'),
    ('Declaration/Representative', 'representative'),
    (_C+'/Consignee', 'consignee'), (_G+'/Consignee', 'consignee'),
    (_C+'/Carrier', 'carrier'),
    (_C+'/Consignor', 'consignor'), (_G+'/Consignor', 'consignor'),
    (_S+'/DeliveryTerms', 'delivery_terms'),
    (_C+'/DepartureTransportMeans', 'departure_vehicle'),
    (_C+'/ActiveBorderTransportMeans', 'border_vehicle'),
    (_C+'/LocationOfGoods', 'goods_location'),
    ('Declaration/CustomsOfficeOfExit', 'customs_offices'),
    ('Declaration/CustomsOfficeOfExport', 'customs_offices'),
    ('Declaration/CustomsOfficeOfPresentation', 'customs_offices'),
    (_G+'/CommodityCode', 'commodity'),
    (_G+'/Packaging', 'packages'),
    (_C+'/TransportEquipment', 'container'),
    (_G+'/Procedure', 'procedure'),
    (_G+'/AdditionalProcedure', 'procedure'),
    (_G+'/DutiesAndTaxes', 'taxes'),
    ('Declaration/Authorisation', 'authorisation'), (_G+'/Authorisation', 'authorisation'),
    (_S+'/AdditionalInformation', 'additional_information'), (_G+'/AdditionalInformation', 'additional_information'),
    (_S+'/AdditionalReference', 'additional_information'), (_G+'/AdditionalReference', 'additional_information'),
    (_C+'/TransportCharges', 'transport_payment'), (_G+'/TransportCharges', 'transport_payment'),
    (_G+'/SupportingDocument', 'document_reference'),
    (_G+'/TransportDocument', 'document_reference'),
    (_G+'/PreviousDocument', 'document_reference'),
    (_S+'/PreviousDocument', 'document_reference'),
    (_S+'/SupportingDocument', 'document_reference'),
    (_C+'/TransportDocument', 'document_reference'),
]

# Application search policies only. Exact supported profile fields are enumerated:
# a future/unknown child is not declared covered by a broad subtree wildcard.
PLANS.update({
 'specific_circumstance': _plan('specific_circumstance','Ypatingos aplinkybės',['safety'],
     ['explicit_declaration_context','confirmed_authorisation_scope','operator_decision','dated_reference'],'reviewed_source_proposal',
     ['no_default_from_AEO_label_or_document_title','official_applicability_evaluated_separately']),
 'internal_currency': _plan('internal_currency','Vidinė muitinės valiuta',[],
     ['supported_profile_currency_policy','dated_reference','operator_decision'],'reference_reviewed_proposal',
     ['not_invoice_currency','no_implicit_EUR_default','R967LT_is_evaluated_separately']),
 'deferred_payment': _plan('deferred_payment','Mokėjimo atidėjimo leidimas',['48'],
     ['confirmed_organisation_authorisations','original_deferment_authorisation','operator_decision'],'registry_reviewed_proposal',
     ['not_invoice_payment_terms','document_presence_not_permission_to_use','no_automatic_group_creation']),
 'warehouse': _plan('warehouse','Muitinės sandėlis',['49'],
     ['actual_warehouse_authorisation','previous_customs_document','confirmed_warehouse_registry','operator_decision','dated_reference'],'registry_reviewed_proposal',
     ['not_loading_or_delivery_address','physical_cold_store_not_automatically_customs_warehouse','no_automatic_group_creation']),
 'supply_chain_actor': _plan('supply_chain_actor','Papildomas tiekimo grandinės dalyvis',[],
     ['explicit_supply_chain_role','original_transport_or_commercial_document','confirmed_organisation_registry','operator_decision','dated_reference'],'reviewed_source_proposal',
     ['role_and_identifier_must_match_same_actor','EORI_format_not_registration_proof','no_automatic_group_creation']),
 'commercial_reference': _plan('commercial_reference','Komercinė siuntos nuoroda',['7'],
     ['explicit_UCR_in_client_order','explicit_UCR_in_transport_document','operator_decision'],'reviewed_source_proposal',
     ['not_internal_LRN_or_MRN','do_not_invent_from_invoice_or_order_number']),
 'routing': _plan('routing','Maršruto šalių seka',['safety'],
     ['reviewed_route','transport_document','explicit_certificate_route','carrier_email','client_email','dated_country_reference'],'reviewed_source_proposal',
     ['preserve_verified_order','known_route_not_full_itinerary_proof','do_not_invent_transit_or_overflight_countries']),
 'chemical_identifier': _plan('chemical_identifier','CUS cheminės medžiagos identifikatorius',['31'],
     ['goods_chemical_identity','manufacturer_technical_document','dated_CUS_reference','operator_classification'],'classification_review',
     ['only_for_relevant_declared_goods','trade_name_or_CN_not_CUS_proof','no_automatic_group_creation']),
 'dangerous_goods': _plan('dangerous_goods','Pavojingo krovinio UN numeris',['31'],
     ['explicit_dangerous_goods_declaration','manufacturer_safety_data_sheet','explicit_transport_UN_number','dated_reference','operator_decision'],'reviewed_source_proposal',
     ['must_belong_to_actual_declared_goods','absence_in_OCR_not_proof_of_non_dangerous_goods','not_commodity_code','no_automatic_group_creation']),
 'vehicle_goods': _plan('vehicle_goods','Deklaruojamos transporto priemonės prekės duomenys',['31'],
     ['declared_vehicle_registration_document','manufacturer_vehicle_record','invoice_vehicle_identity','operator_decision'],'reviewed_source_proposal',
     ['declared_vehicle_goods_only_not_carrier_truck','VIN_engine_and_registration_numbers_distinct','no_guess_from_brand_or_model','no_automatic_group_creation']),
 'controlled_goods': _plan('controlled_goods','Specialios kontroliuojamos prekės dokumentiniai duomenys',['31','44'],
     ['explicit_declared_goods_identity','original_goods_authorisation','manufacturer_identification_document','operator_decision','dated_reference'],'reviewed_source_proposal',
     ['actual_goods_and_authorisation_scope_must_match','serial_number_not_invoice_number','no_inferred_licence_or_permission','no_automatic_group_creation']),
})
EXACT.update({
 'Declaration/specificCircumstanceIndicator':'specific_circumstance',
 'Declaration/internalCurrencyUnit':'internal_currency',
 'Declaration/DeferredPayments/sequenceNumber':'system_sequence',
 'Declaration/DeferredPayments/deferredPayment':'deferred_payment',
 'Declaration/SupervisingCustomsOffice/referenceNumber':'customs_offices',
 _S+'/Warehouse/type':'warehouse',_S+'/Warehouse/identifier':'warehouse',
 _C+'/referenceNumberUCR':'commercial_reference',_G+'/referenceNumberUCR':'commercial_reference',
 _C+'/CountryOfRoutingOfConsignment/sequenceNumber':'system_sequence',
 _C+'/CountryOfRoutingOfConsignment/country':'routing',
 _G+'/totalDutiesAndTaxesAmount':'taxes',_G+'/cusCode':'chemical_identifier',
 _G+'/DangerousGoods/sequenceNumber':'system_sequence',_G+'/DangerousGoods/unNumber':'dangerous_goods',
 _G+'/Gun/sequenceNumber':'system_sequence',_G+'/Gun/SerialNumber/sequenceNumber':'system_sequence',
 _G+'/Gun/SerialNumber/number':'controlled_goods',
})
for _parent in (_S,_G):
 for _field in ('sequenceNumber','role','identificationNumber'):
  EXACT[_parent+'/AdditionalSupplyChainActor/'+_field]='system_sequence' if _field=='sequenceNumber' else 'supply_chain_actor'
for _field in ('brand','model','colour','yearOfProduction','vinNumber','engineNumber','powerOfEngine','capacityOfEngine','typeOfFuel','description'):
 EXACT[_G+'/Vehicle/'+_field]='vehicle_goods'
for _field in ('category','type','model','calibre','description'):
 EXACT[_G+'/Gun/'+_field]='controlled_goods'


def source_plan(path):
    """Return an isolated, JSON-safe search plan for a canonical EX1 field path."""
    normalized = normalize_path(path)
    identifier = EXACT.get(normalized)
    if normalized and not identifier:
        for prefix, candidate in PREFIX:
            if normalized == prefix or normalized.startswith(prefix+'/'):
                identifier = candidate
                break
    if identifier == 'document_reference' and normalized.endswith('/dateOfValidity'):
        identifier = 'document_validity'
    if normalized and normalized.endswith('/sequenceNumber') and identifier in {'document_reference', 'departure_vehicle', 'border_vehicle', 'container', 'packages', 'taxes', 'authorisation', 'additional_information', 'procedure'}:
        identifier = 'system_sequence'
    if identifier:
        result = deepcopy(PLANS[identifier])
        result.update(mapped=True, planning_status='mapped')
    else:
        result = _plan('unmapped', 'Šaltinių planas dar nepatvirtintas', [], [], 'no_automatic_write',
                       ['do_not_invent_source_or_value'])
        result.update(mapped=False, planning_status='todo', unknown_action='prepare_unmapped_rule_review')
    result.update(contract_version=VERSION, policy_version=POLICY_VERSION, profile_id=PROFILE, path=path if isinstance(path, str) else None,
                  normalized_path=normalized, requirement_source=REQUIREMENT_SOURCE,
                  requirement_defined=False, authority='application_source_policy')
    return result
