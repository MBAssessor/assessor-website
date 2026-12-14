"""Private PG13 register and canonical 30-element integration acceptance."""
from copy import deepcopy
from uuid import uuid4
import json
import threading
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, text

from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods_locations as register, customs_locations as locations, shipment
from app.models import OrderDraft, User, Role
from app.models.system_setting import SystemSetting
import test_customs_locations as fixtures
import test_document_shipment_save as save_fixtures

CODE = 'LTBY24VM00202'
MAPPING = {'type_of_location': 'C', 'qualifier_of_identification': 'Y', 'authorisation_number': CODE}


def entry(**updates):
    result = {'entry_id': str(uuid4()), 'code': CODE, 'name': 'PAUKŠTYNAS MB ASSESSOR',
              'address': 'GAMYKLOS g. 27, RUDAMINOS k., VILNIAUS RAJ.',
              'authorisation': '', 'number': '', 'sender_authorisation': '', 'active': True,
              'goods_value': deepcopy(MAPPING),
              'mapping_evidence': 'Private fixture: exact source XML mapping C/Y/full authorisationNumber; not inferred from code prefix'}
    result.update(updates)
    return result


def request(item=None, revision=0):
    return {'request_id': str(uuid4()), 'expected_revision': revision, 'entry': item or entry(),
            'reason': 'Private fixture operator register review', 'reviewed': True}


