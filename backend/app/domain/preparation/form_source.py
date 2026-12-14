"""Verify a saved EX form against a freshly rebuilt, reviewed preparation proposal.

This is a provenance description, not a declaration approval or submission decision.
The caller supplies the saved declaration under its existing Records transaction.
"""
from copy import deepcopy
import re

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.contracts import PreparationFormSourceIn
from app.domain.preparation.declaration_proposal import MAPPINGS, build_declaration_proposal_in_session
from app.services.record_template import clean_tree


def _saved_leaf(tree, path):
    """Follow one exact mapping; repeating any component makes attribution unsafe."""
    node = tree
    for tag in path:
        matches = [child for child in node["children"] if child["tag"] == tag]
        if len(matches) > 1:
            raise packages.DeclarationAttachmentValidationError(["preparation_form_source_path_ambiguous"])
        if not matches:
            return None
        node = matches[0]
    if node["children"]:
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_leaf_invalid"])
    return node["text"]


def _saved_goods_items(tree):
    shipment = [child for child in tree["children"] if child["tag"] == "GoodsShipment"]
    if len(shipment) > 1:
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_path_ambiguous"])
    return [child for child in shipment[0]["children"] if child["tag"] == "GoodsItem"] if shipment else []


def _goods_provenance(saved, proposed):
    items = _saved_goods_items(saved)
    original_descriptions = [item["description"] for item in proposed]
    saved_descriptions = [_saved_leaf(item, ("descriptionOfGoods",)) for item in items]
    # Numbered list identity is essential: do not silently bind a source row
    # to a different saved item after a reorder or renumbering.
    ambiguous = len(items) != len(proposed) or any(_saved_leaf(item, ("goodsItemNumber",)) != str(index)
                    for index, item in enumerate(items, 1))
    ambiguous |= any(value in original_descriptions and value != original_descriptions[index]
                     for index, value in enumerate(saved_descriptions[:len(proposed)]) if value)
    applied = []
    for index, source in enumerate(proposed):
        item = items[index] if index < len(items) else None
        number = _saved_leaf(item, ("goodsItemNumber",)) if item else None
        description = saved_descriptions[index] if item else None
        state = ("unresolved" if ambiguous else "removed" if not description or not description.strip()
                 else "preserved" if description == source["description"] else "manual_override")
        applied.append({**deepcopy(source), "saved_description": description,
                        "saved_goods_item_number": number, "saved_value": description,
                        "state": state,
                        "number_state": "preserved" if number == source["goods_item_number"] else
                                        "removed" if number is None else "manual_override",
                        **({"attribution_issue": "goods_item_order_or_number_ambiguous"} if ambiguous else {})})
    return applied


def _at_saved_path(tree, path):
    """Read a catalog path, allowing only explicit indexed repeating nodes."""
    parts = path.split('/') if isinstance(path, str) else []
    if not parts or parts[0] != 'Declaration':
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_path_invalid'])
    node = tree
    for part in parts[1:]:
        match = re.fullmatch(r'([A-Za-z][A-Za-z0-9_]*)(?:\[([1-9][0-9]*)\])?', part)
        if not match:
            raise packages.DeclarationAttachmentValidationError(['preparation_form_source_path_invalid'])
        tag, number = match.groups()
        children = [child for child in node['children'] if child['tag'] == tag]
        if number is None:
            if len(children) > 1:
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_path_ambiguous'])
            if not children:
                return None
            node = children[0]
        else:
            index = int(number) - 1
            if index >= len(children):
                return None
            node = children[index]
    if node['children']:
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_leaf_invalid'])
    return node['text']


def _value_state(expected, actual):
    return 'removed' if actual is None or not actual.strip() else (
        'preserved' if actual == expected else 'manual_override')


