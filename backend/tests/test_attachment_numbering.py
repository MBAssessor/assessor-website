from copy import deepcopy
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import json
from app.domain.declarations.attachment_schemas import AttachmentPlanIn
from app.domain.declarations import attachment_numbering as numbering, attachment_packager as packages
import test_attachment_packages as fixtures


def reference(number, identity, code='C657', kind='supporting', pages=None):
    return {'kind':kind,'logical_type':'TEST','code':code,'number':number,
            'files':[{'document_id':identity,'pages':pages or [1]}]}


class NumberingTests(unittest.TestCase):
    def plan(self, refs):
        return AttachmentPlanIn.model_validate({'declaration_version':'test','references':refs})

    def test_reviewed_ordinary_types_originals_and_stable_reordered_identity(self):
        for kind,code in [('supporting','C657'),('supporting','N325'),('transport','N730'),('transport','N740')]:
            rows=[reference('PAPER',2,code,kind),reference('PAPER',1,code,kind)]
            plan=self.plan(rows);before=deepcopy(plan.model_dump())
            self.assertEqual(numbering.submission_numbers(plan),['PAPER-2','PAPER-1'])
            self.assertEqual(plan.model_dump(),before)
            reordered=self.plan(list(reversed(rows)))
            self.assertEqual(numbering.submission_numbers(reordered),['PAPER-1','PAPER-2'])

    def test_B_N_export_projection_waits_for_verified_Avilda_policy(self):
        for kind,code in [('transport','N740'),('supporting','N325'),('supporting','N380')]:
            plan=self.plan([reference('B/N',1,code,kind)])
            with self.assertRaisesRegex(ValueError,'numberless_imdas_projection_requires_review'):
                numbering.submission_numbers(plan)
            self.assertEqual(plan.references[0].number,'B/N')

    def test_verified_Avilda_N730_B_N_is_literal_and_not_automatic_zero(self):
        plan=self.plan([reference('B/N',1,'N730','transport')])
        self.assertEqual(numbering.submission_numbers(plan),['B/N'])
        self.assertEqual(plan.references[0].number,'B/N')
        self.assertEqual(numbering.numbering_map(plan)[0]['projection_reason'],'verified_Avilda_N730_numberless_literal')
        duplicate=self.plan([reference('B/N',1,'N730','transport'),reference('B/N',2,'N730','transport')])
        with self.assertRaisesRegex(ValueError,'numberless_duplicate_projection_requires_review'):
            numbering.submission_numbers(duplicate)

    def test_unknown_OCR_and_unreviewed_policy_do_not_become_zero(self):
        for marker in ('TODO','UNKNOWN','NEŽINOMA','?'):
            with self.assertRaisesRegex(ValueError,'unresolved'):
                numbering.submission_numbers(self.plan([reference(marker,1)]))
        with self.assertRaisesRegex(ValueError,'requires_review'):
            numbering.submission_numbers(self.plan([reference('B/N',1,'ABCD')]))
        with self.assertRaisesRegex(ValueError,'policy_review'):
            numbering.submission_numbers(self.plan([reference('A',1,'ABCD'),reference('A',2,'ABCD')]))

    def test_zero_collisions_never_produce_fake_zero_suffix(self):
        for originals in [('0','0'),('x'*71,'y'*72)]:
            plan=self.plan([reference(originals[0],1),reference(originals[1],2)])
            with self.assertRaisesRegex(ValueError,'zero_reference_collision'):
                numbering.submission_numbers(plan)
            self.assertEqual([r.number for r in plan.references],list(originals))

    def test_overlong_original_maps_to_zero_not_truncation(self):
        plan=self.plan([reference('X'*71,1)])
        self.assertEqual(numbering.submission_numbers(plan),['0'])
        self.assertEqual(plan.references[0].number,'X'*71)

    def test_structured_identifiers_preserved_and_never_suffixed(self):
        examples={'C644':'COI.LT.2026.1234567/12','N853':'CHEDP.LT.2026.1234567R',
                  'L100':'IMP-ABCD-AB12-2026-12345678','E013':'EXP-ABCD-AB12-2026-12345678',
                  'L049':'ICGL.LT.2026.1234567','C085':'CHEDPP.LT.2026.1234567',
                  'C640':'CHEDA.LT.2026.1234567R','C678':'CHEDD.LT.2026.1234567V','C646':'NOA.LT.2026.1234567'}
        for code,number in examples.items():
            self.assertEqual(numbering.submission_numbers(self.plan([reference(number,1,code)])),[number])
            for invalid in ['B/N',number+'-1']:
                with self.assertRaisesRegex(ValueError,'structured_reference_number'):
                    numbering.submission_numbers(self.plan([reference(invalid,1,code)]))
            with self.assertRaisesRegex(ValueError,'structured_reference_duplicate'):
                numbering.submission_numbers(self.plan([reference(number,1,code),reference(number,2,code)]))

    def test_additional_external_ID_and_unknown_policy_are_not_rewritten(self):
        number='CBAM-LT-2026-ABC12345678901'
        self.assertEqual(numbering.submission_numbers(self.plan([reference(number,1,'Y128','additional')])),[number])
        with self.assertRaisesRegex(ValueError,'structured_reference_duplicate'):
            numbering.submission_numbers(self.plan([reference(number,1,'Y128','additional'),reference(number,2,'Y128','additional')]))

    def test_existing_suffix_is_reserved_and_codes_are_separate(self):
        plan=self.plan([reference('A',1),reference('A',2),reference('A-1',3),reference('A',4,'N380')])
        self.assertEqual(numbering.submission_numbers(plan),['A-2','A-3','A-1','A'])

    def test_long_number_fails_without_truncation(self):
        for size,success in [(68,True),(69,False),(70,False)]:
            plan=self.plan([reference('X'*size,1),reference('X'*size,2)])
            if success:self.assertEqual(len(numbering.submission_numbers(plan)[0]),70)
            else:
                with self.assertRaisesRegex(ValueError,'exceeds_limit'):numbering.submission_numbers(plan)

    def test_repeated_source_rejected_but_distinct_segments_preserved(self):
        plan=self.plan([reference('A',1),reference('A',1)])
        with self.assertRaisesRegex(ValueError,'same_source'):numbering.submission_numbers(plan)
        plan=self.plan([reference('A',1,pages=[1]),reference('A',1,pages=[2])])
        self.assertEqual(numbering.submission_numbers(plan),['A-1','A-2'])


class NumberingPGTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)

    def payload(self):
        return {'declaration_version':'test','references':[
            reference('SAME',1,pages=[1]),reference('SAME',1,pages=[2])],'excluded':[]}

    def test_save_manifest_originals_aliases_audit_retry_and_CAS(self):
        data=self.payload();before=deepcopy(data)
        result=packages.save_attachment_plan(1,1,data)
        self.assertEqual(data,before)
        self.assertEqual([r['number'] for r in result['selection']['references']],['SAME','SAME'])
        self.assertEqual([r['submission_number'] for r in result['submission_numbering']],['SAME-1','SAME-2'])
        replay=packages.save_attachment_plan(1,1,data,expected_fingerprint=result['fingerprint'])
        self.assertEqual(replay['fingerprint'],result['fingerprint'])
        packages.build_declaration_attachment_package(1,1)
        path=packages.get_declaration_attachment_package_path(1,1)
        with ZipFile(path) as archive:manifest=json.loads(archive.read('manifest.json'))
        self.assertEqual([r['number'] for r in manifest['references']],['SAME','SAME'])
        self.assertEqual([r['number'] for r in manifest['submission_references']],['SAME-1','SAME-2'])
        self.assertEqual(manifest['submission_numbering'],result['submission_numbering'])
        from app.domain.preparation.attachment_preflight import _manifest_sha
        with self.fx.sessions() as db:
            draft,docs,_=packages._context(db,1,1);stored,plan=packages._plan(draft,docs)
            current_data=packages._snapshot(draft,docs)['data']
        self.assertEqual(len(_manifest_sha(path,stored,plan,1,1,current_data)),64)
        corrupt=self.fx.root/'synthetic-manifest-tamper.zip'
        manifest['submission_references'][0]['number']='WRONG'
        with ZipFile(corrupt,'w') as archive:archive.writestr('manifest.json',json.dumps(manifest))
        with self.assertRaisesRegex(ValueError,'submission_numbering_mismatch'):
            _manifest_sha(corrupt,stored,plan,1,1,current_data)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            packages.save_attachment_plan(1,1,data,expected_fingerprint='0'*64)
        from app.models import AuditLog
        with self.fx.sessions() as db:
            event=db.query(AuditLog).filter(AuditLog.event_type=='declaration_attachment_plan_saved').one()
            self.assertEqual(json.loads(event.meta_json)['submission_numbering'],result['submission_numbering'])
        manifest['submission_numbering_policy']='document_submission_suffix_v1'
        with ZipFile(path,'w') as archive:archive.writestr('manifest.json',json.dumps(manifest))
        with patch.object(packages,'verify_clean_package',side_effect=AssertionError('must reject before scan')):
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as stale:
                packages.get_declaration_attachment_package_path(1,1)
        self.assertIn('package_manifest_or_numbering_requires_review',stale.exception.errors)


    def test_duplicate_same_source_and_long_alias_do_not_write(self):
        for rows,error in [([reference('A',1),reference('A',1)],'duplicate_reference_same_source'),
                           ([reference('X'*69,1,pages=[1]),reference('X'*69,1,pages=[2])],'submission_number_suffix_exceeds_limit')]:
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
                packages.save_attachment_plan(1,1,{'declaration_version':'test','references':rows})
            self.assertIn(error,caught.exception.errors)
            self.assertEqual(packages.get_attachment_plan(1,1)['state'],'unplanned')

    def test_audit_failure_rolls_back_original_selection_and_aliases(self):
        with patch.object(packages,'log_event_system',side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):packages.save_attachment_plan(1,1,self.payload())
        self.assertEqual(packages.get_attachment_plan(1,1)['state'],'unplanned')

    def test_overlong_plan_preserves_original_and_audits_zero_projection(self):
        payload={'declaration_version':'test','references':[reference('X'*71,1,'N730','transport')],'excluded':[]}
        result=packages.save_attachment_plan(1,1,payload)
        self.assertEqual(result['selection']['references'][0]['number'],'X'*71)
        self.assertEqual(result['submission_numbering'][0]['submission_number'],'0')
        from app.models import AuditLog
        with self.fx.sessions() as db:
            audit=db.query(AuditLog).filter(AuditLog.event_type=='declaration_attachment_plan_saved').one()
            self.assertEqual(json.loads(audit.meta_json)['submission_numbering'][0]['original_number'],'X'*71)
        replay=packages.save_attachment_plan(1,1,payload,expected_fingerprint=result['fingerprint'])
        self.assertEqual(replay['fingerprint'],result['fingerprint'])

    def test_verified_N730_B_N_plan_and_manifest_preserve_literal(self):
        payload={'declaration_version':'test','references':[reference('B/N',1,'N730','transport')],'excluded':[]}
        result=packages.save_attachment_plan(1,1,payload)
        self.assertEqual(result['selection']['references'][0]['number'],'B/N')
        self.assertEqual(result['submission_numbering'][0]['submission_number'],'B/N')
        packages.build_declaration_attachment_package(1,1)
        path=packages.get_declaration_attachment_package_path(1,1)
        with ZipFile(path) as archive:manifest=json.loads(archive.read('manifest.json'))
        self.assertEqual(manifest['references'][0]['number'],'B/N')

    def test_B_N_collision_and_structured_duplicate_do_not_write_partial_plan(self):
        for refs in [[reference('B/N',1,pages=[1]),reference('B/N',1,pages=[2])],
                     [reference('COI.LT.2026.1234567',1,'C644',pages=[1]),reference('COI.LT.2026.1234567',1,'C644',pages=[2])]]:
            with self.assertRaises(packages.DeclarationAttachmentValidationError):
                packages.save_attachment_plan(1,1,{'declaration_version':'test','references':refs})
            self.assertEqual(packages.get_attachment_plan(1,1)['state'],'unplanned')


