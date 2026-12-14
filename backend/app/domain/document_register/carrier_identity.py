"""CMR identity is primary; EC corroborates name/country, never replaces a stamp."""
from copy import deepcopy
import re
import unicodedata

VERSION = 'cmr_ec_identity_v1'


def name_key(value):
    # Punctuation/case only: do not remove legal forms, transliterate or fuzzy-match.
    value = unicodedata.normalize('NFKC', value or '').casefold()
    return ' '.join(''.join(' ' if unicodedata.category(c).startswith('P') else c
                            for c in value).split())


def country_code(value, reference):
    from app.domain.document_register.shipment_countries import fold
    if not isinstance(value, str) or not value.strip():
        return None
    matches = [code for code, names in reference.get('aliases', {}).items()
               if value.strip().upper() == code or fold(value.strip()) in {fold(n) for n in names}]
    return matches[0] if len(matches) == 1 else None


def compare(observation, proposal, information, reference):
    result = {'version': VERSION, 'state': 'requires_operator_confirmation',
              'passed': False, 'requires_operator_confirmation': True,
              'reason': 'carrier_stamp_identity_missing', 'warnings': [],
              'source_fields': deepcopy((observation or {}).get('fields', {})),
              'official': None, 'address_blocks': False}
    fields = result['source_fields']
    if not proposal:
        return result
    number = proposal['identification_number']
    candidates = [r for r in information.get('results', []) if r.get('eori') == number]
    if len(candidates) != 1:
        result['reason'] = 'carrier_ec_not_checked'
        return result
    official = candidates[0]
    result['official'] = deepcopy(official)
    if official.get('tested') is not True or official.get('stale'):
        result['reason'] = 'carrier_ec_unavailable_or_stale'
        return result
    if official.get('passed') is not True:
        result['reason'] = 'carrier_ec_number_not_valid'
        return result
    details = official.get('published_details') or {}
    stamp_name = fields.get('name', {}).get('value')
    stamp_country = fields.get('country', fields.get('country_name', {})).get('value')
    if not stamp_name or not country_code(stamp_country, reference):
        return result
    if not details.get('name') or not country_code(details.get('country'), reference):
        result['reason'] = 'carrier_ec_identity_missing'
        return result
    if name_key(stamp_name) != name_key(details['name']):
        result['reason'] = 'carrier_ec_name_mismatch'
        return result
    if country_code(stamp_country, reference) != country_code(details['country'], reference):
        result['reason'] = 'carrier_ec_country_mismatch'
        return result
    address = fields.get('address', {}).get('value')
    official_address = details.get('address') or ', '.join(filter(None,
        (details.get('street'), details.get('postalCode'), details.get('city'))))
    if not official_address:
        result['warnings'].append('carrier_ec_address_not_published')
    elif address and name_key(address) != name_key(official_address):
        result['warnings'].append('carrier_address_differs_nonblocking')
    return {**result, 'state': 'passed', 'passed': True,
            'requires_operator_confirmation': False, 'reason': 'carrier_stamp_ec_name_country_match'}
