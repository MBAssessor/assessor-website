"""Pure projection of a reviewed shipment into the existing EX draft catalog.

No DB, source lookup, approval, or transport authority belongs to this module.
The caller verifies current ledger/source bindings before calling and saving.
"""
from copy import deepcopy
from decimal import Decimal, localcontext
from datetime import date
import re
from uuid import NAMESPACE_URL, uuid5

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.contracts import _uuid, _safe
from app.domain.document_register.goods import GoodsLine
from app.domain.document_register import shipment_math
from app.domain.document_register.reviews import _bounded
from app.domain.preparation.declaration_proposal import _set_leaf, MAPPINGS
from app.domain.preparation.source_choices import _normalize
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_editor_metadata import _reconcile_goods_metadata
from app.services.record_template import clean_tree


PROFILE = 'ex-ie515-3.10'
FIELDS = frozenset({'currency', 'total_amount', 'incoterm', 'incoterm_place',
                    'gross_weight', 'net_weight', 'package_count', 'vehicle'})
_BINDING = frozenset({'source_fingerprint', 'registry_revision', 'goods_revision',
                      'shipment_revision', 'shipment_receipt_sha256'})
_SHA = re.compile(r'[0-9a-f]{64}\Z', re.ASCII)
_MIF_AMOUNT = re.compile(r'[0-9]{1,16}(?:\.[0-9]{1,2})?\Z', re.ASCII)


def _invalid(code):
    raise packages.DeclarationAttachmentValidationError([code])


def _shape(draft_id, client_id, projection):
    if (type(draft_id) is not int or draft_id <= 0
            or type(client_id) is not int or client_id <= 0
            or type(projection) is not dict or set(projection) != {'binding', 'fields', 'lines'}):
        _invalid('shipment_proposal_shape_invalid')
    binding = projection['binding']
    if type(binding) is not dict or set(binding) != _BINDING:
        _invalid('shipment_proposal_binding_invalid')
    for key in ('source_fingerprint', 'shipment_receipt_sha256'):
        if type(binding[key]) is not str or not _SHA.fullmatch(binding[key]):
            _invalid('shipment_proposal_binding_invalid')
    for key in ('registry_revision', 'goods_revision', 'shipment_revision'):
        if type(binding[key]) is not int or binding[key] < 1:
            _invalid('shipment_proposal_binding_invalid')
    fields, lines = projection['fields'], projection['lines']
    if (type(fields) is not dict or set(fields) - FIELDS or type(lines) is not list
            or not 1 <= len(lines) <= 200):
        _invalid('shipment_proposal_selection_invalid')
    for name, choice in fields.items():
        if (type(choice) is not dict
                or set(choice) != {'value', 'logical_document_id', 'page', 'reason'}
                or type(choice['page']) is not int or not 1 <= choice['page'] <= 20
                or type(choice['reason']) is not str or not 3 <= len(choice['reason'].strip()) <= 1000):
            _invalid('shipment_proposal_field_invalid')
        try:
            _uuid(choice['logical_document_id']); _safe(choice['reason'])
            with localcontext() as ctx:
                ctx.prec = 80
                normalized = _normalize(name, choice['value'])
            if type(normalized) is str:
                _safe(normalized)
        except (ValueError, TypeError, ArithmeticError):
            _invalid('shipment_proposal_field_invalid')
        if type(choice['value']) is not type(normalized) or choice['value'] != normalized:
            _invalid('shipment_proposal_field_not_normalized')
    if 'incoterm_place' in fields:
        if 'incoterm' not in fields:
            _invalid('shipment_proposal_incoterm_required')
        if len(fields['incoterm_place']['value']) > 35:
            _invalid('shipment_proposal_location_too_long')
    try:
        clean = [GoodsLine.model_validate(item).model_dump(mode='json') for item in lines]
        _bounded(projection)
    except (ValueError, TypeError, OverflowError, RecursionError):
        _invalid('shipment_proposal_lines_invalid')
    if (len({row['line_id'] for row in clean}) != len(clean)
            or len({row['currency'] for row in clean}) != 1):
        _invalid('shipment_proposal_unique_lines_single_currency_required')
    with localcontext() as ctx:
        ctx.prec = 80
        total = sum((Decimal(row['line_amount']) for row in clean), Decimal(0))
        if 'currency' in fields and fields['currency']['value'] != clean[0]['currency']:
            _invalid('shipment_proposal_currency_mismatch')
        if 'total_amount' in fields and Decimal(fields['total_amount']['value']) != total:
            _invalid('shipment_proposal_total_mismatch')
        if 'net_weight' in fields and 'gross_weight' in fields:
            if Decimal(fields['net_weight']['value']) > Decimal(fields['gross_weight']['value']):
                _invalid('shipment_proposal_mass_mismatch')
        if all(row['net_weight'] is not None for row in clean):
            net = sum((Decimal(row['net_weight']) for row in clean), Decimal(0))
            if 'net_weight' in fields and net != Decimal(fields['net_weight']['value']):
                _invalid('shipment_proposal_net_weight_mismatch')
            if 'gross_weight' in fields and net > Decimal(fields['gross_weight']['value']):
                _invalid('shipment_proposal_mass_mismatch')
    return deepcopy(binding), deepcopy(fields), clean


