import base64,hashlib,io,json,random,subprocess,unittest
from unittest.mock import patch
from PIL import Image,ImageDraw
from pypdf import PdfReader,PdfWriter
from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject,ContentStream
from app.domain.declarations import attachment_parts as api


def large_pdf(count=3):
    writer=PdfWriter()
    for number in range(count):
        image=Image.frombytes('RGB',(900,1100),random.Random(number).randbytes(900*1100*3))
        ImageDraw.Draw(image).text((40,40),f'SYNTHETIC PAGE {number+1}',fill='white',stroke_width=2)
        stream=io.BytesIO();image.save(stream,format='PDF',quality=95,resolution=132);image.close()
        page=writer.add_page(PdfReader(io.BytesIO(stream.getvalue())).pages[0])
        font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
        page['/Resources'][NameObject('/Font')]=DictionaryObject({NameObject('/F1'):writer._add_object(font)})
        content=DecodedStreamObject();content.set_data(page.get_contents().get_data()+f'\nBT /F1 20 Tf 20 30 Td (PAGE {number+1}) Tj ET'.encode())
        page[NameObject('/Contents')]=writer._add_object(content)
    output=io.BytesIO();writer.write(output);return output.getvalue()


def noisy_scan_pdf(count=2):
    """Two genuine image-only pages; each fits the limit, together exceed it."""
    writer=PdfWriter()
    for number in range(count):
        image=Image.frombytes('RGB',(1000,1400),random.Random(100+number).randbytes(1000*1400*3))
        stream=io.BytesIO();image.save(stream,format='PDF',quality=95,resolution=132);image.close()
        writer.add_page(PdfReader(io.BytesIO(stream.getvalue())).pages[0])
    output=io.BytesIO();writer.write(output);return output.getvalue()


def call(data,pages):
    return api.prepare_document_parts(data,hashlib.sha256(data).hexdigest(),pages,profile_id=api.PROFILE)


