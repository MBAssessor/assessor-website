import copy,json,unittest
from uuid import uuid4
from sqlalchemy import text
from fastapi import HTTPException
from test_record_templates import TestTemplates
from test_records_api import _request,_User,_Role
from app.services.customs_forms import profile,profiles,blank,inspect
from app.api.v1.endpoints.record_templates import (CustomsFormIn,CustomsFormEdit,CustomsMessageIn,save_customs_form,edit_customs_form,
    get_template_draft,start_record_form,save_customs_message,customs_messages,preview,copy_archive_template,ArchiveCopyIn)

class TestCustomsForms(TestTemplates):
    def create_form(self,db,fid='ex-ie515-3.10'):
        p=CustomsFormIn(profile_id=fid,request_id=uuid4(),declaration=blank(profile(fid)['tree']))
        out=save_customs_form(p,_request(),db,self.admin)
        return out,get_template_draft(out['id'],db,self.admin),p

    def test_all_catalog_schemas_construct_blank_drafts(self):
        self.assertEqual(len(profiles()),177)
        for p in profiles():
            with self.subTest(p=p['id']):
                spec=profile(p['id']);draft=blank(spec['tree']);report=inspect(p['id'],draft)
                self.assertFalse(report['ready_for_submission']);self.assertFalse(report['business_rules_checked'])

    def test_catalog_de_numbers_and_conditional_fields(self):
        s=profile('ex-ie515-3.10');fields={n['tag']:n for n in s['tree']['children']}
        self.assertEqual(fields['declarationType']['de'],'11 01 000 000')
        self.assertEqual(fields['lrn']['system'],True)
        self.assertIn('R971LT',fields['declarationType']['rules'])

    def test_blank_does_not_consume_lrn(self):
        with self.SessionLocal() as db:
            a=preview(db,self.admin);inspect('ex-ie515-3.10',blank(profile('ex-ie515-3.10')['tree']))
            self.assertEqual(a,preview(db,self.admin))

    def test_create_all_new_document_types_and_retry(self):
        with self.SessionLocal() as db:
            for p in [p for p in profiles() if p.get('mode')=='new_declaration']:
                out,state,payload=self.create_form(db,p['id'])
                self.assertEqual(state['record_type'],p['record_type']);self.assertEqual(state['customs_form_id'],p['id'])
                self.assertEqual(save_customs_form(payload,_request(),db,self.admin)['id'],out['id'])
                self.assertIsNone(out['mrn'])

    def test_unknown_and_system_fields_rejected(self):
        for tag in ['forged','lrn','mrn','Signature']:
            tree=blank(profile('ex-ie515-3.10')['tree']);tree['children'].append({'tag':tag,'text':'X','children':[]})
            with self.assertRaises(HTTPException):inspect('ex-ie515-3.10',tree)

    def test_required_optional_groups_and_formats(self):
        fid='ex-ie515-3.10';spec=profile(fid);tree=blank(spec['tree']);r=inspect(fid,tree)
        self.assertTrue(any(x['path'].endswith('declarationType[1]') for x in r['issues']))
        self.assertFalse(any('/Representative/' in x['path'] for x in r['issues']))
        field=next(c for c in tree['children'] if c['tag']=='additionalDeclarationType');field['text']='TOO LONG'
        self.assertTrue(any('сим' in x['message'] or 'simbolių' in x['message'] for x in inspect(fid,tree)['issues']))

    def test_edit_creates_immutable_version_same_lrn(self):
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db);tree=copy.deepcopy(state['declaration']);next(c for c in tree['children'] if c['tag']=='declarationType')['text']='EX'
            payload=CustomsFormEdit(base_dataset_id=state['dataset_id'],declaration=tree,reason='Test edit')
            result=edit_customs_form(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(result['version_no'],2);self.assertEqual(result['lrn'],out['lrn'])
            old=json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':state['dataset_id']}).scalar())
            self.assertEqual(next(c for c in old['metadata']['declaration_template']['children'] if c['tag']=='declarationType')['text'],'')
            with self.assertRaises(HTTPException) as e:edit_customs_form(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,409)

    def test_copy_preserves_form_and_uses_new_lrn(self):
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db,'tr-cc015c-4.00')
            copied=copy_archive_template(out['id'],ArchiveCopyIn(request_id=uuid4(),source_dataset_id=state['dataset_id']),_request(),db,self.admin)
            self.assertNotEqual(copied['lrn'],out['lrn']);self.assertEqual(get_template_draft(copied['id'],db,self.admin)['customs_form_id'],state['customs_form_id'])

    def test_message_attaches_without_allocating_lrn_and_retry_is_noop(self):
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db)
            p=next(p for p in profiles() if p['message']=='IE513');self.assertEqual(p['direction'],'outgoing')
            draft=CustomsMessageIn(profile_id=p['id'],request_id=uuid4(),base_dataset_id=state['dataset_id'],declaration=blank(profile(p['id'])['tree']),reason='Amendment draft')
            before=preview(db,self.admin);result=save_customs_message(out['id'],draft,_request(),db,self.admin)
            self.assertEqual(before,preview(db,self.admin));self.assertEqual(len(result['items']),1)
            self.assertEqual(len(save_customs_message(out['id'],draft,_request(),db,self.admin)['items']),1)
            self.assertEqual(get_template_draft(out['id'],db,self.admin)['declaration'],state['declaration'])

    def test_incoming_message_cannot_be_authored(self):
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db);p=next(p for p in profiles() if p['message']=='IE504')
            draft=CustomsMessageIn(profile_id=p['id'],request_id=uuid4(),base_dataset_id=state['dataset_id'],declaration=blank(profile(p['id'])['tree']),reason='Invalid response')
            with self.assertRaises(HTTPException):save_customs_message(out['id'],draft,_request(),db,self.admin)

    def test_representation_edit_updates_link_summary(self):
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db);tree=copy.deepcopy(state['declaration'])
            schema=next(c for c in profile(state['customs_form_id'])['tree']['children'] if c['tag']=='Representative')
            rep=blank(schema);next(c for c in rep['children'] if c['tag']=='status')['text']='2';tree['children'].append(rep)
            edit_customs_form(out['id'],CustomsFormEdit(base_dataset_id=state['dataset_id'],declaration=tree,reason='Atstovavimo būdas'),_request(),db,self.admin)
            status=db.execute(text('SELECT representation_status FROM record_links WHERE record_id=:id'),{'id':out['id']}).scalar()
            self.assertEqual(status,'2')

    def test_related_message_stale_version_rejected(self):
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db);p=next(p for p in profiles() if p['message']=='IE513')
            draft=CustomsMessageIn(profile_id=p['id'],request_id=uuid4(),base_dataset_id=state['dataset_id'],declaration=blank(profile(p['id'])['tree']),reason='Pakeitimas')
            save_customs_message(out['id'],draft,_request(),db,self.admin)
            draft.request_id=uuid4()
            with self.assertRaises(HTTPException) as e:save_customs_message(out['id'],draft,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,409)

    def test_start_empty_card_then_resume_same_lrn(self):
        with self.SessionLocal() as db:
            db.execute(text("UPDATE records SET mrn=NULL,lrn='26L3033176429000042' WHERE id=:id"),{'id':self.rid});db.commit()
            self.assertTrue(get_template_draft(self.rid,db,self.admin)['can_start_form'])
            payload=CustomsFormIn(profile_id='ex-ie515-3.10',request_id=uuid4(),declaration=blank(profile('ex-ie515-3.10')['tree']))
            before=preview(db,self.admin)
            first=start_record_form(self.rid,payload,_request(),db,self.admin)
            self.assertEqual(first['lrn'],'26L3033176429000042');self.assertTrue(first['can_edit'])
            self.assertEqual(before,preview(db,self.admin))
            self.assertEqual(start_record_form(self.rid,payload,_request(),db,self.admin)['dataset_id'],first['dataset_id'])
        with self.SessionLocal() as db:
            restored=get_template_draft(self.rid,db,self.admin);self.assertEqual(restored['declaration'],first['declaration'])
            tree=copy.deepcopy(restored['declaration']);next(c for c in tree['children'] if c['tag']=='declarationType')['text']='EX'
            second=edit_customs_form(self.rid,CustomsFormEdit(base_dataset_id=restored['dataset_id'],declaration=tree,reason='Tęsiamas pildymas'),_request(),db,self.admin)
            self.assertEqual(second['version_no'],2);self.assertEqual(second['lrn'],first['lrn'])

    def test_invalid_classifier_draft_can_save_and_resume(self):
        from app.services.customs_forms import inspect
        with self.SessionLocal() as db:
            out,state,_=self.create_form(db)
            tree=copy.deepcopy(state['declaration'])
            next(c for c in tree['children'] if c['tag']=='declarationType')['text']='ZZ'
            report=inspect(state['customs_form_id'],tree)
            self.assertTrue(any('Kodas ZZ' in i['message'] for i in report['issues']))
            saved=edit_customs_form(out['id'],CustomsFormEdit(base_dataset_id=state['dataset_id'],declaration=tree,reason='Dalinis juodraštis'),_request(),db,self.admin)
            self.assertEqual(saved['lrn'],state['lrn'])
            restored=get_template_draft(out['id'],db,self.admin)
            self.assertEqual(restored['declaration'],tree)
            self.assertFalse(report['ready_for_submission'])

    def test_start_cannot_overwrite_existing_version(self):
        with self.SessionLocal() as db:
            out,state,payload=self.create_form(db)
            with self.assertRaises(HTTPException) as e:start_record_form(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,409)

    def test_start_rejects_wrong_type_and_issued_record(self):
        with self.SessionLocal() as db:
            p=CustomsFormIn(profile_id='ex-ie515-3.10',request_id=uuid4(),declaration=blank(profile('ex-ie515-3.10')['tree']))
            with self.assertRaises(HTTPException):start_record_form(self.rid,p,_request(),db,self.admin)
            db.execute(text("UPDATE records SET mrn=NULL,record_type='IM' WHERE id=:id"),{'id':self.rid})
            with self.assertRaises(HTTPException) as e:start_record_form(self.rid,p,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,422)

    def test_start_respects_client_scope(self):
        with self.SessionLocal() as db:
            p=CustomsFormIn(profile_id='ex-ie515-3.10',request_id=uuid4(),declaration=blank(profile('ex-ie515-3.10')['tree']))
            client=_User(id=2,client_id=2,role=_Role('client'))
            with self.assertRaises(HTTPException):start_record_form(self.rid,p,_request(),db,client)

    def test_client_cannot_write_forms_or_cross_tenant_read(self):
        with self.SessionLocal() as db:
            out,state,p=self.create_form(db)
            client=_User(id=2,client_id=2,role=_Role('client'))
            with self.assertRaises(HTTPException):save_customs_form(p,_request(),db,client)
            with self.assertRaises(HTTPException):customs_messages(out['id'],db,client)

    def test_im_goods_documents_survive_reopen_and_independent_edit(self):
        fid='im-ie415-3.10'
        schema=profile(fid)['tree']
        tree=blank(schema)

        def put(root, spec, path, value):
            for tag in path.split('/'):
                spec=next(c for c in spec['children'] if c['tag']==tag)
                child=next((c for c in root['children'] if c['tag']==tag),None)
                if child is None:
                    child=blank(spec)
                    root['children'].append(child)
                root=child
            root['text']=value

        shipment=next(c for c in tree['children'] if c['tag']=='GoodsShipment')
        shipment_schema=next(c for c in schema['children'] if c['tag']=='GoodsShipment')
        item_schema=next(c for c in shipment_schema['children'] if c['tag']=='GoodsItem')
        first=next(c for c in shipment['children'] if c['tag']=='GoodsItem')
        for path,value in {
            'goodsItemNumber':'1','descriptionOfGoods':'Lietuviška prekė – pirmoji',
            'netMass':'12.345','grossMass':'14.500','itemAmountInvoiced':'123.45',
            'statisticalValue':'130.00','Procedure/requestedProcedure':'40',
            'SupportingDocument/type':'N380','SupportingDocument/referenceNumber':'INV-001',
            'SupportingDocument/ccQualifier':'LT',
        }.items():
            put(first,item_schema,path,value)
        second=copy.deepcopy(first)
        put(second,item_schema,'goodsItemNumber','2')
        put(second,item_schema,'descriptionOfGoods','Antroji prekė')
        put(second,item_schema,'SupportingDocument/referenceNumber','INV-002')
        shipment['children'].append(second)
        payload=CustomsFormIn(profile_id=fid,request_id=uuid4(),declaration=tree)
        with self.SessionLocal() as db:
            created=save_customs_form(payload,_request(),db,self.admin)
            state=get_template_draft(created['id'],db,self.admin)
            original_id=state['dataset_id']
            self.assertEqual(state['declaration'],tree)
            next_lrn=preview(db,self.admin)
        with self.SessionLocal() as db:
            reopened=get_template_draft(created['id'],db,self.admin)
            self.assertEqual(reopened['declaration'],tree)
            changed=copy.deepcopy(reopened['declaration'])
            goods=next(c for c in changed['children'] if c['tag']=='GoodsShipment')
            items=[c for c in goods['children'] if c['tag']=='GoodsItem']
            put(items[1],item_schema,'netMass','9.125')
            put(items[1],item_schema,'SupportingDocument/referenceNumber','INV-002-EDIT')
            edit=CustomsFormEdit(base_dataset_id=original_id,declaration=changed,reason='Tęsiamas antros prekės pildymas')
            saved=edit_customs_form(created['id'],edit,_request(),db,self.admin)
            self.assertEqual(saved['lrn'],created['lrn'])
            self.assertEqual(saved['version_no'],2)
            self.assertEqual(preview(db,self.admin),next_lrn)
            with self.assertRaises(HTTPException) as conflict:
                edit_customs_form(created['id'],edit,_request(),db,self.admin)
            self.assertEqual(conflict.exception.status_code,409)
        with self.SessionLocal() as db:
            restored=get_template_draft(created['id'],db,self.admin)
            self.assertEqual(restored['declaration'],changed)
            original=json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':original_id}).scalar_one())
            self.assertEqual(original['metadata']['declaration_template'],tree)
            items=[c for c in next(c for c in restored['declaration']['children'] if c['tag']=='GoodsShipment')['children'] if c['tag']=='GoodsItem']
            self.assertEqual(items[0],first)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'),{'id':created['id']}).scalar_one())

    def _audit_path_tree(self):
        def leaf(tag, value):
            return {'tag': tag, 'text': value, 'children': []}
        def group(tag, *children):
            return {'tag': tag, 'text': '', 'children': list(children)}
        def document(ref, seq, kind='N325'):
            return group('SupportingDocument', leaf('referenceNumber', ref),
                         leaf('sequenceNumber', seq), leaf('type', kind))
        def item(number):
            return group('GoodsItem', leaf('goodsItemNumber', str(number)),
                         document(f'GI{number}-A', '1'), document(f'GI{number}-B', '2', '9AP0'),
                         group('CommodityCode',
                               group('TARICAdditionalCode', leaf('sequenceNumber', '1'), leaf('taricAdditionalCode', '1000')),
                               group('TARICAdditionalCode', leaf('sequenceNumber', '2'), leaf('taricAdditionalCode', '2000'))))
        return group('Declaration', leaf('declarationType', 'EX'),
                     group('GoodsShipment', document('GS-A', '1'), document('GS-B', '2'), item(1), item(2)))

    def _audit_path_create(self, db, tree):
        payload = CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(), declaration=tree)
        created = save_customs_form(payload, _request(), db, self.admin)
        return created, get_template_draft(created['id'], db, self.admin)

    def _audit_path_edit(self, db, created, state, tree):
        frozen = copy.deepcopy(tree)
        saved = edit_customs_form(created['id'], CustomsFormEdit(
            base_dataset_id=state['dataset_id'], declaration=tree, reason='Audit path regression'),
            _request(), db, self.admin)
        self.assertEqual(tree, frozen, 'Audit must not mutate the submitted tree')
        self.assertEqual(saved['declaration'], frozen)
        self.assertEqual(saved['lrn'], created['lrn'])
        previous = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                        {'id': state['dataset_id']}).scalar_one())
        self.assertEqual(previous['metadata']['declaration_template'], state['declaration'])
        meta = json.loads(db.execute(text("SELECT meta_json FROM audit_log WHERE event_type='record.template_edited' ORDER BY id DESC LIMIT 1")).scalar_one())
        self.assertEqual(meta['record_id'], created['id'])
        self.assertEqual(meta['base_dataset_id'], state['dataset_id'])
        self.assertEqual(meta['version_no'], state['version_no'] + 1)
        self.assertEqual(meta['reason'], 'Audit path regression')
        self.assertEqual(meta['goods_operations'], [])
        self.assertEqual(meta['customs_form_id'], 'ex-ie515-3.10')
        return saved, meta['changes']

    def test_form_audit_document_swap_uses_own_group_ordinals(self):
        tree = self._audit_path_tree()
        with self.SessionLocal() as db:
            created, state = self._audit_path_create(db, tree)
            changed = copy.deepcopy(state['declaration'])
            gi1 = changed['children'][1]['children'][2]
            gi1['children'][1], gi1['children'][2] = gi1['children'][2], gi1['children'][1]
            saved, changes = self._audit_path_edit(db, created, state, changed)
            # Literal XML locations are independent of production flattening.
            base = '/Declaration[1]/GoodsShipment[1]/GoodsItem[1]/SupportingDocument'
            expected = [
                {'field': base+'[1]/referenceNumber', 'before': 'GI1-A', 'after': 'GI1-B'},
                {'field': base+'[1]/sequenceNumber', 'before': '1', 'after': '2'},
                {'field': base+'[1]/type', 'before': 'N325', 'after': '9AP0'},
                {'field': base+'[2]/referenceNumber', 'before': 'GI1-B', 'after': 'GI1-A'},
                {'field': base+'[2]/sequenceNumber', 'before': '2', 'after': '1'},
                {'field': base+'[2]/type', 'before': '9AP0', 'after': 'N325'},
            ]
            self.assertEqual(changes, expected)
            self.assertEqual(saved['declaration']['children'][1]['children'][3], tree['children'][1]['children'][3])
            restored, reverse = self._audit_path_edit(db, created, saved, copy.deepcopy(tree))
            self.assertEqual(restored['declaration'], tree)
            self.assertEqual(reverse, [{**c, 'before': c['after'], 'after': c['before']} for c in expected])

    def test_form_audit_add_remove_and_shipment_item_isolation(self):
        with self.SessionLocal() as db:
            created, state = self._audit_path_create(db, self._audit_path_tree())
            changed = copy.deepcopy(state['declaration']); shipment = changed['children'][1]
            shipment['children'][1]['children'][0]['text'] = 'GS-B-EDIT'
            shipment['children'][3]['children'][2]['children'][0]['text'] = 'GI2-B-EDIT'
            third = copy.deepcopy(shipment['children'][2]['children'][1])
            third['children'][0]['text'] = 'GI1-C'; third['children'][1]['text'] = '3'
            shipment['children'][2]['children'].append(third)
            added, changes = self._audit_path_edit(db, created, state, changed)
            root = '/Declaration[1]/GoodsShipment[1]'
            expected = [
                {'field': root+'/GoodsItem[1]/SupportingDocument[3]/referenceNumber', 'before': None, 'after': 'GI1-C'},
                {'field': root+'/GoodsItem[1]/SupportingDocument[3]/sequenceNumber', 'before': None, 'after': '3'},
                {'field': root+'/GoodsItem[1]/SupportingDocument[3]/type', 'before': None, 'after': 'N325'},
                {'field': root+'/GoodsItem[2]/SupportingDocument[2]/referenceNumber', 'before': 'GI2-B', 'after': 'GI2-B-EDIT'},
                {'field': root+'/SupportingDocument[2]/referenceNumber', 'before': 'GS-B', 'after': 'GS-B-EDIT'},
            ]
            self.assertEqual(changes, expected)
            removed = copy.deepcopy(added['declaration']); removed['children'][1]['children'][2]['children'].pop()
            _, changes = self._audit_path_edit(db, created, added, removed)
            self.assertEqual(changes, [{**c, 'before': c['after'], 'after': None} for c in expected[:3]])

    def test_form_audit_deep_repeated_groups_have_distinct_paths(self):
        with self.SessionLocal() as db:
            created, state = self._audit_path_create(db, self._audit_path_tree())
            changed = copy.deepcopy(state['declaration']); items = changed['children'][1]['children']
            items[2]['children'][3]['children'][1]['children'][1]['text'] = '2001'
            items[3]['children'][3]['children'][0]['children'][1]['text'] = '1001'
            _, changes = self._audit_path_edit(db, created, state, changed)
            root = '/Declaration[1]/GoodsShipment[1]/GoodsItem'
            self.assertEqual(changes, [
                {'field': root+'[1]/CommodityCode[1]/TARICAdditionalCode[2]/taricAdditionalCode', 'before': '2000', 'after': '2001'},
                {'field': root+'[2]/CommodityCode[1]/TARICAdditionalCode[1]/taricAdditionalCode', 'before': '1000', 'after': '1001'},
            ])

    def test_form_audit_forbidden_repeated_scalars_and_shipments_rejected(self):
        with self.SessionLocal() as db:
            created, state = self._audit_path_create(db, self._audit_path_tree())
            before = db.execute(text('SELECT count(*) FROM audit_log')).scalar_one()
            for repeat_shipment in [False, True]:
                with self.subTest(repeat_shipment=repeat_shipment):
                    changed = copy.deepcopy(state['declaration'])
                    if repeat_shipment:
                        changed['children'].append(copy.deepcopy(changed['children'][1]))
                    else:
                        doc = changed['children'][1]['children'][2]['children'][1]
                        doc['children'].append(copy.deepcopy(doc['children'][0]))
                    frozen = copy.deepcopy(changed)
                    with self.assertRaises(HTTPException) as error:
                        edit_customs_form(created['id'], CustomsFormEdit(base_dataset_id=state['dataset_id'],
                            declaration=changed, reason='Invalid repeated node'), _request(), db, self.admin)
                    self.assertEqual(error.exception.status_code, 422)
                    self.assertEqual(changed, frozen)
                    self.assertEqual(db.execute(text('SELECT count(*) FROM record_datasets WHERE record_id=:id'),
                                               {'id': created['id']}).scalar_one(), 1)
                    self.assertEqual(db.execute(text('SELECT count(*) FROM audit_log')).scalar_one(), before)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(TestCustomsForms(n) for n in TestCustomsForms.__dict__ if n.startswith('test_'))
