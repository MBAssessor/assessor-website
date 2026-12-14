"""Private receipt builders retain the prior public v1/v2/v3 byte contract."""
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import tarfile
import types
import unittest

from sqlalchemy.orm import Session

from app.domain.preparation import description_links as links
from app.domain.preparation import description_revision_binding as revision_binding
from app.domain.preparation import description_context_binding as context_binding
from app.domain.preparation import description_revision_links as revision_links
from app.domain.preparation import description_context_links as context_links
from app.domain.preparation import description_sources as sources
import test_preparation_description_links as link_fixtures
import test_preparation_description_context_links as context_fixtures


_BASELINE_NAME = 'description-source-observation-r1-20261020.tar'
_MODULES = {
    'description_links': '066991932f970429d0b6c691ecd5a8736ab9f5d5ae500ce93aef97304f94b1ef',
    'description_revision_binding': '8b37658d0800165d21c767005b4ac6694ef6e247f087901d7b95e2e1a6be9368',
    'description_context_binding': '5ea35515c12621d11ba0433dfe2e24a17b834e23e30c488361454f6d296e5dfc',
    'description_revision_links': '003675962cb14bb24b712eb64379b1810a9d3e93e18a135cb182413af82aa9c2',
    'description_context_links': 'f3fe2a42dfd19b4af45ceb8cb0446033ff7d72b20c115e79c529836c8af27423',
}


def _pinned_modules():
    value = os.environ.get('DESCRIPTION_LINK_BUILDERS_BASELINE_TAR')
    if not value:
        return None
    path = Path(value)
    if (not path.is_absolute() or path.name != _BASELINE_NAME
            or path.parent.name != '.local' or not path.is_file()):
        raise AssertionError('invalid pinned link builder baseline path')
    result = {}
    with tarfile.open(path, 'r') as archive:
        for name, expected in _MODULES.items():
            member_name = f'backend/app/domain/preparation/{name}.py'
            member = archive.getmember(member_name)
            if not member.isfile() or member.size > 100_000:
                raise AssertionError('invalid pinned link builder member')
            source = archive.extractfile(member).read()
            if hashlib.sha256(source).hexdigest() != expected:
                raise AssertionError('pinned link builder baseline changed')
            module = types.ModuleType(f'app.domain.preparation._pinned_{name}')
            module.__package__ = 'app.domain.preparation'
            exec(compile(source, member_name, 'exec'), module.__dict__)
            result[name] = module
    return result


