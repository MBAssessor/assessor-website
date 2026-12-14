"""Avilda D08 list checks for the EX paper editor, not additional customs rules."""
def validate_recipient_list(identifier, tree):
    if identifier != 'ex-ie515-3.10':
        return []
    def child(node, tag):
        return next((c for c in node.get('children', []) if c['tag'] == tag), {})
    def value(node, tag):
        return child(node, tag).get('text', '').strip()
    shipment = child(tree, 'GoodsShipment')
    items = [n for n in shipment.get('children', []) if n['tag'] == 'GoodsItem']
    if not any(child(n, 'Consignee') for n in items):
        return []
    issues = []
    root = 'Declaration/GoodsShipment[1]'
    def issue(path, message):
        issues.append({'path': path, 'label': '8 · Gavėjų sąrašas', 'message': message, 'de': None, 'rules': [], 'source': 'ex-paper-list'})
    if child(child(shipment, 'Consignment'), 'Consignee'):
        issue(root+'/Consignment[1]/Consignee[1]', 'Gavėjas yra ir bendrojoje dalyje, ir prie prekių. Patikslinkite gavėjų sąrašą.')
    identities = set()
    for i, item in enumerate(items, 1):
        party = child(item, 'Consignee')
        eori, name = value(party, 'identificationNumber'), value(party, 'name')
        if not party or not (eori or name):
            issue(root+f'/GoodsItem[{i}]/Consignee', 'Prekei Nr. '+(value(item, 'goodsItemNumber') or str(i))+' nepriskirtas gavėjas.')
            continue
        address = child(party, 'Address')
        identities.add(('eori', eori) if eori else ('address', name, *(value(address, t) for t in ('streetAndNumber','country','postcode','city'))))
    if len(identities) < 2:
        issue(root, 'Gavėjų sąrašui reikia bent dviejų gavėjų. Vieną gavėją pasirinkite visai deklaracijai.')
    return issues