def _shipment_editor_provenance(saved, proposal, editor_metadata):
    """Attribute only actually supplied, validated goods IDs and MIF values.

    A tree alone cannot prove an editor-only goods identity or invoice amount.
    Missing metadata stays explicitly unverified instead of inheriting the
    proposed metadata as if it had been saved.
    """
    from app.services.ex_editor_metadata import reconcile_ex_metadata
    from fastapi import HTTPException

    supplied = editor_metadata is not None
    actual_ids, actual_invoices = {}, {}
    if supplied:
        if not isinstance(editor_metadata, dict):
            raise packages.DeclarationAttachmentValidationError(['preparation_form_source_editor_metadata_invalid'])
        try:
            verified = reconcile_ex_metadata(saved,
                editor_metadata.get('goods_identity_v1', []),
                editor_metadata.get('mif_item_invoice_v1', []))
        except (HTTPException, ValueError, TypeError, KeyError) as exc:
            raise packages.DeclarationAttachmentValidationError(['preparation_form_source_editor_metadata_invalid']) from exc
        actual_ids = {row['goods_id']: row['path'] for row in verified.get('goods_identity_v1', [])}
        actual_invoices = {row['goods_id']: row['invoice_amount_text']
                           for row in verified.get('mif_item_invoice_v1', [])}

    sources = []
    for item in proposal.get('register_goods', []):
        identity = item['goods_id']
        actual_path = actual_ids.get(identity) if supplied else None
        fields = []
        for field in item['applied_fields']:
            # Every mapped leaf must remain below its original goods identity.
            if not field['path'].startswith(item['path'] + '/'):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_path_invalid'])
            path = actual_path + field['path'][len(item['path']):] if actual_path else field['path']
            value = _at_saved_path(saved, path) if actual_path or not supplied else None
            state = _value_state(field['value'], value) if supplied else 'unresolved'
            fields.append({**deepcopy(field), 'saved_path': path if actual_path else None,
                           'saved_value': value, 'state': state})
        sources.append({**deepcopy(item), 'saved_path': actual_path,
                        'identity_state': ('preserved' if actual_path else 'removed') if supplied else 'unverified',
                        'saved_fields': fields})

    invoices = []
    for item in proposal.get('initial_mif_invoice', []):
        identity, expected = item['goods_id'], item['invoice_amount_text']
        actual = actual_invoices.get(identity)
        invoices.append({'goods_id': identity, 'value': expected, 'saved_value': actual,
                         'state': _value_state(expected, actual) if supplied else 'unverified'})
    return {'register_goods': sources, 'mif_item_invoice': invoices,
            'editor_metadata_checked': supplied,
            'provenance_scope': 'user_reviewed_sources_not_independent_verification'}


