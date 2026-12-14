"""Local IE515 v3.10 serialization and pinned full-message XSD validation.

This module does not decide business readiness or transmit a declaration.
"""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from threading import Lock
from uuid import uuid4
import re
from xml.sax.saxutils import escape

from fastapi import HTTPException

from app.services import ex_xsd_check
from app.services.customs_forms import inspect, profile


PROFILE = 'ex-ie515-3.10'
SENDER_PATHS = {
    'declarant': '/IE515/Declaration/Declarant/identificationNumber',
    'representative': '/IE515/Declaration/Representative/identificationNumber',
}
_MAX_XML_BYTES = 4_000_000
_MAX_ISSUES = 100


def _xml_text(value: str) -> str:
    # Escaping CR as a character reference avoids XML 1.0 line-ending
    # normalization changing a saved leaf when the exported XML is parsed.
    if any(not (ord(char) in (9, 10, 13) or 0x20 <= ord(char) <= 0xD7FF or
                0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF)
           for char in value):
        raise HTTPException(422, 'Deklaracijoje yra XML neleistinų simbolių.')
    return escape(value, {'"': '&quot;', "'": '&apos;'}).replace('\r', '&#13;')


def _rows(node: dict, schema: dict):
    """Yield profile-ordered children, retaining each tag's saved row order."""
    for child_schema in schema['children']:
        if child_schema['system']:
            continue
        for child in node.get('children', []):
            if child['tag'] == child_schema['tag']:
                yield child, child_schema


def _emit(node: dict, schema: dict) -> str:
    # blank() includes empty optional leaves for editing. Their absence in XML
    # differs from an invalid empty value. Keep required fields, partial groups,
    # whitespace and zero exactly as entered; never change the saved tree.
    def empty(row):
        return row.get('text', '') == '' and all(empty(child) for child in row.get('children', []))

    if schema.get('min', 1) == 0 and empty(node):
        return ''
    tag = schema['tag']  # inspect() has already established the exact profile tag.
    if schema['children']:
        inner = ''.join(_emit(child, child_schema) for child, child_schema in _rows(node, schema))
    else:
        inner = _xml_text(node.get('text', ''))
    return f'<{tag}>{inner}</{tag}>'


def _sender_identifier(tree: dict, role: str) -> str:
    party_tag = 'Declarant' if role == 'declarant' else 'Representative'
    parties = [row for row in tree['children'] if row['tag'] == party_tag]
    if len(parties) != 1:
        raise HTTPException(422, f'Siuntėjo rolei trūksta {party_tag} grupės.')
    identities = [row.get('text', '') for row in parties[0].get('children', [])
                  if row['tag'] == 'identificationNumber']
    if len(identities) != 1 or not identities[0].strip():
        raise HTTPException(422, f'Siuntėjo rolei trūksta {party_tag} identifikavimo numerio.')
    return identities[0]


def build_ie515_export(
    record_type: str, dataset: dict, lrn: str, sender_role: str, *,
    prepared_at: datetime | None = None, message_id: str | None = None,
) -> dict:
    """Build saved EX values as IE515, omitting wholly empty optional nodes.

    ``prepared_at`` and ``message_id`` are internal deterministic test inputs;
    callers must not expose them as client supplied endpoint fields.
    """
    if record_type != 'EX' or not isinstance(dataset, dict):
        raise HTTPException(422, 'IE515 eksportas galimas tik EX deklaracijos duomenims.')
    metadata = dataset.get('metadata')
    if not isinstance(metadata, dict) or metadata.get('customs_form_id') != PROFILE or \
            not isinstance(metadata.get('declaration_template'), dict):
        raise HTTPException(422, 'Nėra išsaugoto EX IE515 deklaracijos medžio.')
    if not isinstance(lrn, str) or not lrn.strip():
        raise HTTPException(422, 'Trūksta išsaugotos deklaracijos LRN.')
    if sender_role not in SENDER_PATHS:
        raise HTTPException(422, 'Būtina aiški siuntėjo rolė: declarant arba representative.')
    tree = metadata['declaration_template']
    inspect(PROFILE, tree)  # Reject unknown, system, malformed and oversized trees.
    _sender_identifier(tree, sender_role)
    _xml_text(lrn)

    instant = datetime.now(timezone.utc) if prepared_at is None else prepared_at
    if not isinstance(instant, datetime) or instant.tzinfo is None or instant.utcoffset() is None:
        raise HTTPException(422, 'Pranešimo rengimo laikas turi turėti laiko zoną.')
    prepared = instant.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    identifier = str(uuid4()) if message_id is None else message_id
    if not isinstance(identifier, str) or not identifier:
        raise HTTPException(422, 'Netinkamas pranešimo identifikatorius.')
    _xml_text(identifier)

    declaration_schema = profile(PROFILE)['tree']
    declaration = '<Declaration>'
    for child_schema in declaration_schema['children']:
        if child_schema['tag'] == 'lrn':
            declaration += f'<lrn>{_xml_text(lrn)}</lrn>'
            continue
        for child in tree['children']:
            if child['tag'] == child_schema['tag']:
                declaration += _emit(child, child_schema)
    declaration += '</Declaration>'

    sender = SENDER_PATHS[sender_role]
    xml_text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<ie:IE515 xmlns:ie="{ex_xsd_check.NAMESPACE}">'
        f'<messageSender>{sender}</messageSender>'
        f'<preparationDateAndTime>{prepared}</preparationDateAndTime>'
        f'<messageIdentification>{_xml_text(identifier)}</messageIdentification>'
        f'{declaration}</ie:IE515>'
    )
    if len(xml_text.encode('utf-8')) > _MAX_XML_BYTES:
        raise HTTPException(422, 'IE515 XML viršija patikros dydžio ribą.')
    return {
        'xml_text': xml_text,
        'envelope': {'messageSender': sender, 'preparationDateAndTime': prepared,
                     'messageIdentification': identifier, 'lrn': lrn},
        'metadata_origin': {
            'messageSender': 'operator-selected saved Declaration identificationNumber path',
            'preparationDateAndTime': ('server UTC clock' if prepared_at is None else 'internal test injection'),
            'messageIdentification': ('server UUID' if message_id is None else 'internal test injection'),
            'lrn': 'stored record LRN',
        },
    }


