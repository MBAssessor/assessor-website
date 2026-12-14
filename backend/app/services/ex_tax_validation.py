"""IE515 local tax-base relationships, iMDAS v3.10 III pp. 471–472, 505.

Presence checks do not calculate taxes. Decimal comparison uses valid values and
an active tax-type classifier. No draft data, sequence or identifier is changed.
"""
from datetime import date
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows, value

PAGES = {'R916LT': [471], 'R917LT': [471], 'R918LT': [471, 472], 'R1130LT': [505]}


def validate_tax_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists({'9CMP'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    relevant = False

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]'
            taxes = rows(item, 'DutiesAndTaxes')
            total_used = bool(value(item, 'totalDutiesAndTaxesAmount'))
            relevant = relevant or bool(taxes) or total_used
            checks.field(item, gp, 'totalDutiesAndTaxesAmount', 'R916LT',
                'required' if taxes else 'optional',
                'Kai pildoma šios prekės muitų ir mokesčių grupė, reikia bendros muitų ir mokesčių sumos.' if taxes else
                'Bendra muitų ir mokesčių suma pildoma kartu su tos pačios prekės muitų ir mokesčių grupe; galima nepildyti abiejų.')
            if total_used and not taxes:
                c = checks.condition(gp + '/DutiesAndTaxes', 'R916LT', 'required',
                    'Nurodžius šios prekės bendrą muitų ir mokesčių sumą, reikia muitų ir mokesčių grupės.')
                checks.issue(c, 'Pridėkite šios prekės muitų ir mokesčių grupę arba išvalykite bendrą sumą, jei mokesčių duomenų nepildote.')

            for ti, tax in enumerate(taxes, 1):
                tp = gp + f'/DutiesAndTaxes[{ti}]'
                bases = rows(tax, 'TaxBase')
                for bi, tax_base in enumerate(bases, 1):
                    bp = tp + f'/TaxBase[{bi}]'
                    quantity_used = bool(value(tax_base, 'quantity'))
                    amount_used = bool(value(tax_base, 'amount'))
                    checks.field(tax_base, bp, 'measurementUnitAndQualifier', 'R917LT',
                        'required' if quantity_used else 'prohibited',
                        'Šios mokesčio bazės kiekiui reikia matavimo vieneto ir kvalifikatoriaus.' if quantity_used else
                        'Matavimo vienetas ir kvalifikatorius pildomi tik kartu su tos pačios mokesčio bazės kiekiu.')
                    checks.field(tax_base, bp, 'quantity', 'R918LT',
                        'prohibited' if amount_used else 'required',
                        'Kai šioje mokesčio bazėje įrašyta suma, kiekis nepildomas. Pasirinkite sumą arba kiekį.' if amount_used else
                        'Mokesčio bazėje reikia sumos arba kiekio. Neįrašius sumos, reikia kiekio.')

                # TaxBase[1] is the first actual occurrence, not a sorted
                # sequenceNumber or a total over bases or neighbouring items.
                if not bases:
                    continue
                bp = tp + '/TaxBase[1]'
                kind = checks.known(tax, tp, 'taxType')
                if kind not in codes.get('9CMP', set()):
                    kind = None
                if kind is None:
                    checks.condition(tp + '/taxType[1]', 'R1130LT', 'pending',
                        'Kiekio sąsajai nustatyti patikslinkite mokesčio rūšį ir galiojantį 9CMP žinyną. Nežinoma rūšis nelaikoma akcizu ar jo išimtimi.')
                    continue
                if kind != '100':
                    continue
                tax_base = bases[0]
                if not value(tax_base, 'quantity') or not value(item, 'supplementaryUnits'):
                    checks.condition(bp + '/quantity[1]', 'R1130LT', 'optional',
                        'Akcizo (100) pirmos mokesčio bazės kiekis lyginamas su tos pačios prekės papildomu kiekiu tik tada, kai abu įrašyti. Ši taisyklė jų papildomai nereikalauja.')
                    continue
                quantity = checks.number(tax_base, bp, 'quantity')
                units = checks.number(item, gp, 'supplementaryUnits')
                pending = quantity is None or units is None
                c = checks.condition(bp + '/quantity[1]', 'R1130LT', 'pending' if pending else 'constraint',
                    'Akcizo (100) pirmos mokesčio bazės kiekis turi sutapti su tos pačios prekės papildomu kiekiu (41 langeliu).' +
                    (' Palyginimui reikia abiejų tinkamai įrašytų kiekių; netaisyklingos reikšmės nelaikomos nuliais.' if pending else ''))
                if not pending and quantity != units:
                    checks.issue(c, f'Pirmos akcizo mokesčio bazės kiekis {quantity} nesutampa su šios prekės papildomu kiekiu {units}. Patikrinkite abu laukus.')

    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
        'notes': ['Tikrinami muitų ir mokesčių grupės bei bendros sumos ryšiai, mokesčio bazės sumos arba kiekio pasirinkimas, kiekio matavimo vienetas ir pirmos akcizo bazės kiekio sutapimas su prekės papildomu kiekiu. Mokesčiai neskaičiuojami; tarifo bei matavimo vieneto tinkamumas konkrečiai prekei pagal TARIC šiame etape nepatvirtinamas.'] if relevant else []}
