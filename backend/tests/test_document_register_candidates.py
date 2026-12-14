"""Synthetic source evidence only; no DB, network, OCR engine or private files."""
import copy
import hashlib
import re
import unittest

from app.domain.document_register.candidates import analyze_review


def bundle(*bodies, uncertain=True):
    text = "\n".join(bodies)
    pages, offset = [], 0
    for number, body in enumerate(bodies, 1):
        pages.append({"page": number, "start": offset, "end": offset + len(body),
                      "method": "tesseract_local" if uncertain else "pdf_text",
                      "uncertain": uncertain, "text_available": bool(body.strip())})
        offset += len(body) + 1
    return text, pages


class DocumentRegisterCandidateTests(unittest.TestCase):
    def test_air_waybill_is_distinct_from_cmr_and_never_confirmed(self):
        text, pages = bundle('AIR WAYBILL\nAWB number: 123-45678901\nChargeable weight: 100 kg')
        result = analyze_review(text, pages)
        self.assertEqual(result['analyzer_version'], 'label_rules_v11')
        self.assertEqual([row['document_kind'] for row in result['documents']], ['awb'])
        self.assertEqual(result['documents'][0]['status'], 'proposed')

    def test_document_header_dates_are_own_proposals_not_payment_or_batch_dates(self):
        for body, expected in (
            ('INVOICE ZX No.000392\nOrder: 007\nDate: 2027.02.18\nLatest payment date: 2027.03.20', '2027-02-18'),
            ('Form Q-2\nDate: 18.02.2027\nQUALITY CERTIFICATE\nBatch date: 2027.01.09\nExpiry date: 2028.01.09', '2027-02-18'),
        ):
            fields = analyze_review(*bundle(body))['documents'][0]['field_candidates']
            dates = [field for field in fields if field['field_name'] == 'issue_date']
            self.assertEqual([field['normalized_value'] for field in dates], [expected])
            self.assertIn('document_header_date_requires_review', dates[0]['uncertainties'])

    def test_unqualified_date_after_invoice_items_is_not_document_header(self):
        document = analyze_review(*bundle('INVOICE\nItem description\nDate: 2027.02.18'))['documents'][0]
        self.assertEqual(document['field_candidates'], [])

    def test_split_production_date_label_is_not_quality_issue_date(self):
        document = analyze_review(*bundle('Production\nDate: 2027.02.18\nQUALITY CERTIFICATE'))['documents'][0]
        self.assertEqual(document['field_candidates'], [])

    def test_cmr_execution_box_date_is_source_bound_and_has_explicit_role_warning(self):
        text, pages = bundle('😀 Another page', 'ROAD12345\nINTERNATIONAL WAYBILL\n4 Loading date: 2027.01.01\n21 Executed, Someplace Date 2027 02 18')
        document = analyze_review(text, pages)['documents'][0]
        dates = [field for field in document['field_candidates'] if field['field_name'] == 'issue_date']
        self.assertEqual(len(dates), 1)
        self.assertEqual(dates[0]['normalized_value'], '2027-02-18')
        self.assertEqual(dates[0]['page'], 2)
        self.assertEqual(text[dates[0]['start']:dates[0]['end']], '2027 02 18')
        self.assertIn('cmr_execution_date_requires_review', dates[0]['uncertainties'])

    def test_cmr_other_date_role_and_missing_box_never_fall_back_to_any_date(self):
        for body in ('CMR\n4 Loading date: 2027.02.18', 'CMR\n21 Loading date: 2027.02.18',
                     'CMR\nDate: 2027.02.18', 'CMR\n21 Invoice date: 2027.02.18'):
            self.assertEqual(analyze_review(*bundle(body))['documents'][0]['field_candidates'], [])

    def test_packing_explicit_issue_document_footer_not_production_table(self):
        document = analyze_review(*bundle('Упаковочный лист № 0042\nДата производства: 2027.01.09\nДата выдачи документа: 18.02.2027',
            'Page 2 of 2\nДата выдачи документа: 18.02.2027'))['documents'][0]
        dates = [field for field in document['field_candidates'] if field['field_name'] == 'issue_date']
        self.assertEqual([field['normalized_value'] for field in dates], ['2027-02-18', '2027-02-18'])
        self.assertFalse(any('multiple_labeled_values' in field['uncertainties'] for field in dates))

    def test_veterinary_signature_date_on_continuation_does_not_select_production_date(self):
        document = analyze_review(*bundle('EXPORT VETERINARY CERTIFICATE\nLT 1234567/EXP12345678\nDate of production: 2027.01.09',
            'Page 2 of 2\nVieta Someplace Data: 2027.02.18\nSignature of official veterinarian'))['documents'][0]
        dates = [field for field in document['field_candidates'] if field['field_name'] == 'issue_date']
        self.assertEqual([field['normalized_value'] for field in dates], ['2027-02-18'])
        self.assertEqual(dates[0]['page'], 2)
        self.assertIn('signed_document_date_requires_review', dates[0]['uncertainties'])

    def test_multilingual_signed_date_preserves_ambiguous_order_instead_of_guessing(self):
        for value, expected, warning in [('2027 02 18', '2027-02-18', None),
            ('03/04/2027', None, 'ambiguous_date_order'), ('2027.02.30', None, 'invalid_date')]:
            fields = analyze_review(*bundle('TRANSIT VETERINARY CERTIFICATE\nTarih/Date/ Data ' + value + ' Imza / Signature'))['documents'][0]['field_candidates']
            dates = [field for field in fields if field['field_name'] == 'issue_date']
            self.assertEqual(len(dates), 1)
            self.assertEqual(dates[0]['normalized_value'], expected)
            if warning:
                self.assertIn(warning, dates[0]['uncertainties'])

    def test_foreign_referenced_issue_date_and_vet_number_are_not_promoted(self):
        for body in (
            'QUALITY CERTIFICATE\nReferenced invoice Issue date: 2027-02-18',
            'CMR\nAttached packing list Issue date: 2027-02-18',
            'VETERINARY CERTIFICATE\nAccompanying document: LT 7654321/EXP87654321',
        ):
            document = analyze_review(*bundle(body))['documents'][0]
            self.assertEqual(document['field_candidates'], [])

    def test_origin_without_own_number_or_issue_date_stays_unknown(self):
        document = analyze_review(*bundle('СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ\nДата загрузки: 18.02.2027\n'
            'Registration number: 99-88\nAccompanying Invoice No: OTHER-12\nветеринарному сертификату LT1234567/EXP12345678'))['documents'][0]
        self.assertEqual([field for field in document['field_candidates'] if field['field_name'] != 'document_date'], [])
        self.assertEqual([field['date_role'] for field in document['field_candidates']], ['loading'])

    def test_different_own_signature_dates_are_kept_as_a_conflict(self):
        document = analyze_review(*bundle('VETERINARY CERTIFICATE\nPlace: Somewhere Data: 2027.02.18',
            'Page 2 of 2\nPlace: Somewhere Data: 2027.02.19'))['documents'][0]
        dates = [field for field in document['field_candidates'] if field['field_name'] == 'issue_date']
        self.assertEqual(len(dates), 2)
        self.assertTrue(all('multiple_labeled_values' in field['uncertainties'] for field in dates))

    def test_long_own_numbers_are_rejected_without_truncation(self):
        for heading in ('INVOICE ABC No.','PACKING LIST No. '):
            row=analyze_review(*bundle(heading+'9'*100))['documents'][0]
            self.assertEqual(row['field_candidates'],[])

    def test_explicit_total_closes_veterinary_document_before_template_fallback(self):
        for first in ('EXPORT VETERINARY CERTIFICATE\nPage 1 of 2','EXPORT VETERINARY CERTIFICATE'):
            for second in ('Page 2 of 2\nContinued','Continued\nPage 2 of 2'):
                result=analyze_review(*bundle(first,second,'TI, Health information\nAnother document text'))
                self.assertEqual(result['documents'][0]['page_end'],2)
                self.assertEqual(result['unassigned_pages'][0]['page'],3)

    def test_packing_reference_is_not_cmr_or_invoice_number(self):
        for title in ('CMR','INVOICE'):
            row=analyze_review(*bundle(title+'\n'+'x'*900+'\nPacking List No: PL-001'))['documents'][0]
            self.assertEqual(row['field_candidates'],[])

    def test_cmr_uses_own_header_not_attached_invoice_or_certificate_number(self):
        row=analyze_review(*bundle('AB123456\nSeller, INTERNATIONAL WAYBILL\n'+'x'*900+'\nInvoice No: OTHER-9\nCertificate No: V-88'))['documents'][0]
        self.assertEqual(row['document_kind'],'cmr')
        self.assertEqual([field['raw_value'] for field in row['field_candidates']],['AB123456'])

    def test_invoice_cmr_field_and_quality_reference_are_not_document_titles(self):
        row=analyze_review(*bundle('INVOICE TEST No.12345\nCMR No: ROAD-7\nQuality certificate No: Q-4'))
        # A real second title remains a conflict; an empty CMR reference alone does not.
        self.assertEqual(row['documents'],[])
        row=analyze_review(*bundle('INVOICE TEST No.12345\nCMR No: ROAD-7'))['documents'][0]
        self.assertEqual(row['document_kind'],'invoice')
        self.assertEqual([field['raw_value'] for field in row['field_candidates']],['TEST No.12345'])

    def test_multilingual_packing_counter_and_own_reference(self):
        row=analyze_review(*bundle('Упаковочный лист Ho. 1234','Crp. 2 us 2\nGoods'))['documents'][0]
        self.assertEqual((row['page_start'],row['page_end']),(1,2))
        self.assertEqual(row['field_candidates'][0]['raw_value'],'1234')

    def test_veterinary_column_title_and_template_continuation_are_proposals_only(self):
        first='Left column text VETERINARY HEALTH CERTIFICATE FOR PRODUCTS SUBJECT TO VETERINARY CONTROLS FOR DIRECT TRANSIT\nLT 1234567/EXP12345678'
        second='Goods\n'+'x'*1000+'\nTI, Health information / Sveikumo informacija\nText'
        row=analyze_review(*bundle(first,second))['documents'][0]
        self.assertEqual((row['document_kind'],row['purpose'],row['page_end']),('veterinary_certificate','transit',2))
        self.assertEqual(row['status'],'proposed')
        self.assertIn('continuation_requires_review',row['uncertainties'])

    def test_notifiable_word_is_not_a_number_and_loading_date_not_issue_date(self):
        row=analyze_review(*bundle('СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ\nNotifiable diseases\nДата загрузки: 13.08.2026'))['documents'][0]
        self.assertEqual([field for field in row['field_candidates'] if field['field_name'] != 'document_date'], [])
        self.assertEqual([field['date_role'] for field in row['field_candidates']], ['loading'])

    def test_form_labels_and_standalone_country_prefix_are_not_numbers(self):
        result = analyze_review(*bundle('QUALITY CERTIFICATE\nNo: Name\nCertificate No: LT\nNo: Q-001'))
        self.assertEqual([field['raw_value'] for field in result['documents'][0]['field_candidates']], ['Q-001'])

    def test_synthetic_seven_documents_and_ten_pages(self):
        first = analyze_review(*bundle("CMR\nCMR No: 0001", "COMMERCIAL INVOICE\nInvoice No: INV-02",
                                       "QUALITY CERTIFICATE", "СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ",
                                       "УПАКОВОЧНЫЙ ЛИСТ\nNo: 003", "Page 2 of 2\nContinued\nGoods"))
        second = analyze_review(*bundle("EXPORT VETERINARY CERTIFICATE\nCertificate No: V-04", "Page 2 of 2\nContinued"))
        third = analyze_review(*bundle("ТРАНЗИТНЫЙ ВЕТЕРИНАРНЫЙ СЕРТИФИКАТ", "Страница 2 из 2\nПродолжение"))
        documents = first["documents"] + second["documents"] + third["documents"]
        self.assertEqual(len(documents), 7)
        self.assertEqual(sum(d["page_end"] - d["page_start"] + 1 for d in documents), 10)
        self.assertEqual([d["purpose"] for d in documents[-2:]], ["export", "transit"])
        self.assertTrue(all(d["status"] == "proposed" for d in documents))
        self.assertEqual(first["unassigned_pages"], [])

    def test_unicode_global_offsets_preserve_raw(self):
        text, pages = bundle("😀 Незнакомый документ", "СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ\nНомер № 000-А/01\nДата выдачи: 2026-10-25\nВыдан кем: Орган Ą 😀")
        result = analyze_review(text, pages)
        fields = result["documents"][0]["field_candidates"]
        self.assertEqual({f["field_name"] for f in fields}, {"document_number", "issue_date", "issuer"})
        for field in fields:
            self.assertEqual(text[field["start"]:field["end"]], field["raw_value"])
            self.assertEqual(field["page"], 2)
            self.assertIn("ocr_uncertain", field["uncertainties"])
        self.assertEqual(fields[0]["normalized_value"], "000-А/01")

    def test_ambiguous_and_invalid_dates_never_normalized(self):
        for value, reason in (("03/04/2026", "ambiguous_date_order"), ("2026-02-30", "invalid_date")):
            fields = analyze_review(*bundle(f"INVOICE\nIssue date: {value}"))["documents"][0]["field_candidates"]
            self.assertIsNone(fields[0]["normalized_value"])
            self.assertIn(reason, fields[0]["uncertainties"])

    def test_date_semantic_roles_do_not_mix(self):
        result = analyze_review(*bundle("INVOICE\nLoading date: 2026-10-25\nExpiry date: 2026-11-25\nDate: 2026-10-25"))
        self.assertEqual(result["documents"][0]["field_candidates"], [])

    def test_unambiguous_day_first_and_iso_date(self):
        for value in ("25.10.2026", "2026-10-25"):
            fields = analyze_review(*bundle(f"SĄSKAITA FAKTŪRA\nIšdavimo data: {value}"))["documents"][0]["field_candidates"]
            self.assertEqual(fields[0]["normalized_value"], "2026-10-25")

    def test_unknown_pages_not_implicitly_attached(self):
        result = analyze_review(*bundle("PACKING LIST", "some goods", "Page 3 of 3\nContinued"))
        self.assertEqual(result["documents"][0]["page_end"], 1)
        self.assertEqual([p["page"] for p in result["unassigned_pages"]], [2, 3])

    def test_missing_text_visible(self):
        result = analyze_review(*bundle("CMR", "", "INVOICE"))
        self.assertEqual(result["unassigned_pages"], [{"page": 2, "reason": "text_unavailable"}])

    def test_conflicting_headings_unassigned(self):
        result = analyze_review(*bundle("INVOICE\nPACKING LIST\nNo: 001"))
        self.assertEqual(result["documents"], [])
        self.assertEqual(result["unassigned_pages"][0]["reason"], "conflicting_headings")

    def test_repeated_heading_without_continuation_stays_separate(self):
        result = analyze_review(*bundle("INVOICE\nNo: 001", "INVOICE\nNo: 001"))
        self.assertEqual(len(result["documents"]), 2)

    def test_conflicting_number_continuation_not_merged(self):
        result = analyze_review(*bundle("PACKING LIST\nNo: 001", "PACKING LIST\nPage 2 of 2\nNo: 002"))
        self.assertEqual(len(result["documents"]), 2)
        self.assertIn("unresolved_continuation", result["documents"][1]["uncertainties"])

    def test_different_veterinary_purpose_never_merged(self):
        result = analyze_review(*bundle("EXPORT VETERINARY CERTIFICATE", "TRANSIT VETERINARY CERTIFICATE\nPage 2 of 2"))
        self.assertEqual(len(result["documents"]), 2)

    def test_country_names_do_not_prove_purpose(self):
        result = analyze_review(*bundle("VETERINARY CERTIFICATE\nTurkey Iran Turkmenistan"))
        self.assertEqual(result["documents"][0]["purpose"], "unknown")

    def test_multiple_date_candidates_preserved(self):
        fields = analyze_review(*bundle("INVOICE\nIssue date: 2026-10-25\nIssue date: 2026-10-26"))["documents"][0]["field_candidates"]
        self.assertEqual(len(fields), 2)
        self.assertTrue(all("multiple_labeled_values" in f["uncertainties"] for f in fields))

    def test_origin_does_not_invent_customs_code(self):
        document = analyze_review(*bundle("KILMĖS SERTIFIKATAS"))["documents"][0]
        self.assertEqual(document["document_kind"], "origin_certificate")
        self.assertNotIn("doc_code", document)
        self.assertEqual(document["field_candidates"], [])

    def test_empty_labels_never_consume_next_line(self):
        document = analyze_review(*bundle("INVOICE\nNo:\nIssue date:\nIssuer:\nOther text"))["documents"][0]
        self.assertEqual(document["field_candidates"], [])

    def test_overlong_issuer_not_truncated(self):
        document = analyze_review(*bundle("INVOICE\nIssuer: " + "A" * 201))["documents"][0]
        self.assertEqual(document["field_candidates"], [])

    def test_continuation_conflicting_issue_dates_flagged(self):
        document = analyze_review(*bundle("PACKING LIST\nIssue date: 2026-10-25", "Page 2 of 2\nIssue date: 2026-10-26"))["documents"][0]
        self.assertEqual(len(document["field_candidates"]), 2)
        self.assertTrue(all("multiple_labeled_values" in f["uncertainties"] for f in document["field_candidates"]))

    def test_quality_inline_header_date_keeps_exact_offset_and_rejects_reference(self):
        for prefix, expected in (("Address: Ą 😀 Main road", True),
                                 ("Referenced invoice", False),
                                 ("Production Date", False)):
            text, pages = bundle(prefix + ' Date: 2027.09.23\nQUALITY CERTIFICATE\nNo: Q-73')
            fields = analyze_review(text, pages)['documents'][0]['field_candidates']
            dates = [f for f in fields if f['field_name'] == 'issue_date']
            self.assertEqual(len(dates), int(expected))
            if dates:
                self.assertEqual(dates[0]['normalized_value'], '2027-09-23')
                self.assertEqual(text[dates[0]['start']:dates[0]['end']], '2027.09.23')

    def test_inline_veterinary_title_and_roman_section_remain_proposals(self):
        first = 'Receiver name, Veterinary certificate for poultry meat\nLT 7654321/EXP87654321'
        second = 'Goods table\n' + 'x' * 1000 + '\nIL. Health information / Sveikumo informacija\nPlace: Town Date: 23.09.2027'
        document = analyze_review(*bundle(first, second))['documents'][0]
        self.assertEqual((document['document_kind'], document['page_end'], document['status']),
                         ('veterinary_certificate', 2, 'proposed'))
        self.assertEqual(document['purpose'], 'unknown')
        self.assertIn('continuation_requires_review', document['uncertainties'])
        self.assertEqual([f['normalized_value'] for f in document['field_candidates']
                          if f['field_name'] == 'issue_date'], ['2027-09-23'])
        referenced = analyze_review(*bundle('Attached Veterinary certificate for poultry meat'))
        self.assertEqual(referenced['documents'], [])

    def test_damaged_packing_counter_is_evidenced_not_an_invented_total(self):
        first = 'PACKING LIST\nNo: 73\nIssue date: 2027-09-23'
        second = 'Crp. 2 32\nGoods\nIssue date: 2027-09-23'
        text, pages = bundle(first, second)
        document = analyze_review(text, pages)['documents'][0]
        self.assertEqual(document['page_end'], 2)
        self.assertIn('ocr_page_counter_requires_review', document['uncertainties'])
        evidence = document['kind_evidence'][-1]
        self.assertEqual(evidence['raw_value'], 'Crp. 2 32')
        self.assertEqual(text[evidence['start']:evidence['end']], evidence['raw_value'])
        for wrong in ('Crp. 3 32\nIssue date: 2027-09-23',
                      'Crp. 2 32\nGoods',
                      'Crp. 2 32\nIssue date: 2027-09-24',
                      'Page 2 of 32\nIssue date: 2027-09-23'):
            result = analyze_review(*bundle(first, wrong))
            self.assertEqual(result['documents'][0]['page_end'], 1)
            self.assertEqual(result['unassigned_pages'][0]['page'], 2)
        # A completed explicit first-page counter cannot be reopened by OCR.
        result = analyze_review(*bundle(first + '\nPage 1 of 1', second))
        self.assertEqual(result['documents'][0]['page_end'], 1)

    def test_single_letter_form_marker_is_not_a_veterinary_identity_conflict(self):
        first = 'TRANSIT VETERINARY CERTIFICATE\nLT 7654321/EXP87654321'
        second = ('IL. Health information\nCertificate No: S\n'
                  'LT 7654321/EXP87654321')
        document = analyze_review(*bundle(first, second))['documents'][0]
        self.assertEqual(document['page_end'], 2)
        self.assertEqual({f['normalized_value'] for f in document['field_candidates']
                          if f['field_name'] == 'document_number'},
                         {'LT 7654321/EXP87654321'})
        changed = second.replace('7654321', '7654322')
        result = analyze_review(*bundle(first, changed))
        self.assertEqual(result['documents'][0]['page_end'], 1)
        self.assertEqual(result['unassigned_pages'], [{'page': 2, 'reason': 'document_kind_unknown'}])
        # A real numeric short reference is not discarded along with a form letter.
        numeric = analyze_review(*bundle('INVOICE\nNo: 7'))['documents'][0]
        self.assertEqual(numeric['field_candidates'][0]['normalized_value'], '7')

    def test_no_input_mutation_and_deterministic(self):
        args = bundle("INVOICE\nNo: 0001")
        before = copy.deepcopy(args)
        first = analyze_review(*args)
        self.assertEqual(args, before)
        self.assertEqual(analyze_review(*args), first)

    def test_bad_offsets_separator_and_limits_rejected(self):
        text, pages = bundle("INVOICE", "CMR")
        for index, key, value in ((0, "start", True), (1, "start", 0), (0, "page", True), (1, "end", len(text) + 1)):
            invalid = copy.deepcopy(pages)
            invalid[index][key] = value
            with self.assertRaises(ValueError):
                analyze_review(text, invalid)
        with self.assertRaises(ValueError):
            analyze_review(text.replace("\n", " "), pages)
        with self.assertRaises(ValueError):
            analyze_review(*bundle(*(["INVOICE"] * 21)))
        with self.assertRaises(ValueError):
            analyze_review(*bundle("INVOICE" + "x" * 100_001))