def _validate_shipment_form_source(db, actor_user_id, client_id, profile_id, declaration,
                                   reference, editor_metadata):
    from app.domain.document_register.shipment import ShipmentFormSourceIn, build_proposal_in_session
    from app.services.customs_forms import profile

    try:
        request = ShipmentFormSourceIn.model_validate(reference)
    except (TypeError, ValueError) as exc:
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_reference_invalid']) from exc
    if profile_id != 'ex-ie515-3.10':
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_profile_mismatch'])
    try:
        saved = clean_tree(declaration)
    except (TypeError, ValueError, KeyError, RecursionError) as exc:
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_declaration_invalid']) from exc
    if saved != declaration:
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_declaration_invalid'])
    db.expire_all()
    proposal = build_proposal_in_session(db, request.draft_id, actor_user_id,
                                          expected_revision=request.expected_shipment_revision)
    if proposal['client_id'] != client_id:
        raise packages.DeclarationAttachmentAccessError('preparation_form_source_client_mismatch')
    if proposal['profile_id'] != profile_id:
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_profile_mismatch'])
    binding = proposal['binding']
    if (binding['shipment_revision'] != request.expected_shipment_revision
            or binding['shipment_receipt_sha256'] != request.expected_shipment_receipt_sha256
            or binding['source_fingerprint'] != request.expected_source_fingerprint
            or proposal['evidence_fingerprint'] != request.expected_source_fingerprint
            or proposal['proposal_fingerprint'] != request.expected_proposal_fingerprint
            or proposal['catalog_sha256'] != packages._digest(profile(profile_id))):
        raise packages.DeclarationAttachmentConflictError('preparation_form_source_proposal_changed')
    if proposal.get('ready_for_submission') is not False or proposal.get('handoff_available') is not False:
        raise packages.DeclarationAttachmentValidationError(['preparation_form_source_authority_invalid'])
    applied = []
    for item in proposal['applied_fields']:
        field = item['field']
        if field not in MAPPINGS or item['path'] != 'Declaration/' + '/'.join(MAPPINGS[field]):
            raise packages.DeclarationAttachmentValidationError(['preparation_form_source_path_invalid'])
        value = _saved_leaf(saved, MAPPINGS[field])
        applied.append({**deepcopy(item), 'saved_value': value, 'state': _value_state(item['value'], value)})
    metadata = _shipment_editor_provenance(saved, proposal, editor_metadata)
    if proposal.get('reviewed_conditions'):
        conditions=deepcopy(proposal['reviewed_conditions']);checked=[]
        for field in conditions.get('scope_fields',[]):
            if (conditions.get('ready_for_submission') is not False or conditions.get('automatic_save') is not False
                    or field.get('field')!='additional_declaration_type'
                    or field.get('path')!='Declaration/additionalDeclarationType'
                    or (field.get('source') or {}).get('kind')!='reviewed_goods_conditions'):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_condition_path_invalid'])
            actual=_saved_leaf(saved,('additionalDeclarationType',))
            checked.append({**field,'saved_value':actual,'state':_value_state(field['value'],actual)})
        metadata['reviewed_conditions']={**conditions,'scope_fields':checked}
    if proposal.get('shipment_countries'):
        from app.domain.document_register.shipment_countries import PATHS as COUNTRY_PATHS
        report=proposal['shipment_countries'];checked=[]
        for item in report.get('fields',[]):
            path=COUNTRY_PATHS.get(item.get('field'))
            if (report.get('status')!='proposed' or report.get('ready_for_submission') is not False
                    or report.get('automatic_save') is not False or path is None
                    or item.get('path')!='Declaration/'+'/'.join(path)):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_country_path_invalid'])
            actual=_saved_leaf(saved,path)
            checked.append({**deepcopy(item),'saved_value':actual,'state':_value_state(item['value'],actual)})
        metadata['shipment_countries']={**deepcopy(report),'fields':checked}
    if proposal.get('location_binding'):
        from app.domain.document_register import location_rules
        allowed={target:{'Declaration/'+'/'.join(path):path} for target,path in location_rules.OFFICE_PATHS.items()}
        allowed['goods_location']={'Declaration/'+'/'.join(('GoodsShipment','Consignment','LocationOfGoods',*path)):('GoodsShipment','Consignment','LocationOfGoods',*path) for path in location_rules.GOODS_PATHS.values()}
        checked=[]
        for item in proposal['location_fields']:
            path=allowed.get(item['field'],{}).get(item['path'])
            if path is None:raise packages.DeclarationAttachmentValidationError(['preparation_form_source_location_path_invalid'])
            value=_saved_leaf(saved,path)
            checked.append({**deepcopy(item),'saved_value':value,'state':_value_state(item['value'],value)})
        metadata['customs_locations']={'binding':deepcopy(proposal['location_binding']),'fields':checked}
    if proposal.get('invoice_parties'):
        from app.domain.document_register.invoice_parties import FIELD_PATHS
        report=deepcopy(proposal['invoice_parties']);checked=[]
        for item in report.get('fields',[]):
            path=FIELD_PATHS.get(item.get('field'))
            if (report.get('ready_for_submission') is not False or report.get('automatic_save') is not False
                    or path is None or item.get('path')!='Declaration/'+'/'.join(path)):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_invoice_party_path_invalid'])
            actual=_saved_leaf(saved,path)
            checked.append({**deepcopy(item),'saved_value':actual,'state':_value_state(item['value'],actual)})
        report['fields']=checked
        expected=(report.get('exporter') or {}).get('party_snapshot')
        if any(i.get('field')=='exporter_eori' for i in checked) and expected:
            actual_node=next((n for n in saved.get('children',[]) if n['tag']=='Exporter'),{})
            report['exporter_snapshot_state']='preserved' if actual_node.get('registry_snapshot')==expected else 'changed_or_missing'
        metadata['invoice_parties']=report
    if proposal.get('transport_modes'):
        from app.domain.document_register.transport_modes import PATHS
        transport=proposal['transport_modes']; checked=[]
        for item in transport.get('fields',[]):
            path=PATHS.get(item.get('field'))
            if transport.get('status')!='proposed' or path is None or item.get('path')!='Declaration/'+'/'.join(path):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_transport_path_invalid'])
            value=_saved_leaf(saved,path)
            checked.append({**deepcopy(item),'saved_value':value,'state':_value_state(item['value'],value)})
        metadata['transport_modes']={**deepcopy(transport),'fields':checked}
    if proposal.get('collection_report'):
        collection=proposal['collection_report']
        metadata['collection_rules']={'catalog_sha256':collection['catalog_sha256'],'source_verified':collection['source_verified'],'task_count_at_proposal':collection['task_count'],'transfer':deepcopy(proposal.get('collection_transfer',{})),'ready_for_submission':False}
        # Re-evaluate against the actual target too: an incomplete new-proposal
        # skeleton must not discard the target's already reviewed EX/A context.
        from app.domain.document_register.ex1_collection_catalog import project_fields
        from app.services.customs_forms import profile as form_profile,inspect as form_inspect
        _,target_fields,target_report=project_fields(form_profile(profile_id),saved,
            proposal['worksheet']['fields'],inspect_fn=form_inspect,binding=binding)
        metadata['collection_rules']['current_target_transfer']={**target_report,'fields':[
            {**deepcopy(field),'saved_value':_saved_leaf(saved,MAPPINGS[field['field']]),
             'state':_value_state(field['value'],_saved_leaf(saved,MAPPINGS[field['field']]))}
            for field in target_fields]}
    if proposal.get('transport_vehicle'):
        from app.domain.document_register.transport_modes import VEHICLE_PATHS
        transport=proposal['transport_vehicle'];checked=[]
        for item in transport.get('fields',[]):
            path=VEHICLE_PATHS.get(item.get('field'))
            if transport.get('status')!='proposed' or path is None or item.get('path')!='Declaration/'+'/'.join(path):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_vehicle_path_invalid'])
            actual=_saved_leaf(saved,path)
            checked.append({**deepcopy(item),'saved_value':actual,'state':_value_state(item['value'],actual)})
        metadata['transport_vehicle']={**deepcopy(transport),'fields':checked}
    if proposal.get('document_references'):
        import re
        from app.domain.document_register.reference_binding import bind_report
        report=bind_report(proposal['document_references'],saved);checked=[]
        for item in report.get('fields',[]):
            path=item.get('path','')
            if (report.get('status')!='proposed' or not re.fullmatch(r'Declaration/GoodsShipment\[1\]/(?:SupportingDocument\[[1-9][0-9]?\]|Consignment\[1\]/TransportDocument\[[1-9][0-9]?\])/(?:sequenceNumber|referenceNumber|type)',path)):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_document_reference_path_invalid'])
            node=saved
            for segment in path.split('/')[1:]:
                tag,_,index=segment.partition('[');position=int(index.rstrip(']')) if index else 1
                matches=[n for n in node.get('children',[]) if n.get('tag')==tag]
                node=matches[position-1] if len(matches)>=position else {}
            actual=node.get('text') if item['reference_binding_state']=='matched' else None
            checked.append({**item,'saved_value':actual,'state':_value_state(item['value'],actual)})
        metadata['document_references']={**report,'fields':checked}
        dates=[]
        from app.schemas.paper_data import DocumentReferenceDate
        for item in report.get('local_dates',[]):
            path=item.get('path','')
            if not re.fullmatch(r'Declaration/GoodsShipment\[1\]/(?:SupportingDocument\[[1-9][0-9]?\]|Consignment\[1\]/TransportDocument\[[1-9][0-9]?\]|GoodsItem\[[1-9][0-9]*\]/SupportingDocument\[[1-9][0-9]?\])',path):
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_document_date_path_invalid'])
            expected=DocumentReferenceDate.model_validate(item['value']).model_dump()
            node=saved
            for segment in path.split('/')[1:]:
                tag,_,index=segment.partition('[');position=int(index.rstrip(']')) if index else 1
                matches=[n for n in node.get('children',[]) if n.get('tag')==tag]
                node=matches[position-1] if len(matches)>=position else {}
            actual=node.get('paper_data',{}).get('document_reference_date') if item['reference_binding_state']=='matched' else None
            same=actual==expected
            dates.append({**deepcopy(item),'saved_value':actual,'state':'preserved' if same else 'changed' if actual is not None else 'missing'})
        metadata['document_references']['local_dates']=dates
    if proposal.get('production_region'):
        report=deepcopy(proposal['production_region']);checked=[]
        for item in report.get('fields',[]):
            if (report.get('status')!='proposed' or item.get('field')!='origin_region'
                or item.get('path')!='Declaration/GoodsShipment/GoodsItem/regionOfDispatch'):
                raise packages.DeclarationAttachmentValidationError(['preparation_production_region_path_invalid'])
            actual=_saved_leaf(saved,('GoodsShipment','GoodsItem','regionOfDispatch'))
            checked.append({**item,'saved_value':actual,'state':_value_state(item['value'],actual)})
        metadata['production_region']={**report,'fields':checked}
    if proposal.get('staff_defaults'):
        report=deepcopy(proposal['staff_defaults']);checked=[]
        for item in report.get('fields',[]):
            if (report.get('status')!='proposed' or item.get('field')!='additional_declaration_type'
                or item.get('path')!='Declaration/additionalDeclarationType'
                or item.get('source',{}).get('kind')!='staff_declaration_preferences'):
                raise packages.DeclarationAttachmentValidationError(['preparation_staff_default_path_invalid'])
            actual=_saved_leaf(saved,('additionalDeclarationType',))
            checked.append({**item,'saved_value':actual,'state':_value_state(item['value'],actual)})
        metadata['staff_defaults']={**report,'fields':checked}
    if proposal.get('security_policy'):
        security=deepcopy(proposal['security_policy']);checked=[]
        for item in security.get('fields',[]):
            if security.get('status')!='proposed' or item!={'field':'security','path':'Declaration/security','value':'2'}:
                raise packages.DeclarationAttachmentValidationError(['preparation_form_source_security_path_invalid'])
            actual=_saved_leaf(saved,('security',))
            checked.append({**item,'saved_value':actual,'state':_value_state(item['value'],actual)})
        metadata['security_policy']={**security,'fields':checked}
    return {'contract_version': '1', 'kind': 'preparation_form_source',
            'snapshot_scope': 'initial_save_only', 'source_kind': 'document_register_shipment',
            'draft_id': proposal['draft_id'], 'client_id': proposal['client_id'], 'profile_id': profile_id,
            'evidence_fingerprint': proposal['evidence_fingerprint'],
            'proposal_fingerprint': proposal['proposal_fingerprint'], 'catalog_sha256': proposal['catalog_sha256'],
            'saved_declaration_sha256': packages._digest(saved),
            'scope_reviewed_by': proposal['scope_reviewed_by'], 'applied_fields': applied,
            'document_register_shipment': {'binding': deepcopy(binding), **metadata}}