class AttachmentPartsTests(unittest.TestCase):
    def test_quality_rejection_falls_back_to_exact_lossless_page_parts(self):
        from app.domain.declarations.attachment_derivative_worker import _quality
        from app.domain.declarations import attachment_parts_worker as worker
        from app.domain.declarations import attachment_scan_review_worker as scan
        raw=noisy_scan_pdf();digest=hashlib.sha256(raw).hexdigest()
        self.assertGreater(len(raw),api.PART_BYTES)
        # Trigger the known quality refusal; the fallback still performs all
        # real original/subset pixel, text and geometry checks independently.
        with patch.object(scan,'prepare',side_effect=scan.ReviewBlocked('scan_review_pixel_difference_too_large')):
            result=worker.prepare(raw,digest,[1,2])
        for part in result['parts']:part['data']=base64.b64decode(part['data'],validate=True)
        api.validate_parts(result,digest,len(raw),[1,2])
        self.assertEqual(result['state'],'candidate_set',result)
        self.assertEqual(len(result['parts']),2)
        mapped=[]
        for part in result['parts']:
            manifest=part['manifest'];pages=[p['source_page'] for p in manifest['page_map']]
            self.assertEqual(manifest['quality']['mode'],'lossless')
            self.assertEqual(manifest['quality']['compression_fallback_reason'],'scan_review_pixel_difference_too_large')
            self.assertIsNone(manifest['quality']['compression'])
            self.assertTrue(_quality(raw,part['data'],pages)['all_selected_pages_match'])
            self.assertLessEqual(len(part['data']),2_500_000)
            self.assertEqual(manifest['antivirus_status'],'pending')
            self.assertFalse(manifest['approved'] or manifest['can_send'])
            mapped.extend(pages)
        self.assertEqual(mapped,[1,2])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),digest)

    def test_quality_failure_with_an_oversized_single_page_returns_no_partial_set(self):
        from app.domain.declarations import attachment_parts_worker as worker
        from app.domain.declarations import attachment_scan_review_worker as scan
        raw=noisy_scan_pdf(1)
        with patch.object(api,'PART_BYTES',100),patch.object(scan,'prepare',side_effect=scan.ReviewBlocked('scan_review_pixel_difference_too_large')):
            with self.assertRaisesRegex(ValueError,'single_page_exceeds_2500000'):
                worker.prepare(raw,hashlib.sha256(raw).hexdigest(),[1])

    def test_unknown_compression_failures_are_not_converted_to_success(self):
        from app.domain.declarations import attachment_parts_worker as worker
        from app.domain.declarations import attachment_scan_review_worker as scan
        raw=noisy_scan_pdf()
        with patch.object(scan,'prepare',side_effect=scan.ReviewBlocked('scan_review_page_count_changed')):
            with self.assertRaisesRegex(ValueError,'scan_review_page_count_changed'):
                worker.prepare(raw,hashlib.sha256(raw).hexdigest(),[1,2])

    def test_real_subprocess_splits_large_document_exactly_once_in_order(self):
        raw=large_pdf();digest=hashlib.sha256(raw).hexdigest()
        self.assertGreater(len(raw),2_500_000)
        result=call(raw,[1,2,3]);self.assertEqual(result['state'],'candidate_set',result)
        self.assertGreater(len(result['parts']),1)
        found=[]
        for part in result['parts']:
            self.assertLessEqual(len(part['data']),2_500_000)
            reader=PdfReader(io.BytesIO(part['data']))
            found.extend(page.extract_text().strip() for page in reader.pages)
            self.assertFalse(part['manifest']['approved'] or part['manifest']['can_send'])
        self.assertEqual(found,['PAGE 1','PAGE 2','PAGE 3'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),digest)

    def test_single_small_document_stays_one_part(self):
        from test_document_attachment_jobs import fixtures
        raw=fixtures.fixtures.pdf_bytes(2);result=call(raw,[1,2])
        self.assertEqual(result['state'],'candidate_set',result);self.assertEqual(len(result['parts']),1)

    def test_noncontiguous_or_duplicate_or_bool_pages_and_wrong_profile_block(self):
        raw=large_pdf(1);digest=hashlib.sha256(raw).hexdigest()
        with patch.object(api.subprocess,'run',side_effect=AssertionError('must not start')):
            for pages in ([1,3],[1,1],[True],[],[0],[21]):self.assertEqual(call(raw,pages)['state'],'blocked')
            self.assertEqual(api.prepare_document_parts(raw,digest,[1])['reason'],'part_profile_not_selected')

    def test_signed_or_active_orphan_is_not_removed_by_subsetting(self):
        writer=PdfWriter();writer.add_blank_page(width=100,height=100)
        writer._add_object(DictionaryObject({NameObject('/Sig'):NameObject('/Sig')}))
        stream=io.BytesIO();writer.write(stream)
        self.assertEqual(call(stream.getvalue(),[1])['reason'],'signed_or_active_or_unsafe_pdf')

    def test_one_oversized_page_returns_no_partial_set(self):
        from app.domain.declarations import attachment_parts_worker as worker
        raw=large_pdf(1)
        with patch.object(api,'PART_BYTES',100):
            with self.assertRaisesRegex(ValueError,'single_page_exceeds_2500000'):
                worker.prepare(raw,hashlib.sha256(raw).hexdigest(),[1])

    def test_tampered_or_incomplete_page_coverage_is_rejected(self):
        raw=large_pdf(1);result=call(raw,[1]);self.assertEqual(result['state'],'candidate_set',result)
        result['parts'][0]['manifest']['page_map'][0]['source_page']=2
        with self.assertRaises(ValueError):api.validate_parts(result,hashlib.sha256(raw).hexdigest(),len(raw),[1])

    def test_timeout_never_returns_partial_bytes(self):
        raw=b'%PDF-source'
        with patch.object(api.subprocess,'run',side_effect=subprocess.TimeoutExpired('synthetic',90)):
            self.assertEqual(call(raw,[1])['reason'],'part_worker_timeout')


if __name__=='__main__':unittest.main()