class DescriptionLinkBuilderTests(unittest.TestCase):
    def test_pure_builders_copy_inputs_and_keep_false_flags(self):
        content = {'contract_version': 1, 'receipt_sha256': 'a' * 64,
                   'document_id': 3, 'location': {'kind': 'extraction_text', 'start': 0, 'end': 5}}
        report = {'dataset_id': 2, 'dataset_sha256': 'b' * 64, 'fingerprint': 'c' * 64}
        target = {'goods_item_number': 1, 'target_sha256': 'd' * 64,
                  'path': '/Declaration/GoodsShipment[1]/GoodsItem[1]'}
        v1 = links._build_description_link_preview(
            draft_id=1, record_id=4, report=report, target=target,
            property='material', attribute=None, claimed_source_kind='manufacturer_spec',
            content=content)
        row = {'schema_oid': 11, 'database_oid': 12, 'source_oid': 13,
               'id': 14, 'token': 'synthetic-token'}
        revision = {'epoch': 1, 'insertion_revision': 1, 'revision': 2}
        catalog = {'snapshot_sha256': 'e' * 64}
        bound = revision_binding._build_description_revision_binding(
            schema='synthetic', content=content, row=row, revision=revision, catalog=catalog)
        v2 = revision_links._build_revision_link_preview(preview=v1, bound=bound)
        schema_row = {'database_oid': 12, 'schema_oid': 11}
        oids = {'draft_documents': 15, 'inbound_message_attachments': 16,
                'order_documents': 17}
        identity = {'draft_id': 1, 'document_id': 3}
        observations = [{'source_table': 'draft_documents', 'revision': 2}]
        context = context_binding._build_description_context_binding(
            schema='synthetic', content=content, schema_row=schema_row,
            relation_oids=oids, link_identity=identity,
            context_observations=observations)
        v3 = context_links._build_context_link_preview(preview=v2, context=context)
        original = deepcopy(v3)
        content['location']['start'] = 99
        target['path'] = 'changed'
        observations[0]['revision'] = 3
        v2['content']['location']['start'] = 99
        self.assertEqual(v3, original)
        self.assertEqual(v1['fingerprint'], sources.artifact_digest(
            {key: value for key, value in v1.items() if key != 'fingerprint'}))
        self.assertEqual(v3['fingerprint'], sources.artifact_digest(
            {key: value for key, value in v3.items() if key != 'fingerprint'}))
        self.assertEqual(bound['receipt_sha256'], sources.artifact_digest(bound['receipt']))
        self.assertEqual(context['receipt_sha256'], sources.artifact_digest(context['receipt']))
        for item in (v1, v2, v3):
            for flag in ('changed', 'same_item_verified', 'source_role_verified',
                         'semantic_fact_verified', 'source_evidence_verified', 'approved',
                         'eligible_for_mapping', 'business_rules_checked',
                         'ready_for_submission', 'handoff_available'):
                self.assertIs(item[flag], False)

    def test_actual_v1_public_result_matches_pinned_old_module(self):
        fixture = link_fixtures.DescriptionLinkTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        baseline = _pinned_modules()
        with fixture.fixture.sessions() as db:
            actual = links.preview_description_link_in_session(
                db, 1, 1, fixture.record_id, fixture.payload)
            if baseline:
                old = baseline['description_links'].preview_description_link_in_session(
                    db, 1, 1, fixture.record_id, fixture.payload)
                self.assertEqual(actual, old)
        self.assertEqual(actual['fingerprint'], sources.artifact_digest(
            {key: value for key, value in actual.items() if key != 'fingerprint'}))

    @unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
    def test_actual_v1_v2_v3_and_binders_match_pinned_old_modules(self):
        baseline = _pinned_modules()
        self.assertIsNotNone(baseline, 'pinned prior-source tar required for PG equivalence')
        fixture = context_fixtures.ContextLinkTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source = fixture.helper.payload
        v3_payload = fixture.payload
        v2_payload = {key: value for key, value in v3_payload.items()
                      if key != 'expected_context_receipt_sha256'}
        v2_payload['contract_version'] = 2
        v1_payload = {key: value for key, value in v2_payload.items()
                      if key not in {'contract_version', 'expected_revision_receipt_sha256'}}
        with Session(fixture.base.app_engine) as db:
            current_v1 = links.preview_description_link_in_session(
                db, 1, 1, fixture.record_id, v1_payload)
            old_v1 = baseline['description_links'].preview_description_link_in_session(
                db, 1, 1, fixture.record_id, v1_payload)
            self.assertEqual(current_v1, old_v1)
            current_revision = revision_binding.bind_description_revision_in_session(
                db, schema=fixture.schema, draft_id=1, actor_user_id=1, payload=source)
            old_revision = baseline['description_revision_binding'].bind_description_revision_in_session(
                db, schema=fixture.schema, draft_id=1, actor_user_id=1, payload=source)
            self.assertEqual(current_revision, old_revision)
            current_context = context_binding.bind_description_context_in_session(
                db, schema=fixture.schema, draft_id=1, actor_user_id=1, payload=source)
            old_context = baseline['description_context_binding'].bind_description_context_in_session(
                db, schema=fixture.schema, draft_id=1, actor_user_id=1, payload=source)
            self.assertEqual(current_context, old_context)
            current_v2 = revision_links.preview_revision_description_link_in_session(
                db, schema=fixture.schema, draft_id=1, actor_id=1,
                record_id=fixture.record_id, payload=v2_payload)
            old_v2 = baseline['description_revision_links'].preview_revision_description_link_in_session(
                db, schema=fixture.schema, draft_id=1, actor_id=1,
                record_id=fixture.record_id, payload=v2_payload)
            self.assertEqual(current_v2, old_v2)
            current_v3 = context_links.preview_context_description_link_in_session(
                db, schema=fixture.schema, draft_id=1, actor_id=1,
                record_id=fixture.record_id, payload=v3_payload)
            old_v3 = baseline['description_context_links'].preview_context_description_link_in_session(
                db, schema=fixture.schema, draft_id=1, actor_id=1,
                record_id=fixture.record_id, payload=v3_payload)
            self.assertEqual(current_v3, old_v3)


if __name__ == '__main__':
    unittest.main()