def _unit_requirements(requirements, lines):
    """Validate caller-verified, dated reference evidence, never client conditions.

    This pure builder cannot authenticate a reference source. Only the in-session
    adapter may supply these entries after reading its own official snapshot.
    Unknown/missing reference data never authorize a supplementary quantity.
    """
    if requirements is None:
        return {}
    ids = {row['line_id'] for row in lines}
    if type(requirements) is not dict or set(requirements) - ids:
        _invalid('shipment_unit_reference_invalid')
    for identity, requirement in requirements.items():
        if (type(requirement) is not dict
                or set(requirement) != {'state', 'code', 'date', 'unit', 'source'}
                or type(requirement['state']) is not str
                or requirement['state'] not in {'required', 'optional', 'prohibited', 'unknown'}
                or type(requirement['code']) is not str
                or not re.fullmatch(r'[0-9]{8}(?:[0-9]{2})?', requirement['code'])
                or type(requirement['date']) is not str
                or type(requirement['source']) is not str
                or not 1 <= len(requirement['source']) <= 1000
                or (requirement['unit'] is not None and (type(requirement['unit']) is not str
                    or not 1 <= len(requirement['unit']) <= 128))):
            _invalid('shipment_unit_reference_invalid')
        try:
            if date.fromisoformat(requirement['date']).isoformat() != requirement['date']:
                raise ValueError
            _safe(requirement['source'])
            if requirement['unit'] is not None:
                _safe(requirement['unit'])
        except (ValueError, TypeError):
            _invalid('shipment_unit_reference_invalid')
    return deepcopy(requirements)


