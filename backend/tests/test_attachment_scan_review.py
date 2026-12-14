"""Synthetic scan-review profile; existing lossless and submission gates stay separate."""
import base64
import hashlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, RectangleObject
from app.domain.declarations import attachment_scan_review as api
from app.domain.declarations import attachment_scan_review_worker as worker


def scan_pdf(count=1, change=None):
    image = Image.new('RGB', (500, 350), 'white')
    draw = ImageDraw.Draw(image); draw.text((25, 25), 'SYNTHETIC CERT 123 / 2026-10-31', fill='black')
    draw.rectangle((20, 60, 450, 300), outline='blue', width=3)
    temp = io.BytesIO(); image.save(temp, format='PDF', resolution=200, quality=100)
    image.close()
    source = PdfReader(io.BytesIO(temp.getvalue())); writer = PdfWriter()
    for _ in range(count): writer.add_page(source.pages[0])
    # Realistic redundant scanner metadata, deliberately retained only in original.
    writer.add_metadata({'/ScannerPadding': 'x' * 80_000})
    if change: change(writer)
    stream = io.BytesIO(); writer.write(stream); return stream.getvalue()


def call(data, **kwargs):
    return api.prepare_scan_review_copy(data, hashlib.sha256(data).hexdigest(), profile_id=api.PROFILE,
                                        review_only=True, **kwargs)


