"""Local IE515 v3.10 certificate checks, volume III pp. 513–516.

Certificate identity is the declared document/reference type and exact number.
Only declared GoodsItem.Consignee data is compared; no inferred identity, external
CERTEX lookup, or mutation of the canonical declaration is performed.
"""
from collections import defaultdict
from datetime import date
import re
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows, value

PAGES = {'R1224LT': [513], 'R1226LT': [513, 514], 'R1232LT': [514, 515, 516]}
LINE_REQUIRED = {'C640', 'C678', 'N853', 'C085', 'C644', 'L049', 'L050', 'L065', 'C646'}
CONSIGNEE_REFERENCES = {'Y123', 'Y154', 'Y161', 'Y168'}
CERTIFICATE_TAIL = r'\.[A-Z]{2}\.[0-9]{4}\.[0-9]{7}'
LICENCE_TAIL = r'-[A-Za-z0-9]{4,8}-[A-Za-z0-9]{4}-[0-9]{4}-[0-9]{8}'
FORMATS = {
    ('SupportingDocument', 'C644'): (r'COI' + CERTIFICATE_TAIL + r'(?:/[0-9]{1,2})?', 'COI.LT.2026.1234567 arba COI.LT.2026.1234567/1 (po pasvirojo brūkšnio – 1–2 skaitmenys)'),
    ('SupportingDocument', 'L100'): (r'IMP' + LICENCE_TAIL, 'IMP-ABCD1234-A1B2-2026-12345678 (pirmoje dalyje 4–8, antroje 4 raidės arba skaitmenys)'),
    ('SupportingDocument', 'E013'): (r'EXP' + LICENCE_TAIL, 'EXP-ABCD1234-A1B2-2026-12345678 (pirmoje dalyje 4–8, antroje 4 raidės arba skaitmenys)'),
    **{('SupportingDocument', code): (prefix + CERTIFICATE_TAIL + '[RV]?', prefix + '.LT.2026.1234567 (pabaigoje galima viena raidė R arba V)')
       for code, prefix in [('C085', 'CHEDPP'), ('C678', 'CHEDD'), ('C640', 'CHEDA'), ('N853', 'CHEDP'), ('C646', 'NOA')]},
    **{('SupportingDocument', code): (r'ICG[LS]' + CERTIFICATE_TAIL + '[RV]?', 'ICGL.LT.2026.1234567 arba ICGS.LT.2026.1234567 (pabaigoje galima R arba V)')
       for code in ['L049', 'L050', 'L065']},
    **{('AdditionalReference', code): (r'(?:ICGD' + CERTIFICATE_TAIL + '|NA)', 'ICGD.LT.2026.1234567 arba NA')
       for code in ['Y138', 'Y139']},
    ('AdditionalReference', 'Y128'): (r'CBAM-[A-Z]{2}-[0-9]{4}-[A-Za-z]{3}[0-9]{11}', 'CBAM-LT-2026-ABC12345678901 (paskutinėje dalyje 3 raidės ir 11 skaitmenų)'),
}


def certificate_format(tag, code, number):
    """None means this rule does not prescribe a format for this type."""
    definition = FORMATS.get((tag, code))
    return bool(re.fullmatch(definition[0], number)) if definition else None


def declared_data(node):
    """Order-independent declared values, ignoring empty optional placeholders."""
    result = []
    def walk(current, path):
        text = current.get('text', '').strip()
        if text:
            result.append((path, text))
        for child in current.get('children', []):
            walk(child, path + '/' + child['tag'])
    walk(node, '')
    return tuple(sorted(result))