def _item_fields(item, item_spec, row, base_path, package_owners, layered_packages, requirements, condition_report=None):
    """Map only actual EX catalog fields; preserve unsupported source semantics."""
    mapped, unmapped, blockers = [], [], set()
    def put(field, path, value):
        _set_leaf(item, item_spec, path, value)
        mapped.append({'field': field, 'path': base_path + '/' + '/'.join(path), 'value': str(value)})
    put('description', ('descriptionOfGoods',), row['description'])
    for field, target in (('net_weight', 'netMass'), ('gross_weight', 'grossMass'),
                          ('origin', 'countryOfOrigin')):
        if row.get(field) is not None:
            put(field, (target,), row[field])
    code = row.get('hs_code')
    if code is not None:
        put('hs_code', ('CommodityCode', 'harmonisedSystemSubheadingCode'), code[:6])
        if len(code) >= 8:
            put('hs_code', ('CommodityCode', 'combinedNomenclatureCode'), code[6:8])
        else:
            unmapped.append('hs_code')
            blockers.add('shipment_combined_nomenclature_missing')
        if len(code) == 10 and code[8:] != '00':
            # A two-digit TARIC suffix is not the catalog's four-character
            # additional TARIC code. Never truncate or invent an XML element.
            unmapped.append('hs_code')
            blockers.add('shipment_taric_suffix_not_representable')
    requirement = requirements.get(row['line_id'])
    code_matches = (requirement is not None and code is not None and len(code) >= 8
                    and requirement['code'][:8] == code[:8]
                    and (len(code) != 10 or len(requirement['code']) != 10
                         or code == requirement['code']))
    if requirement is None or requirement['state'] == 'unknown' or not code_matches:
        blockers.add('shipment_supplementary_reference_unknown')
    quantity, unit = row.get('quantity'), row.get('unit')
    mapped_quantity = False
    if (code_matches and requirement['state'] in {'required', 'optional'}
            and requirement['unit'] is not None and unit == requirement['unit']
            and quantity is not None and Decimal(quantity) > 0):
        put('quantity', ('supplementaryUnits',), quantity)
        mapped[-1]['source_unit'] = unit
        mapped[-1]['unit_reference'] = deepcopy(requirement)
        mapped_quantity = True
    elif code_matches and requirement['state'] == 'required':
        blockers.add('shipment_supplementary_quantity_or_unit_requires_review')
    for field in ('quantity', 'unit'):
        if row.get(field) is not None and not mapped_quantity:
            unmapped.append(field)
    packages_ = row.get('packages')
    if packages_:
        safe_packages = []
        for package in packages_:
            if (len(package_owners[package['package_id']]) != 1
                    or package['package_id'] in layered_packages
                    or not re.fullmatch(r'[A-Z0-9]{2}', package['type_code'])
                    or package['count'] > 99999999):
                if 'packages' not in unmapped:
                    unmapped.append('packages')
                blockers.add('shipment_package_allocation_or_code_requires_review')
            else:
                safe_packages.append(package)
        if len(safe_packages) > 99:
            _invalid('shipment_proposal_packaging_limit')
        if safe_packages:
            packaging_spec = next(n for n in item_spec['children'] if n['tag'] == 'Packaging')
            position = next(i for i, n in enumerate(item['children']) if n['tag'] == 'Packaging')
            item['children'] = [n for n in item['children'] if n['tag'] != 'Packaging']
            for order, package in enumerate(safe_packages, 1):
                packaging = blank(packaging_spec)
                values = [('sequenceNumber', str(order)), ('typeOfPackages', package['type_code']),
                          ('numberOfPackages', str(package['count']))]
                if package.get('marks') is not None:
                    values.append(('shippingMarks', package['marks']))
                for tag, value in values:
                    _set_leaf(packaging, packaging_spec, (tag,), value)
                    mapped.append({'field': 'packages', 'package_id': package['package_id'],
                        'path': base_path + f'/Packaging[{order}]/' + tag, 'value': value})
                item['children'].insert(position + order - 1, packaging)
            blockers.add('shipment_package_code_reference_requires_review')
    condition_report=condition_report or {'fields':{},'unmapped_keys':list((row.get('conditions') or {}).keys())}
    from app.domain.document_register.reviewed_conditions import ITEM_PATHS
    for key,decision in condition_report['fields'].items():
        put('conditions',ITEM_PATHS[key],decision['value'])
        mapped[-1].update(source_condition_key=key,condition_source=deepcopy(decision['source']))
    if row.get('conditions') is not None and condition_report['unmapped_keys']:
        unmapped.append('conditions')
    return mapped, sorted(set(unmapped)), blockers