@lru_cache(maxsize=2)
def _compiled_full_schema(sources: tuple[tuple[str, bytes], ...]):
    from lxml import etree

    resources = dict(sources)
    prefix = 'file:///assessor-pinned-ie515/'

    class PinnedResolver(etree.Resolver):
        def resolve(self, url, public_id, context):
            name = url.removeprefix(prefix)
            if not url.startswith(prefix) or name not in resources:
                raise OSError('Unpinned schema reference')
            return self.resolve_string(resources[name], context, base_url=prefix + name)

    parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
    parser.resolvers.add(PinnedResolver())
    original = etree.fromstring(resources['IE515.xsd'], parser, base_url=prefix + 'IE515.xsd')
    return etree.XMLSchema(original), Lock()


def check_ie515_document(xml_text: str) -> dict:
    """Check original pinned v3.10 IE515 XSD against the entire XML message."""
    result = {
        'checked': False, 'valid': False, 'scope': 'IE515_FULL_DOCUMENT',
        'schema_version': '3.10', 'schema_sha256': dict(ex_xsd_check.PINS),
        'engine': 'lxml/libxml2', 'business_rules_checked': False,
        'ready_for_submission': False, 'transmission_rules_applied': False,
        'envelope_checked': False, 'issues': [], 'total_issues': 0,
        'issues_truncated': False,
    }

    def unavailable(message):
        result.update(checked=False, valid=False, envelope_checked=False,
                      issues=[message], total_issues=1)
        return result

    if not isinstance(xml_text, str):
        return unavailable('IE515 XML nepateiktas.')
    if any(not (ord(char) in (9, 10, 13) or 0x20 <= ord(char) <= 0xD7FF or
                0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF)
           for char in xml_text):
        return unavailable('IE515 XML turi neleistinų XML 1.0 simbolių.')
    encoded = xml_text.encode('utf-8')
    if len(encoded) > _MAX_XML_BYTES:
        return unavailable('IE515 XML viršija patikros dydžio ribą.')
    if re.search(r'<!DOCTYPE|<!ENTITY', xml_text, re.I):
        return unavailable('XML su DTD ar esybėmis nepriimamas.')
    try:
        from lxml import etree

        sources = []
        for name, expected in ex_xsd_check.PINS.items():
            path = ex_xsd_check.BASE / name
            if path.is_symlink() or not path.is_file():
                return unavailable('XSD schemų rinkinys nesutampa su patvirtinta 3.10 versija.')
            content = path.read_bytes()
            if sha256(content).hexdigest() != expected:
                return unavailable('XSD schemų rinkinys nesutampa su patvirtinta 3.10 versija.')
            sources.append((name, content))
        parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False,
                                 huge_tree=False)
        document = etree.fromstring(encoded, parser)
        if document.getroottree().docinfo.doctype:
            return unavailable('XML su DTD ar esybėmis nepriimamas.')
        schema, lock = _compiled_full_schema(tuple(sources))
        with lock:
            valid = schema.validate(document)
            errors = [(entry.path, entry.message) for entry in schema.error_log]
        def indexed(path):
            parts = (path or '/IE515').split('/')
            return '/'.join(part + ('' if not part or '[' in part else '[1]') for part in parts)

        messages = [f'{indexed(path)} — {message}' for path, message in errors]
        if not valid and not messages:
            return unavailable('XSD patikra nepraėjo; klaidos aprašas nepasiekiamas.')
        result.update(checked=True, valid=valid, envelope_checked=True,
                      issues=messages[:_MAX_ISSUES], total_issues=len(messages),
                      issues_truncated=len(messages) > _MAX_ISSUES)
        if valid:
            from app.services.ie515_attachment_exchange import inspect_message_attachments
            from app.services.ie515_message_context import inspect_message_context
            result['attachment_exchange'] = inspect_message_attachments(document)
            result['message_context'] = inspect_message_context(document)
        return result
    except (OSError, ImportError, UnicodeError):
        return unavailable('IE515 XSD patikra šiuo metu nepasiekiama.')
    except Exception as exc:
        if exc.__class__.__module__.startswith('lxml.'):
            return unavailable('IE515 XSD patikra šiuo metu nepasiekiama.')
        raise