def choose(state, candidate):
    return {'request_id': str(uuid4()), 'expected_revision': state['revision'],
            'expected_source_fingerprint': state['source_fingerprint'],
            'expected_settings_revision': state['settings_revision'], 'context': state['context'],
            'choices': [{'target': 'goods_location', 'value': candidate['value'],
                         'source': {'kind': 'candidate', 'candidate_id': candidate['candidate_id']},
                         'reason': 'Private fixture exact register selection', 'replace': False}], 'reviewed': True}


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.LocationsTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx

    def snapshot(self):
        with self.fx.sessions() as db:
            return (deepcopy(db.get(OrderDraft, 1).extracted_data),
                    db.execute(text('select count(*) from system_settings')).scalar_one(),
                    db.execute(text('select count(*) from audit_log')).scalar_one())

    def test_empty_register_reads_do_not_seed_or_change_legacy_fingerprint(self):
        before = self.snapshot(); fp = locations.inspect_locations(1, 1)['source_fingerprint']
        result = register.inspect_places(1, 1)
        self.assertEqual(result['entries'], []); self.assertEqual(result['revision'], 0)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(locations.inspect_locations(1, 1)['source_fingerprint'], fp)
        with self.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            source = locations.preview.inspect_register_in_session(db, draft_id=1, actor_user_id=1)
            context = locations.Context().model_dump(mode='json')
            _, bindings = locations._context_sources(db, draft, docs, client, context)
            self.assertEqual(fp, packages._digest({'source': source['source_fingerprint'], 'sources': bindings, 'context': context}))

    def test_save_replay_preserves_whole_code_blank_columns_and_single_audit(self):
        before = self.snapshot(); body = request(); first = register.save_place(1, 1, body)
        stored = first['entries'][0]
        self.assertEqual(stored['code'], CODE); self.assertEqual(stored['goods_value'], MAPPING)
        self.assertEqual(stored['authorisation'], ''); self.assertEqual(stored['number'], '')
        self.assertEqual(stored['mapping_status'], 'reviewed'); self.assertFalse(first['official_authorisations_verified'])
        after = self.snapshot(); self.assertEqual(after[0], before[0]); self.assertEqual(after[2], before[2] + 1)
        replay = register.save_place(1, 1, body)
        self.assertTrue(replay['replayed']); self.assertEqual(replay['operation_receipt'], first['operation_receipt'])
        self.assertEqual(after, self.snapshot())

    def test_basic_operator_entry_stays_todo_and_is_not_a_declaration_candidate(self):
        body = request(entry(goods_value=None, mapping_evidence=''))
        saved = register.save_place(1, 1, body)
        self.assertEqual(saved['entries'][0]['mapping_status'], 'TODO')
        self.assertFalse(any(c['source']['kind'] == 'goods_location_register' for c in locations.inspect_locations(1, 1)['candidates']))

    def test_duplicate_code_and_stale_revision_never_overwrite_existing_entry(self):
        body = request(); register.save_place(1, 1, body); before = self.snapshot()
        for bad in [request(entry(), 1), request(entry(code='OTHER-CODE'), 0)]:
            with self.assertRaises(packages.DeclarationAttachmentConflictError): register.save_place(1, 1, bad)
            self.assertEqual(before, self.snapshot())

    def test_edit_preserves_earlier_event_and_deactivate_is_not_delete(self):
        body = request(); register.save_place(1, 1, body)
        with self.fx.sessions() as db:
            initial = deepcopy(db.get(SystemSetting, register._key(1)).value_json['entries'][0])
        changed = deepcopy(body['entry']); changed['name'] = 'Operator clarified name'
        register.save_place(1, 1, request(changed, 1))
        changed['active'] = False; inactive = register.save_place(1, 1, request(changed, 2))
        self.assertEqual(len(inactive['entries']), 1); self.assertFalse(inactive['entries'][0]['active'])
        self.assertEqual(len(inactive['history']), 3)
        with self.fx.sessions() as db: self.assertEqual(db.get(SystemSetting, register._key(1)).value_json['entries'][0], initial)
        self.assertFalse(any(c['source']['kind'] == 'goods_location_register' for c in locations.inspect_locations(1, 1)['candidates']))

    def test_registry_selection_copies_only_exact_30_mapping_and_stales_after_edit(self):
        body = request(); register.save_place(1, 1, body)
        state = locations.inspect_locations(1, 1)
        candidate = next(c for c in state['candidates'] if c['source']['kind'] == 'goods_location_register')
        saved = locations.apply_locations(1, 1, choose(state, candidate))
        self.assertEqual(set(saved['selected']), {'goods_location'})
        self.assertEqual(saved['selected']['goods_location']['value'], MAPPING)
        self.assertEqual(saved['selected']['goods_location']['source']['code'], CODE)
        self.assertEqual(saved['selected']['goods_location']['value']['type_of_location'], 'C')
        changed = deepcopy(body['entry']); changed['name'] = 'Changed operator record'
        register.save_place(1, 1, request(changed, 1))
        self.assertFalse(locations.inspect_locations(1, 1)['source_current'])

    def test_old_candidate_or_deactivated_entry_cannot_be_selected(self):
        body = request(); register.save_place(1, 1, body); state = locations.inspect_locations(1, 1)
        candidate = next(c for c in state['candidates'] if c['source']['kind'] == 'goods_location_register')
        old = choose(state, candidate); changed = deepcopy(body['entry']); changed['active'] = False
        register.save_place(1, 1, request(changed, 1))
        with self.assertRaises(packages.DeclarationAttachmentConflictError): locations.apply_locations(1, 1, old)
        fresh = locations.inspect_locations(1, 1); old['expected_source_fingerprint'] = fresh['source_fingerprint']
        with self.assertRaises(packages.DeclarationAttachmentConflictError): locations.apply_locations(1, 1, old)
        self.assertEqual(fresh['revision'], 0)

    def test_old_exact_location_replay_survives_new_register_without_mutating_old_history(self):
        body = self.base.payload(); first = locations.apply_locations(1, 1, body)
        with self.fx.sessions() as db: old = deepcopy(db.get(OrderDraft, 1).extracted_data[locations.KEY])
        register.save_place(1, 1, request())
        replay = locations.apply_locations(1, 1, body)
        self.assertTrue(replay['replayed']); self.assertFalse(replay['source_current'])
        self.assertEqual(first['operation_receipt'], replay['operation_receipt'])
        with self.fx.sessions() as db: self.assertEqual(db.get(OrderDraft, 1).extracted_data[locations.KEY], old)

    def test_tampered_reused_uuid_is_rejected_without_a_second_write(self):
        body = request(); register.save_place(1, 1, body); before = self.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError): register.save_place(1, 1, {**body, 'reason': 'Another intent'})
        self.assertEqual(before, self.snapshot())

    def test_audit_failure_rolls_back_registry_and_preserves_draft(self):
        before = self.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('private audit failure')):
            with self.assertRaises(RuntimeError): register.save_place(1, 1, request())
        self.assertEqual(before, self.snapshot()); self.assertEqual(register.inspect_places(1, 1)['revision'], 0)

    def test_operator_manager_can_maintain_own_client_register_but_foreign_actor_cannot(self):
        with self.fx.sessions() as db:
            role = db.scalar(select(Role).order_by(Role.id).limit(1)); role.name = 'manager'; db.commit()
        self.assertTrue(register.inspect_places(1, 1)['can_edit'])
        self.assertEqual(register.save_place(1, 1, request())['revision'], 1)
        for call in [lambda: register.inspect_places(1, 2), lambda: register.save_place(1, 2, request())]:
            with self.assertRaises(packages.DeclarationAttachmentAccessError): call()

    def test_strict_mapping_and_review_validation_does_not_guess_from_code(self):
        before = self.snapshot()
        invalid = [request(entry(code='ltby24vm00202')), request(entry(goods_value={'authorisation_number': CODE})),
                   request(entry(mapping_evidence='')), {**request(), 'reviewed': 1}, request(entry(name='bad\u202ename'))]
        for bad in invalid:
            with self.assertRaises((ValueError, ValidationError)): register.save_place(1, 1, bad)
            self.assertEqual(before, self.snapshot())

    def test_anonymous_no_store_and_same_origin_save_gate(self):
        app = FastAPI(); app.include_router(router, prefix='/api/admin/order_drafts')
        path = '/api/admin/order_drafts/1/document_register/goods_locations'
        with TestClient(app) as client:
            for response in [client.get(path), client.post(path + '/save', json=request())]:
                self.assertEqual(response.status_code, 401); self.assertEqual(response.headers['cache-control'], 'no-store')
        with self.fx.sessions() as db:
            actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
        app.dependency_overrides[get_current_user] = lambda: actor
        with TestClient(app) as client:
            self.assertEqual(client.post(path + '/save', json=request()).status_code, 403)
            response = client.post(path + '/save', json=request(), headers={'Origin': 'http://testserver', 'X-Document-Register-Action': 'goods_locations_save'})
            self.assertEqual(response.status_code, 200, response.text)

    def test_client_register_lock_serializes_operator_on_another_draft(self):
        if self.fx.engine.dialect.name != 'postgresql': self.skipTest('Private PG13 advisory-lock acceptance')
        with self.fx.sessions() as db:
            db.add(OrderDraft(id=77, status='draft', extracted_data={'client_id': 1})); db.commit()
        entered = threading.Event(); finished = threading.Event(); errors = []; body = request()
        def writer():
            try: entered.set(); register.save_place(77, 1, body)
            except Exception as exc: errors.append(exc)
            finally: finished.set()
        with self.fx.sessions() as db:
            locations._lock_settings(db, 1)
            worker = threading.Thread(target=writer); worker.start(); self.assertTrue(entered.wait(5))
            self.assertFalse(finished.wait(.3)); db.commit()
        self.assertTrue(finished.wait(10)); worker.join(1); self.assertEqual(errors, [])
        self.assertEqual(register.inspect_places(1, 1)['revision'], 1)


