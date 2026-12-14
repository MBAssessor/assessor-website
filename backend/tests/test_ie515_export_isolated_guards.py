"""Targeted source-function tests with synthetic dependencies only.

No application/third-party import, HTTP/ASGI startup, database or XSD engine.
Execute the actual selected function bodies; exclude decorators, dependency
defaults/annotations and exactly the one internal application import. These
tests establish local control-flow/serialization behavior, never auth/DB parity.
"""
import ast
import builtins
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


ROOT = Path(__file__).resolve().parents[1]


class SyntheticHTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__('synthetic HTTP exception')
        self.status_code, self.detail, self.headers = status_code, detail, headers


class AuditUnavailable(Exception):
    pass


def selected_functions(path, names, namespace, *, endpoint=False):
    original = ast.parse(path.read_text('utf-8-sig'))
    selected = [deepcopy(n) for n in original.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in selected} == set(names)
    removed_imports = 0
    for node in selected:
        node.decorator_list = []
        node.returns = None
        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            arg.annotation = None
        if endpoint:
            node.args.defaults = [ast.Constant(None) for _ in node.args.defaults]
            body = []
            for statement in node.body:
                if isinstance(statement, ast.ImportFrom):
                    assert statement.module == 'app.services.ie515_export'
                    assert [n.name for n in statement.names] == ['build_ie515_export', 'check_ie515_document']
                    removed_imports += 1
                else:
                    body.append(statement)
            node.body = body
    module = ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[]))
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(module))
    assert removed_imports == (1 if endpoint else 0)
    exec(compile(module, str(path), 'exec'), namespace)
    return namespace


def leaf(tag, text):
    return {'tag': tag, 'text': text, 'children': []}