def validate_certificate_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists({'3CMP', '5CMP'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    certificates = defaultdict(dict)

    def documents(node, parent):
        result = []
        for tag, codelist in [('SupportingDocument', '3CMP'), ('AdditionalReference', '5CMP')]:
            for index, doc in enumerate(rows(node, tag), 1):
                path = parent + f'/{tag}[{index}]'
                code = checks.known(doc, path, 'type')
                if code not in codes.get(codelist, set()):
                    checks.condition(path + '/type[1]', ['R1232LT', 'R1226LT'] + (['R1224LT'] if tag == 'SupportingDocument' else []),
                        'pending', 'Reikia galiojančios dokumento arba nuorodos rūšies iš žinyno ' + codelist + '; sertifikato sąlygos dar nenustatytos.')
                    continue
                if tag == 'SupportingDocument' and code in LINE_REQUIRED:
                    checks.field(doc, path, 'documentLineItemNumber', 'R1224LT', 'required',
                        code + ' dokumentui reikia šio dokumento prekės eilutės numerio; kitos eilutės numeris jo nepakeičia.')
                raw = value(doc, 'referenceNumber')
                definition = FORMATS.get((tag, code))
                valid_format = certificate_format(tag, code, raw)
                if definition:
                    condition = checks.field(doc, path, 'referenceNumber', 'R1232LT', 'required',
                        code + ' numerio formato pavyzdys: ' + definition[1] + '. Metai pavyzdyje nėra privaloma reikšmė; šalies kodas – dvi didžiosios raidės.')
                    if raw and not valid_format:
                        checks.issue(condition, code + ' numeris neatitinka formato. Pavyzdys: ' + definition[1] + '.')
                if (tag == 'SupportingDocument' and code == 'E013') or (tag == 'AdditionalReference' and code in CONSIGNEE_REFERENCES):
                    number = checks.known(doc, path, 'referenceNumber')
                    if not number or valid_format is False:
                        checks.condition(path + '/referenceNumber[1]', 'R1226LT', 'pending',
                            'Gavėjai pagal sertifikatą lyginami tik turint tinkamą jo rūšį ir numerį. Tušti numeriai nelaikomi vienu sertifikatu.')
                    else:
                        result.append((tag, code, number))
        return result

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{sn}]'
        header = documents(shipment, sp)
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = sp + f'/GoodsItem[{gi}]'
            applicable = set(header + documents(item, gp))
            # R1226LT names declared GoodsItem.Consignee. Do not create an item
            # recipient, or substitute the consignment/another item's recipient.
            for ci, consignee in enumerate(rows(item, 'Consignee'), 1):
                path = gp + f'/Consignee[{ci}]'
                data = declared_data(consignee)
                invalid = any(p == path or p.startswith(path + '/') for p in checks.invalid)
                pending = invalid or not data
                if applicable and pending:
                    checks.condition(path, 'R1226LT', 'pending',
                        'Šios prekės gavėjo duomenys tušti arba turi patikros pastabų; patikslinkite juos prieš lyginant pagal sertifikatą.')
                for key in applicable:
                    certificates[key][path] = {'data': data, 'pending': pending, 'item': gi}

    for (_, code, number), recipients in sorted(certificates.items()):
        comparable = [(path, entry) for path, entry in recipients.items() if not entry['pending']]
        if not comparable:
            continue
        _, first = comparable[0]
        reason = (f'To paties {code} sertifikato „{number}“ visų deklaruotų prekių gavėjų duomenys turi sutapti. '
                  'Lyginami įvesti duomenys; išorinis sertifikato galiojimas netikrinamas.')
        for path, entry in comparable:
            if entry['data'] != first['data']:
                first_values, current_values = dict(first['data']), dict(entry['data'])
                differing = sorted(key for key in first_values.keys() | current_values.keys()
                                   if first_values.get(key) != current_values.get(key))
                # Point the existing editor navigation at the differing field,
                # including its original item index, rather than a generic group.
                target = path + ''.join('/' + tag + '[1]' for tag in differing[0].split('/') if tag)
                condition = checks.condition(target, 'R1226LT', 'constraint', reason)
                checks.issue(condition, f'Šio gavėjo duomenys nesutampa su prekės {first["item"]} gavėjo duomenimis naudojant tą patį {code} sertifikatą „{number}“. Patikrinkite abiejų prekių gavėjus.')
            else:
                checks.condition(path, 'R1226LT', 'constraint', reason)
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'notes': [], 'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'})}