def validate_form_source(db, actor_user_id, client_id, profile_id, declaration, reference,
                         editor_metadata=None):
    """Return deterministic field provenance without changing DB or files.

    The caller passes the authoritative client ID and reruns this validation
    before committing the initial Records version. A refreshed ORM identity map
    lets the proposal see preceding raw SQL writes in the same transaction.
    """
    if isinstance(reference, dict) and reference.get('source_kind') == 'document_register_shipment':
        return _validate_shipment_form_source(db, actor_user_id, client_id, profile_id,
                                             declaration, reference, editor_metadata)
    try:
        request = PreparationFormSourceIn.model_validate(reference)
    except (TypeError, ValueError) as exc:
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_reference_invalid"]) from exc
    if profile_id != "ex-ie515-3.10":
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_profile_mismatch"])
    try:
        saved = clean_tree(declaration)
    except (TypeError, ValueError, KeyError, RecursionError) as exc:
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_declaration_invalid"]) from exc
    if saved != declaration:
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_declaration_invalid"])

    db.expire_all()
    proposal = build_declaration_proposal_in_session(
        db, request.draft_id, actor_user_id, request.fields,
        request.expected_evidence_fingerprint, request.reviewed_scope,
        request.goods_candidate_ids, request.expected_line_evidence_fingerprint,
    )
    if proposal["client_id"] != client_id:
        raise packages.DeclarationAttachmentAccessError("preparation_form_source_client_mismatch")
    if proposal["profile_id"] != profile_id:
        raise packages.DeclarationAttachmentValidationError(["preparation_form_source_profile_mismatch"])
    if proposal["proposal_fingerprint"] != request.expected_proposal_fingerprint:
        raise packages.DeclarationAttachmentConflictError("preparation_form_source_proposal_changed")

    applied = []
    for item in proposal["applied_fields"]:
        field = item["field"]
        value = _saved_leaf(saved, MAPPINGS[field])
        state = "removed" if value is None or not value.strip() else (
            "preserved" if value == item["value"] else "manual_override"
        )
        applied.append({
            "field": field, "path": item["path"], "value": item["value"],
            "choice": deepcopy(item["choice"]), "saved_value": value, "state": state,
        })
    result = {
        "contract_version": "1", "kind": "preparation_form_source",
        "snapshot_scope": "initial_save_only",
        "draft_id": proposal["draft_id"], "client_id": proposal["client_id"],
        "profile_id": profile_id,
        "evidence_fingerprint": proposal["evidence_fingerprint"],
        "proposal_fingerprint": proposal["proposal_fingerprint"],
        "catalog_sha256": proposal["catalog_sha256"],
        "saved_declaration_sha256": packages._digest(saved),
        "scope_reviewed_by": proposal["scope_reviewed_by"],
        "applied_fields": applied,
    }
    if proposal.get("applied_goods"):
        result.update({"goods_candidate_ids": proposal["goods_candidate_ids"],
                       "line_evidence_fingerprint": proposal["line_evidence_fingerprint"],
                       "applied_goods": _goods_provenance(saved, proposal["applied_goods"])})
    return result
