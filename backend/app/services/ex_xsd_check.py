"""Pinned iMDAS 3.10 DeclarationCT check for an isolated draft copy.

Reconciles the EX candidate's fragment check and original row diagnostics.
No outgoing IE515 envelope, signature, business acceptance or transmission.
"""
from functools import lru_cache
from pathlib import Path
from threading import Lock
import hashlib
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat

BASE = Path(__file__).resolve().parents[1] / 'customs/xsd/ex-ie515-3.10'
NAMESPACE = 'http://lrmuitine.lt/mdas/IE515.xsd'
PINS = {
    'IE515.xsd': 'e42c98b390a3d8d4e5aecb3fb71bb2702426ee6fdec0f5ea41024511433c1054',
    'cdmSTypes.xsd': '4f5b1959a138fcc3c9a6b3fdaf467e15b509034f7c9588734af85845859eebd4',
    'cdmSupplementarySTypes.xsd': '68ae50db1bf4a25032fcafa30fdab7bf087cb2e8ceda95064f4b632a29196bef',
    'xmldsig-core-schema.xsd': '46d7cb32897efe63a32fcd00341fabf1f4ab7d9cdfaefb76e8568f6d8674a263',
}


@lru_cache(maxsize=2)
def _compiled_schema(sources):
    # Only the four verified in-memory resources can be resolved. The synthetic
    # base URI avoids platform path semantics and never fetches a network URL.
    from lxml import etree
    resources = dict(sources)
    prefix = 'file:///assessor-pinned-ex/'

    class PinnedResolver(etree.Resolver):
        def resolve(self, url, public_id, context):
            name = url.removeprefix(prefix)
            if not url.startswith(prefix) or name not in resources:
                raise OSError('Unpinned schema reference')
            return self.resolve_string(resources[name], context, base_url=prefix + name)

    parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
    parser.resolvers.add(PinnedResolver())
    root = etree.fromstring(resources['IE515.xsd'], parser, base_url=prefix + 'IE515.xsd')
    etree.SubElement(root, '{http://www.w3.org/2001/XMLSchema}element',
                     name='DeclarationCheck', type='DeclarationCT')
    return etree.XMLSchema(root), Lock()


def _validate_fragment(serialized, sources):
    from lxml import etree
    schema, lock = _compiled_schema(sources)
    parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
    fragment = etree.fromstring(serialized, parser)
    with lock:
        valid = schema.validate(fragment)
        errors = [(entry.line, entry.message) for entry in schema.error_log]
    return valid, errors


def check_ex_preview(xml_text, lrn):
    result = {
        'checked': False, 'valid': False, 'scope': 'DeclarationCT', 'schema_version': '3.10',
        'schema_sha256': dict(PINS), 'engine': 'lxml/libxml2',
        'empty_optional_elements_omitted': 0, 'ready_for_submission': False,
        'envelope_checked': False, 'transmission_rules_applied': False,
        'business_rules_checked': False, 'issues': [], 'total_issues': 0,
        'issues_truncated': False,
    }

    def unavailable(message):
        result.update(checked=False, valid=False, issues=[message], total_issues=1)
        return result

    if not isinstance(lrn, str) or not lrn:
        return unavailable('XSD patikrai trūksta išsaugotos deklaracijos LRN.')
    if not isinstance(xml_text, str) or len(xml_text.encode('utf-8')) > 4_000_000:
        return unavailable('XML peržiūros dydis viršija patikros ribą.')
    if re.search(r'<!DOCTYPE|<!ENTITY', xml_text, re.I):
        return unavailable('XML su DTD ar esybėmis nepriimamas.')
    try:
        sources = []
        for name, pin in PINS.items():
            path = BASE / name
            if path.is_symlink():
                return unavailable('XSD schemų rinkinys nesutampa su patvirtinta 3.10 versija.')
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != pin:
                return unavailable('XSD schemų rinkinys nesutampa su patvirtinta 3.10 versija.')
            sources.append((name, content))
        preview = ET.fromstring(xml_text)
        if preview.tag != 'DeclarationPreview' or preview.get('profile') != 'ex-ie515-3.10':
            return unavailable('Šiai XML peržiūrai EX struktūros patikra netaikoma.')
        fragments = preview.findall('Declaration')
        if len(fragments) != 1:
            return unavailable('XML peržiūroje turi būti viena Declaration grupė.')
        fragment = fragments[0]
        original_paths = {}

        def remember(element, path):
            original_paths[id(element)] = path
            counts = {}
            for child in element:
                counts[child.tag] = counts.get(child.tag, 0) + 1
                remember(child, path + '/' + child.tag + '[' + str(counts[child.tag]) + ']')

        remember(fragment, 'Declaration')
        from app.services.customs_forms import profile

        def empty(element):
            return all(empty(child) for child in element) if len(element) else element.text in (None, '')

        def prune(element, schema):
            allowed = {child['tag']: child for child in schema['children']}
            for child in list(element):
                spec = allowed.get(child.tag)
                if spec is None:
                    continue  # The XSD rejects unknown elements; never discard them.
                prune(child, spec)
                if spec['min'] == 0 and empty(child):
                    element.remove(child)
                    result['empty_optional_elements_omitted'] += 1

        prune(fragment, profile('ex-ie515-3.10')['tree'])
        fragment.tag = '{' + NAMESPACE + '}DeclarationCheck'
        if fragment.find('lrn') is not None:
            return unavailable('Peržiūroje netikėtai pateiktas sistemos LRN.')
        identity = ET.Element('lrn')
        identity.text = lrn
        fragment.insert(0, identity)
        ET.indent(fragment, space='  ')
        serialized = ET.tostring(fragment, encoding='utf-8')
        # Keep original repeated-row ordinals even if an earlier empty optional
        # row is omitted only in the validation copy.
        lines = {}
        paths = iter(original_paths.get(id(e), 'Declaration/lrn[1]') for e in fragment.iter())
        parser = expat.ParserCreate()
        parser.StartElementHandler = lambda name, attrs: lines.__setitem__(parser.CurrentLineNumber, next(paths))
        parser.Parse(serialized, True)
        valid, errors = _validate_fragment(serialized, tuple(sources))
        messages = [(lines[line] + ' — ' if line in lines else '') + message for line, message in errors]
        result.update(checked=True, valid=valid, issues=messages[:100],
                      total_issues=len(messages), issues_truncated=len(messages) > 100)
        if not valid and not messages:
            return unavailable('XSD patikra nepraėjo; nepavyko perskaityti klaidos aprašo.')
        return result
    except (OSError, ET.ParseError, ImportError):
        return unavailable('XSD patikra šiuo metu nepasiekiama. Deklaracijos duomenys nepakeisti.')
    except Exception as exc:
        # lxml exceptions are optional at import time; failures never grant PASS.
        if exc.__class__.__module__.startswith('lxml.'):
            return unavailable('XSD patikra šiuo metu nepasiekiama. Deklaracijos duomenys nepakeisti.')
        raise