def _group_lines(lines, reviewed_groups, requirements):
    """Derive items only from explicit source-authenticated, complete groups.

    Original rows are never replaced in the worksheet. Derived citations are
    described by source IDs and formulas, never one member's raw OCR excerpt.
    """
    if reviewed_groups is None or reviewed_groups == []:
        return lines, requirements, {}, []
    try:
        if type(reviewed_groups) is not list:
            raise ValueError('groups_list_invalid')
        rows = []
        for line in lines:
            row = {key: deepcopy(value) for key, value in line.items()
                   if key in shipment_math._REQUIRED | shipment_math._OPTIONAL}
            row['invoice_id'] = line['logical_document_id']
            row['source'] = {'line_id': line['line_id'], 'logical_document_id': line['logical_document_id']}
            rows.append(row)
        report = shipment_math.calculate_shipment(rows, [], reviewed_groups)
    except (ValueError, TypeError, KeyError, OverflowError):
        _invalid('shipment_proposal_reviewed_groups_invalid')
    by_id = {line['line_id']: line for line in lines}
    grouped, member_group, provenance, grouped_requirements = {}, {}, {}, {}
    for group in report['groups']:
        ids = sorted(group['line_ids'])
        identity = str(uuid5(NAMESPACE_URL, 'web-assessor:document-register-group:'
                            + group['group_id'] + ':' + ','.join(ids)))
        if identity in by_id or identity in grouped:
            _invalid('shipment_proposal_group_identity_conflict')
        members = [by_id[line_id] for line_id in group['line_ids']]
        description = '; '.join(dict.fromkeys(line['description'] for line in members))
        if len(description) > 2000:
            _invalid('shipment_proposal_group_description_too_long')
        derived = deepcopy(members[0])
        derived.update(line_id=identity, description=description, quantity=group['quantity_sum'],
                       unit_price=None, line_amount=group['line_amount_sum'],
                       field_provenance={}, manual_reason=group['reason'])
        for field in ('net_weight', 'gross_weight'):
            value = group['mass_summary'][field + '_kg']
            if value is None:
                derived.pop(field, None)
            else:
                derived[field] = value
        derived['mass_unit'] = ('kg' if any(derived.get(field) is not None
                                          for field in ('net_weight', 'gross_weight')) else None)
        if all(line.get('packages') is not None for line in members):
            packages_by_id = {package['package_id']: deepcopy(package)
                              for line in members for package in line['packages']}
            derived['packages'] = [packages_by_id[key] for key in sorted(packages_by_id)]
        else:
            derived.pop('packages', None)
        try:
            derived = GoodsLine.model_validate(derived).model_dump(mode='json')
        except (ValueError, TypeError):
            _invalid('shipment_proposal_group_derived_value_invalid')
        grouped[identity] = derived
        for line_id in group['line_ids']:
            member_group[line_id] = identity
        provenance[identity] = {'group_id': group['group_id'], 'source_line_ids': list(group['line_ids']),
            'source_invoice_ids': sorted({line['logical_document_id'] for line in members}),
            'reason': group['reason'], 'reviewed_conditions': True,
            'derivation': {'description': 'distinct_source_descriptions_joined',
                'line_amount': 'sum_source_line_amounts', 'quantity': 'sum_if_all_known',
                'net_weight': 'sum_if_all_known', 'gross_weight': 'sum_if_all_known',
                'packages': 'physical_id_dedup_if_all_known'},
            'calculation': deepcopy(group)}
        refs = [requirements.get(line_id) for line_id in group['line_ids']]
        if refs[0] is not None and all(ref == refs[0] for ref in refs):
            grouped_requirements[identity] = deepcopy(refs[0])
    result, emitted = [], set()
    for line in lines:
        identity = member_group.get(line['line_id'])
        if identity is None:
            result.append(line)
            if line['line_id'] in requirements:
                grouped_requirements[line['line_id']] = deepcopy(requirements[line['line_id']])
        elif identity not in emitted:
            result.append(grouped[identity]); emitted.add(identity)
    return result, grouped_requirements, provenance, deepcopy(report['groups'])


