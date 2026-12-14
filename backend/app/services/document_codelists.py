"""iMDAS 3.10 vol IV pp.378-379, R1078LT-R1081LT; lookup bindings only."""
BINDINGS = {'PreviousDocument.type': ('591COM','R1078LT'), 'AdditionalInformation.code': ('14CMP','R1079LT'), 'SupportingDocument.type': ('12CMP','R1080LT'), 'AdditionalReference.type': ('13CMP','R1081LT')}
def document_binding(profile_id, path):
    if profile_id != 'im-ie415-3.10': return None
    for parent in ('IE415.Declaration.GoodsShipment.', 'IE415.Declaration.GoodsShipment.GoodsItem.'):
        if path.startswith(parent) and path[len(parent):] in BINDINGS:
            return BINDINGS[path[len(parent):]]
    return None