class CmrExecutionLayoutTests(unittest.TestCase):
    def source(self, execution='2031 02 18', *, received='2031 02 19', extra=''):
        loading='2031.02.17'
        body=f'CMR\n2 Recipient\n3 Distribution\n4 Loading date: {loading}\n6 Packages\nDate {execution}\nDate {received}\n21\n25 Registration\n{extra}'
        text,pages=bundle(body)
        review={'text':text,'pages':pages,'source_sha256':'a'*64}
        anchors={'2':160,'3':300,'4':440,'6':630,'21':1020,'25':1220}
        first_date=body.index('Date ')
        second_date=body.index('Date ',first_date+1)
        words=[]
        for match in re.finditer(r'\S+',body):
            value=match.group();x,y,w,h=250,350,min(len(value)*7,180),16
            if value in anchors:x,y,w,h=80,anchors[value],20,20
            if first_date<=match.start()<second_date:
                line=list(re.finditer(r'\S+',body[first_date:second_date]))
                index=next(i for i,m in enumerate(line) if m.start()+first_date==match.start())
                x,y,w=([365,420,480,515][min(index,3)]),1024,(35 if index==0 else 40 if index==1 else 20)
            elif second_date<=match.start()<body.index('\n21'):
                line=list(re.finditer(r'\S+',body[second_date:body.index('\n21')]))
                index=next(i for i,m in enumerate(line) if m.start()+second_date==match.start())
                x,y,w=([745,800,860,895][min(index,3)]),1024,(35 if index==0 else 40 if index==1 else 20)
            if value==loading:x,y,w=300,480,100
            words.append({'text':value,'page':1,'start':match.start(),'end':match.end(),
                'left':x,'top':y,'width':w,'height':h,'confidence':95})
        layout={'version':1,'source_sha256':'a'*64,'text_sha256':hashlib.sha256(text.encode()).hexdigest(),
                'coordinate_space':'ocr_oriented_pixels','words':words,
                'page_sizes':[{'page':1,'width':1000,'height':1400,'rotation_degrees':0}]}
        return review,layout

    def fields(self, review, layout):
        from app.domain.document_register.layout_tables import validate_layout
        parsed=validate_layout(review,layout,source_sha256='a'*64)
        result=analyze_review(review['text'],review['pages'],validated_layout=parsed)
        return [f for f in result['documents'][0]['field_candidates'] if f['field_name']=='issue_date']

    def test_different_loading_execution_and_receiver_dates_select_only_geometric_box21(self):
        review,layout=self.source()
        before=copy.deepcopy((review,layout))
        fields=self.fields(review,layout)
        self.assertEqual([f['normalized_value'] for f in fields],['2031-02-18'])
        field=fields[0]
        self.assertEqual(review['text'][field['start']:field['end']],'2031 02 18')
        self.assertEqual(field['layout_evidence']['date_role'],'execution')
        self.assertEqual(set(field['layout_evidence']['anchors']),{'2','3','4','6','21','25'})
        self.assertIn('cmr_execution_layout_requires_review',field['uncertainties'])
        self.assertEqual(before,(review,layout))

    def test_missing_layout_keeps_reordered_date_unknown(self):
        review,_=self.source()
        result=analyze_review(review['text'],review['pages'])
        self.assertEqual([f for f in result['documents'][0]['field_candidates'] if f['field_name']=='issue_date'],[])

    def test_receiver_or_loading_date_never_fills_blank_execution_cell(self):
        review,layout=self.source(execution='')
        self.assertEqual(self.fields(review,layout),[])

    def test_false_or_missing_template_anchors_do_not_establish_box21(self):
        for number in ['2','3','4','6','21','25']:
            with self.subTest(number=number):
                review,layout=self.source()
                word=next(w for w in layout['words'] if w['text']==number)
                word['left']=300
                self.assertEqual(self.fields(review,layout),[])

    def test_duplicate_geometric_anchor_and_low_confidence_date_do_not_guess(self):
        review,layout=self.source(extra='21')
        self.assertEqual(self.fields(review,layout),[])
        review,layout=self.source()
        next(w for w in layout['words'] if w['text']=='2031' and w['left']==420)['confidence']=10
        self.assertEqual(self.fields(review,layout),[])

    def test_date_in_receiver_column_cannot_be_assigned_to_execution(self):
        review,layout=self.source()
        for word in layout['words']:
            if word['top']==1024 and word['left'] in {420,480,515}:
                word['left']+=300
        self.assertEqual(self.fields(review,layout),[])

    def test_malformed_or_different_source_layout_cannot_be_validated(self):
        from app.domain.document_register.layout_tables import validate_layout
        for defect in ['source_sha256','text_sha256','coordinates','coverage']:
            with self.subTest(defect=defect):
                review,layout=self.source()
                if defect in {'source_sha256','text_sha256'}:layout[defect]='b'*64
                elif defect=='coordinates':layout['words'][0]['left']=-1
                else:layout['words'].pop()
                with self.assertRaises(ValueError):
                    validate_layout(review,layout,source_sha256='a'*64)

    def test_invalid_calendar_date_stays_unconfirmed_with_validation_problem(self):
        review,layout=self.source(execution='2031 02 31')
        fields=self.fields(review,layout)
        self.assertEqual(len(fields),1)
        self.assertIsNone(fields[0]['normalized_value'])
        self.assertIn('invalid_date',fields[0]['uncertainties'])


if __name__ == "__main__":
    unittest.main()