class ScanReviewTests(unittest.TestCase):
    def test_explicit_profile_required_before_starting_worker(self):
        raw=scan_pdf()
        with patch.object(api.subprocess, 'run', side_effect=AssertionError('must not execute')):
            for kwargs in ({}, {'profile_id':api.PROFILE}, {'profile_id':'unknown','review_only':True},
                           {'profile_id':api.PROFILE,'review_only':1}):
                self.assertEqual(api.prepare_scan_review_copy(raw,hashlib.sha256(raw).hexdigest(),**kwargs)['state'],'blocked')

    def test_bad_source_and_sha_fail_closed(self):
        for raw,digest in ((b'', '0'*64), (True,'0'*64), (b'%PDF-', '0'*64), (b'%PDF-', True)):
            result=api.prepare_scan_review_copy(raw,digest,profile_id=api.PROFILE,review_only=True)
            self.assertEqual(result['state'],'blocked');self.assertFalse(result['can_send'])

    def test_real_child_retains_all_pages_geometry_and_original_and_needs_review(self):
        raw=scan_pdf(2);before=hashlib.sha256(raw).hexdigest(); result=call(raw)
        self.assertEqual(result['state'],'candidate',result)
        self.assertLess(len(result['data']),len(raw));self.assertLessEqual(len(result['data']),2_500_000)
        output=PdfReader(io.BytesIO(result['data']));original=PdfReader(io.BytesIO(raw))
        self.assertEqual(len(output.pages),2)
        for old,new in zip(original.pages,output.pages):
            self.assertAlmostEqual(float(old.mediabox.width),float(new.mediabox.width),places=3)
            self.assertAlmostEqual(float(old.mediabox.height),float(new.mediabox.height),places=3)
        m=result['manifest'];self.assertEqual(m['page_map'],[{'source_page':1,'output_page':1},{'source_page':2,'output_page':2}])
        self.assertTrue(m['visual_review_required'] and m['quality']['metrics_pass'])
        self.assertFalse(m['approved'] or m['can_send'] or m['quality']['exact_pixels_match'])
        self.assertEqual(m['antivirus_status'],'pending');self.assertEqual(hashlib.sha256(raw).hexdigest(),before)
        self.assertEqual(m['parameters']['jpeg_quality'],80)
        self.assertEqual(m['parameters']['dpi'],132)
        self.assertEqual(m['parameters']['chroma_subsampling'],'4:4:4')

    def test_searchable_text_is_not_rasterized(self):
        from pypdf.generic import DecodedStreamObject
        writer=PdfWriter();page=writer.add_blank_page(width=180,height=140)
        font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
        content=DecodedStreamObject();content.set_data(b'BT /F1 12 Tf 10 70 Td (Invoice 123) Tj ET')
        page[NameObject('/Contents')]=writer._add_object(content)
        stream=io.BytesIO();writer.write(stream)
        result=call(stream.getvalue());self.assertEqual(result['state'],'blocked')
        self.assertEqual(result['reason'],'scan_review_text_layer_present')

    def test_signed_and_active_orphan_objects_are_rejected(self):
        for name in ('/Sig','/JavaScript'):
            raw=scan_pdf(change=lambda w:w._add_object(DictionaryObject({NameObject(name):NameObject('/Sig')})))
            result=call(raw);self.assertEqual(result['state'],'blocked');self.assertEqual(result['reason'],'signed_or_active_or_unsafe_pdf')

    def test_rotation_crop_and_user_unit_not_silently_changed(self):
        changes=[lambda w:w.pages[0].rotate(90),
                 lambda w:w.pages[0].__setitem__(NameObject('/CropBox'),RectangleObject([1,1,100,100])),
                 lambda w:w.pages[0].__setitem__(NameObject('/UserUnit'),NumberObject(2))]
        for change in changes:
            result=call(scan_pdf(change=change));self.assertEqual(result['state'],'blocked')
            self.assertEqual(result['reason'],'scan_review_geometry_unsupported')

    def test_vector_or_blank_page_not_treated_as_a_scan(self):
        writer=PdfWriter();writer.add_blank_page(width=100,height=100);stream=io.BytesIO();writer.write(stream)
        result=call(stream.getvalue());self.assertEqual(result['state'],'blocked')

    def test_output_cap_does_not_trigger_ever_lower_quality(self):
        raw=scan_pdf()
        with patch.object(worker,'MAX_OUTPUT_BYTES',1):
            with self.assertRaisesRegex(worker.ReviewBlocked,'no_acceptable_size_benefit'):
                worker.prepare(raw,hashlib.sha256(raw).hexdigest())

    def test_user_cap_is_decimal_2500000_and_old_profile_not_selected(self):
        self.assertEqual(api.MAX_OUTPUT_BYTES,2_500_000)
        self.assertEqual(worker.MAX_OUTPUT_BYTES,2_500_000)
        self.assertEqual(api.PROFILE,worker.PROFILE)
        raw=scan_pdf()
        with patch.object(api.subprocess,'run',side_effect=AssertionError('old profile must not execute')):
            result=api.prepare_scan_review_copy(raw,hashlib.sha256(raw).hexdigest(),
                profile_id='scan_review_132dpi_jpeg85_444_v1',review_only=True)
        self.assertEqual(result['state'],'blocked')

    def test_parent_rejects_output_over_user_cap_even_when_worker_claims_candidate(self):
        data=b'x'*2_500_001;raw=b'x'*2_600_000
        response={'state':'candidate','data':base64.b64encode(data).decode('ascii'),'manifest':{}}
        fake=subprocess.CompletedProcess([],0,json.dumps(response).encode('ascii'))
        with patch.object(api.subprocess,'run',return_value=fake):
            result=call(raw)
        self.assertEqual(result['state'],'blocked');self.assertNotIn('data',result)

    def test_timeout_and_invalid_response_never_return_partial_bytes(self):
        raw=scan_pdf()
        with patch.object(api.subprocess,'run',side_effect=subprocess.TimeoutExpired('synthetic',45)):
            self.assertEqual(call(raw)['reason'],'scan_review_worker_timeout')
        fake=subprocess.CompletedProcess([],0,b'{"state":"candidate","data":"!!","manifest":{}}')
        with patch.object(api.subprocess,'run',return_value=fake):
            result=call(raw);self.assertEqual(result['state'],'blocked');self.assertNotIn('data',result)


if __name__=='__main__':unittest.main()
