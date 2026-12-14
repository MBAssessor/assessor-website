"""Actual-envelope R584/R585/R586 evidence, never customs uniqueness proof.

Retained iMDAS III v3.10 pp425-426. Caller has securely parsed the bounded
full message and checked its pinned XSD. No registry or transport is called.
"""
import hashlib
import json

SENDER_PATHS = {
    '/IE515/Declaration/Declarant/identificationNumber': 'Declarant',
    '/IE515/Declaration/Representative/identificationNumber': 'Representative',
}


def inspect_message_context(document):
    result = {'contract_version': '1', 'scope': 'actual_ie515_message_context',
              'source_version': '3.10', 'source_pages': [425,426],
              'rules': ['R584LT','R585LT','R586LT'],
              'sender_identifier_present': False, 'message_sender_schema_checked': True,
              'uniqueness_checked': False, 'uniqueness_state': 'pending',
              'uniqueness_key_sha256': None, 'blockers': [],
              'business_rules_checked': False, 'ready_for_submission': False,
              'handoff_available': False}
    if document.tag != '{http://lrmuitine.lt/mdas/IE515.xsd}IE515':
        result['message_sender_schema_checked'] = False
        result['blockers'] = ['ie515_message_context_invalid']
        return result
    senders = document.findall('messageSender')
    ids = document.findall('messageIdentification')
    declarations = document.findall('Declaration')
    if (len(senders)!=1 or len(ids)!=1 or len(declarations)!=1
            or len(senders[0]) or len(ids[0]) or senders[0].text not in SENDER_PATHS):
        result['blockers'] = ['ie515_sender_path_invalid']
        return result
    parties = declarations[0].findall(SENDER_PATHS[senders[0].text])
    identifiers = parties[0].findall('identificationNumber') if len(parties)==1 else []
    if (len(identifiers)!=1 or len(identifiers[0])
            or not identifiers[0].text or not identifiers[0].text.strip()):
        result['blockers'] = ['ie515_message_sender_identifier_required']
        return result
    if not ids[0].text or not ids[0].text.strip():
        result['blockers'] = ['ie515_message_identification_required']
        return result
    result['sender_identifier_present'] = True
    # R584 is per actual sender identification number, message TYPE, and ID.
    # Do not substitute LRN, document SHA, preparation date or a local DB count.
    key = {'message_type': 'IE515', 'sender_identification_number': identifiers[0].text,
           'message_identification': ids[0].text}
    result['uniqueness_key_sha256'] = hashlib.sha256(json.dumps(
        key,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    result['blockers'] = ['ie515_message_uniqueness_registry_required']
    return result