class NumberingReferenceApplyPGTests(unittest.TestCase):
    def test_N730_B_N_and_aliases_reach_saved_XML_tree_and_presence_checks(self):
        from uuid import uuid4
        import test_preparation_reference_proposal as fixtures_proposal
        from app.domain.preparation import reference_apply, record_adapter, attachment_preflight
        from sqlalchemy import text
        helper=fixtures_proposal.PreparationReferenceProposalTests();helper.setUp()
        self.addCleanup(helper.doCleanups)
        plan=deepcopy(helper.selection)
        plan['references'][0]['number']='B/N'
        invoice=plan['references'][1]
        other=deepcopy(invoice);other['files'][0]['pages']=[3]
        plan['references'].append(other)
        helper.plan_state=packages.save_attachment_plan(1,1,plan,expected_fingerprint=helper.plan_state['fingerprint'])
        placements=[{'reference_index':i,'parent_path':'/Declaration/GoodsShipment[1]/GoodsItem[1]' if i==1 else '/Declaration/GoodsShipment[1]'} for i in (1,2,4)]
        report=helper.preflight();request=helper.payload(placements,report)
        preview=helper.preview(payload=request)
        self.assertEqual([r['number'] for r in preview['placements']],['B/N','SYN-INV-1','SYN-INV-2'])
        self.assertEqual([r['state'] for r in preview['placements']],['would_add','would_add','would_add'])
        result=reference_apply.apply_reference_proposal(1,1,helper.record_id,**request,
            expected_proposal_fingerprint=preview['proposal_fingerprint'],request_id=str(uuid4()),
            reviewed_placements=True,reason='Synthetic reviewed submission aliases, originals preserved.')
        self.assertTrue(result['changed'])
        with helper.fixture.sessions() as db:
            raw=db.execute(text('select dataset_json from record_datasets where id=:id'),{'id':result['dataset_id']}).scalar_one()
        data=json.loads(raw) if isinstance(raw,str) else raw
        occurrences=record_adapter.reference_occurrences(data['metadata']['declaration_template'])
        self.assertTrue({'B/N','SYN-INV-1','SYN-INV-2'} <= {r['number'] for r in occurrences})
        state=packages.get_attachment_plan(1,1)
        self.assertEqual([r['number'] for r in state['selection']['references'] if r['code']=='N380'],['SYN-INV','SYN-INV'])
        self.assertEqual(state['selection']['references'][0]['number'],'B/N')
        preflight=helper.preflight()['attachment_preflight']
        self.assertFalse(any(r['code']=='N380' for r in preflight['comparison']['missing_in_form']))