def build_proposal(*, draft_id, client_id, projection, unit_requirements=None, reviewed_groups=None):
    """Build a deterministic, incomplete EX draft from reviewed same-currency lines.

    An input projection is not proof of current source ownership: the parent
    adapter must validate source, ledger receipt, and selection before and after.
    """
    binding, fields, lines = _shape(draft_id, client_id, projection)
    requirements = _unit_requirements(unit_requirements, lines)
    original_lines, original_requirements = deepcopy(lines), deepcopy(requirements)
    lines, requirements, group_sources, group_calculations = _group_lines(lines, reviewed_groups, requirements)
    package_owners, package_definitions, layered_packages = {}, {}, set()
    for row in lines:
        for package in row.get('packages') or []:
            identity = package['package_id']
            if identity in package_definitions and package_definitions[identity] != package:
                _invalid('shipment_proposal_package_definition_conflict')
            package_definitions[identity] = package
            package_owners.setdefault(identity, set()).add(row['line_id'])
            if package.get('parent_package_id') is not None:
                layered_packages.update((identity, package['parent_package_id']))
    spec = profile(PROFILE)
    tree = blank(spec['tree'])
    from app.domain.document_register import reviewed_conditions
    condition_report=reviewed_conditions.prepare(lines,binding,reviewed_conditions.reference() if any(row.get('conditions') for row in lines) else None)
    for decision in condition_report['scope_fields']:
        _set_leaf(tree,spec['tree'],('additionalDeclarationType',),decision['value'])
    from app.domain.document_register.ex1_collection_catalog import project_fields
    shipment = next(n for n in tree['children'] if n['tag'] == 'GoodsShipment')
    shipment_spec = next(n for n in spec['tree']['children'] if n['tag'] == 'GoodsShipment')
    item_spec = next(n for n in shipment_spec['children'] if n['tag'] == 'GoodsItem')
    existing = [n for n in shipment['children'] if n['tag'] == 'GoodsItem']
    if len(existing) != 1:
        _invalid('shipment_proposal_catalog_goods_invalid')
    position = shipment['children'].index(existing[0])
    shipment['children'] = [n for n in shipment['children'] if n['tag'] != 'GoodsItem']
    identities, invoices, register_goods = [], [], []
    blockers = {'proposal_requires_complete_form_review', 'business_rule_coverage_incomplete'}
    for order, row in enumerate(lines, 1):
        item = blank(item_spec)
        _set_leaf(item, item_spec, ('goodsItemNumber',), str(order))
        base_path = f'Declaration/GoodsShipment[1]/GoodsItem[{order}]'
        mapped, unmapped, row_blockers = _item_fields(
            item, item_spec, row, base_path, package_owners, layered_packages, requirements, condition_report['items'].get(row['line_id']))
        blockers.update(row_blockers)
        group_source = group_sources.get(row['line_id'])
        if group_source:
            calculation = group_source['calculation']
            if not calculation['package_summary']['complete']:
                blockers.add('shipment_group_package_allocation_incomplete')
            if any(calculation['mass_summary'][field + '_missing_line_ids']
                   for field in ('net_weight', 'gross_weight')):
                blockers.add('shipment_group_mass_incomplete')
        shipment['children'].insert(position + order - 1, item)
        identities.append({'goods_id': row['line_id'], 'path': base_path})
        if _MIF_AMOUNT.fullmatch(row['line_amount']):
            invoices.append({'goods_id': row['line_id'], 'invoice_amount_text': row['line_amount']})
        else:
            blockers.add('mif_invoice_amount_precision_requires_review')
        if unmapped:
            blockers.add('shipment_goods_worksheet_fields_unmapped')
        register_goods.append({'line_id': row['line_id'],
                               'logical_document_id': None if group_source else row['logical_document_id'],
                               'goods_id': row['line_id'], 'path': base_path,
                               'applied_fields': mapped, 'unmapped_fields': unmapped,
                               'field_provenance': deepcopy(row['field_provenance']),
                               'manual_reason': row['manual_reason']})
        if group_source:
            register_goods[-1].update(deepcopy(group_source))
    # Evaluate common choices only after the reviewed goods/procedures exist.
    tree,applied_fields,collection_transfer=project_fields(spec,tree,fields,inspect_fn=inspect,binding=binding)
    tree = clean_tree(tree)
    metadata = _reconcile_goods_metadata(tree, identities=identities, invoices=invoices)
    unmapped_fields = sorted(set(fields) - set(MAPPINGS))
    if unmapped_fields:
        blockers.add('shipment_common_worksheet_fields_unmapped')
    proposal = {'contract_version': 1, 'kind': 'canonical_export_draft_proposal',
                'source_kind': 'document_register_shipment', 'profile_id': PROFILE,
                'draft_id': draft_id, 'client_id': client_id, 'binding': binding,
                'catalog_sha256': packages._digest(spec), 'declaration': tree,
                'initial_goods_identity': metadata['goods_identity_v1'],
                'initial_mif_invoice': metadata['mif_item_invoice_v1'],
                'unit_requirements': requirements,
                'worksheet': {'fields': deepcopy(fields), 'lines': original_lines,
                              'unmapped_fields': unmapped_fields},
                'collection_transfer':collection_transfer,
                'applied_fields': applied_fields, 'register_goods': register_goods,
                'inspection': inspect(PROFILE, tree), 'blockers': sorted(blockers),
                'record_created': False, 'ready_for_submission': False, 'handoff_available': False}
    if any(row.get('conditions') is not None for row in lines):
        proposal['reviewed_conditions']=deepcopy(condition_report)
    if group_sources:
        proposal['worksheet']['reviewed_groups'] = deepcopy(reviewed_groups)
        proposal['worksheet']['source_unit_requirements'] = original_requirements
        proposal['group_calculations'] = group_calculations
    proposal['proposal_fingerprint'] = packages._digest(proposal)
    return proposal