class IsolatedIe515Guards(unittest.TestCase):
    def setUp(self):
        self.dataset = {'metadata': {'customs_form_id': 'ex-ie515-3.10', 'declaration_template': {
            'tag': 'Declaration', 'text': '', 'children': [
                {'tag': 'Declarant', 'text': '', 'children': [leaf('identificationNumber', 'SYNTHETIC-EORI')]},
                leaf('syntheticText', 'SYNTHETIC & <X> "quote" \'apostrophe\'\rĄ'),
            ]}}}
        self.before = deepcopy(self.dataset)
        self.events = []; self.validations = []; self.responses = []; self.order = []
        self.audit_fail = False; self.role_allowed = True; self.scope_error = None
        self.build_error = None; self.synthetic_inspect_error = None
        self.validation = {'checked': True, 'valid': True, 'scope': 'IE515_FULL_DOCUMENT',
                           'schema_sha256': {'SYNTHETIC': 'not-a-real-schema-check'}, 'total_issues': 0}
        schema = {'tag': 'Declaration', 'system': False, 'children': [
            {'tag': 'lrn', 'system': True, 'children': []},
            {'tag': 'Declarant', 'system': False, 'children': [
                {'tag': 'identificationNumber', 'system': False, 'children': []}]},
            {'tag': 'syntheticText', 'system': False, 'children': []},
        ]}
        def inspect_stub(*args):
            if self.synthetic_inspect_error is not None:
                raise self.synthetic_inspect_error
            return {}  # Synthetic profile only; no assertion of schema/business validity.
        self.build_namespace = dict(__builtins__=builtins.__dict__, HTTPException=SyntheticHTTPException,
            datetime=datetime, timezone=timezone, uuid4=lambda: 'SYNTHETIC-FIXED-MESSAGE', escape=escape,
            PROFILE='ex-ie515-3.10', SENDER_PATHS={'declarant': '/IE515/Declaration/Declarant/identificationNumber',
                'representative': '/IE515/Declaration/Representative/identificationNumber'},
            _MAX_XML_BYTES=4_000_000, inspect=inspect_stub, profile=lambda _: {'tree': schema},
            ex_xsd_check=SimpleNamespace(NAMESPACE='http://lrmuitine.lt/mdas/IE515.xsd'))
        selected_functions(ROOT/'app/services/ie515_export.py',
            ['_xml_text', '_rows', '_emit', '_sender_identifier', 'build_ie515_export'], self.build_namespace)
        self.db = object(); self.request = object(); self.user = SimpleNamespace(id=11)
        self.payload = SimpleNamespace(sender_role='declarant')
        def scope_stub(db, **kwargs):
            self.assertIs(db, self.db)
            if self.scope_error is not None:
                raise self.scope_error
            return {'record_type': 'EX', 'lrn': 'SYNTHETIC-LRN', 'client_id': 7}, {'dataset_json': self.dataset}
        def build_stub(*args):
            self.order.append('build')
            if self.build_error is not None:
                raise self.build_error
            return self.build_namespace['build_ie515_export'](*args,
                prepared_at=datetime(2026, 10, 17, tzinfo=timezone.utc), message_id='SYNTHETIC-FIXED-MESSAGE')
        def validate_stub(xml):
            self.order.append('synthetic_validation'); self.validations.append(xml)
            return deepcopy(self.validation)
        def audit_stub(**kwargs):
            self.order.append('audit'); self.events.append(deepcopy(kwargs['meta_dict']))
            self.events[-1]['_event_type'] = kwargs['event_type']
            self.assertIs(kwargs['db'], self.db)
            if self.audit_fail:
                raise AuditUnavailable('synthetic audit failure')
        def response_stub(**kwargs):
            self.order.append('response'); self.responses.append(kwargs)
            return SimpleNamespace(**kwargs)
        namespace = dict(__builtins__=builtins.__dict__, HTTPException=SyntheticHTTPException,
            _is_admin_or_manager=lambda _: self.role_allowed, _ensure_dataset_scope_or_404=scope_stub,
            _json_from_maybe_text=lambda value, fallback: value, build_ie515_export=build_stub,
            check_ie515_document=validate_stub, log_event=audit_stub,
            RecordIe515ExportOut=response_stub, hashlib=hashlib)
        selected_functions(ROOT/'app/api/v1/endpoints/records.py', ['export_record_ie515'], namespace, endpoint=True)
        self.export = namespace['export_record_ie515']

    def call(self):
        return self.export(101, 202, self.payload, self.request, self.db, self.user)

    def tearDown(self):
        # All synthetic mutations are confined to one test's in-memory objects.
        self.dataset.clear(); self.dataset.update(deepcopy(self.before))
        self.assertEqual(self.dataset, self.before)
        self.assertEqual(self.build_namespace['_MAX_XML_BYTES'], 4_000_000)

    def test_all_five_entities_and_cr_roundtrip_without_value_mutation(self):
        raw = self.dataset['metadata']['declaration_template']['children'][1]['text']
        result = self.build_namespace['_xml_text'](raw)
        for entity in ['&amp;', '&lt;', '&gt;', '&quot;', '&apos;', '&#13;']:
            self.assertIn(entity, result)
        self.assertEqual(ET.fromstring('<text>'+result+'</text>').text, raw)
        self.assertEqual(self.dataset, self.before)

    def test_success_audits_before_response_and_keeps_saved_data_lrn(self):
        out = self.call()
        root = ET.fromstring(out.xml_text)
        self.assertEqual(root.findtext('Declaration/syntheticText'),
                         self.before['metadata']['declaration_template']['children'][1]['text'])
        self.assertEqual(root.findtext('Declaration/lrn'), 'SYNTHETIC-LRN')
        self.assertEqual(self.dataset, self.before)
        self.assertEqual(self.order, ['build', 'synthetic_validation', 'audit', 'response'])
        self.assertEqual(self.events[0]['_event_type'], 'dataset.ie515_export_generated')
        self.assertEqual(out.xml_sha256, hashlib.sha256(out.xml_text.encode('utf8')).hexdigest())
        self.assertNotIn('xml_text', self.events[0])

    def test_build_http_rejection_is_audited_then_same_exception_rethrown(self):
        error = SyntheticHTTPException(422, 'DO_NOT_AUDIT_RAW_PRIVATE_DETAIL', {'x-synthetic': 'same'})
        self.build_error = error
        with self.assertRaises(SyntheticHTTPException) as raised:
            self.call()
        self.assertIs(raised.exception, error)
        self.assertEqual(raised.exception.headers, {'x-synthetic': 'same'})
        self.assertEqual(self.order, ['build', 'audit'])
        self.assertEqual(self.events[0]['rejection_stage'], 'build')
        self.assertEqual(self.events[0]['build_http_status'], 422)
        self.assertNotIn('DO_NOT_AUDIT', json.dumps(self.events))
        self.assertFalse(self.validations or self.responses)

    def test_actual_xml_control_failure_reaches_rejected_audit(self):
        self.dataset['metadata']['declaration_template']['children'][1]['text'] = 'SYNTHETIC\x00'
        with self.assertRaises(SyntheticHTTPException) as raised:
            self.call()
        self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(self.events[0]['_event_type'], 'dataset.ie515_export_rejected')
        self.assertFalse(self.events[0]['xsd_checked'])
        self.assertIsNone(self.events[0]['xml_size_bytes'])
        self.assertFalse(self.validations or self.responses)

    def test_actual_4m_size_rejection_is_audited_without_xsd_or_response(self):
        # Inspect/profile are synthetic so only the real final UTF8 cap is tested.
        # 800000 ampersands expand to4000000B before the envelope/declaration.
        self.dataset['metadata']['declaration_template']['children'][1]['text'] = '&' * 800_000
        with self.assertRaises(SyntheticHTTPException) as raised:
            self.call()
        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn('dydžio', raised.exception.detail)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.events[0]['_event_type'], 'dataset.ie515_export_rejected')
        self.assertFalse(self.validations or self.responses)

    def test_inspect_dependency_rejection_also_audited(self):
        self.synthetic_inspect_error = SyntheticHTTPException(422, 'synthetic inspect rejection')
        with self.assertRaises(SyntheticHTTPException) as raised:
            self.call()
        self.assertIs(raised.exception, self.synthetic_inspect_error)
        self.assertEqual(self.events[0]['rejection_stage'], 'build')
        self.assertFalse(self.validations or self.responses)

    def test_unexpected_build_error_audited_sanitized_and_not_swallowed(self):
        error = ValueError('DO_NOT_AUDIT_RAW_UNEXPECTED_DETAIL')
        self.build_error = error
        with self.assertRaises(ValueError) as raised:
            self.call()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.events[0]['build_failure_kind'], 'unexpected_error')
        self.assertEqual(self.events[0]['build_http_status'], 500)
        self.assertNotIn('DO_NOT_AUDIT', json.dumps(self.events))
        self.assertFalse(self.responses)

    def test_xsd_invalid_or_unavailable_keeps_existing_no_xml_response(self):
        for checked in [True, False]:
            with self.subTest(checked=checked):
                self.events.clear(); self.responses.clear(); self.validations.clear(); self.order.clear()
                self.validation.update(checked=checked, valid=False, total_issues=1)
                out = self.call()
                self.assertIsNone(out.xml_text); self.assertIsNone(out.xml_sha256)
                self.assertEqual(self.events[0]['_event_type'], 'dataset.ie515_export_rejected')
                self.assertEqual(self.order[-2:], ['audit', 'response'])

    def test_audit_failure_blocks_successful_build_response(self):
        self.audit_fail = True
        with self.assertRaises(AuditUnavailable):
            self.call()
        self.assertFalse(self.responses)
        self.assertEqual(self.dataset, self.before)

    def test_audit_failure_on_build_rejection_cannot_release_xml(self):
        self.audit_fail = True; self.build_error = SyntheticHTTPException(422, 'synthetic')
        with self.assertRaises(AuditUnavailable):
            self.call()
        self.assertEqual(self.order, ['build', 'audit'])
        self.assertFalse(self.validations or self.responses)

    def test_audit_failure_on_xsd_rejection_cannot_return_response(self):
        self.audit_fail = True; self.validation['valid'] = False
        with self.assertRaises(AuditUnavailable):
            self.call()
        self.assertFalse(self.responses)

    def test_access_failures_precede_build_and_export_audit(self):
        self.role_allowed = False
        with self.assertRaises(SyntheticHTTPException) as raised:
            self.call()
        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(self.order, [])
        self.role_allowed = True; error = SyntheticHTTPException(404, 'synthetic scope')
        self.scope_error = error
        with self.assertRaises(SyntheticHTTPException) as raised:
            self.call()
        self.assertIs(raised.exception, error)
        self.assertFalse(self.order or self.events or self.responses)


if __name__ == '__main__':
    unittest.main(verbosity=2)