class RegistrySaveTests(unittest.TestCase):
    def setUp(self):
        self.base = save_fixtures.ShipmentSaveTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx; SystemSetting.__table__.create(self.fx.engine, checkfirst=True)
        self.registry_request = request(); register.save_place(1, 1, self.registry_request)
        state = locations.inspect_locations(1, 1)
        candidate = next(c for c in state['candidates'] if c['source']['kind'] == 'goods_location_register')
        locations.apply_locations(1, 1, choose(state, candidate))
        self.proposal = shipment.build_shipment_proposal(1, 1, {'expected_revision': 1, 'reviewed': True})
        reference = {**self.base.reference, 'expected_proposal_fingerprint': self.proposal['proposal_fingerprint']}
        self.payload = save_fixtures.api.CustomsFormIn.model_validate({**self.base.payload.model_dump(exclude_unset=True), 'declaration': self.proposal['declaration'], 'preparation_source': reference})

    def test_canonical_form_save_preserves_full_authorisation_and_register_provenance(self):
        paths = {f['path']: f['value'] for f in self.proposal['location_fields']}
        prefix = 'Declaration/GoodsShipment/Consignment/LocationOfGoods/'
        self.assertEqual(paths[prefix + 'typeOfLocation'], 'C')
        self.assertEqual(paths[prefix + 'qualifierOfIdentification'], 'Y')
        self.assertEqual(paths[prefix + 'authorisationNumber'], CODE)
        self.assertFalse(any('CustomsOfficeOf' in path for path in paths))
        with self.fx.sessions() as db:
            self.base.save(db, self.payload)
            data = json.loads(db.execute(text('select dataset_json from record_datasets')).scalar_one())
            fields = data['metadata']['preparation_source_v1']['document_register_shipment']['customs_locations']['fields']
            self.assertTrue(all(f['choice']['source']['kind'] == 'goods_location_register' for f in fields))
            self.assertTrue(self.base.save(db, self.payload)['replayed'])
            self.assertEqual(db.execute(text('select count(*) from records')).scalar_one(), 1)

    def test_registry_edit_or_deactivation_rejects_old_form_before_any_record_write(self):
        changed = deepcopy(self.registry_request['entry']); changed['active'] = False
        register.save_place(1, 1, request(changed, 1))
        with self.fx.sessions() as db:
            with self.assertRaises(HTTPException) as error: self.base.save(db, self.payload)
            self.assertEqual(error.exception.status_code, 409); db.rollback()
            self.assertEqual(db.execute(text('select count(*) from records')).scalar_one(), 0)


if __name__ == '__main__':
    unittest.main()
