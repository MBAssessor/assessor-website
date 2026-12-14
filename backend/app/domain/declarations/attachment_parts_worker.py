"""Disposable contiguous PDF-part worker; original is inspected before any subset."""
import base64
import hashlib
import json
from pathlib import Path
import sys

PROCESSING_REVISION = 'lossless_quality_fallback_v2'


def prepare(data, source_sha256, pages):
    from app.domain.declarations.attachment_derivative_worker import _reader, _make_subset, _quality, UnsafePdf
    from app.domain.declarations.attachment_scan_review_worker import prepare as shrink, ReviewBlocked
    from app.domain.declarations.attachment_parts import PROFILE, PART_BYTES, MAX_BYTES
    original=_reader(data)  # Includes signed/active orphan objects: never split a signed original.
    if pages[-1]>len(original.pages):
        raise UnsafePdf('pages_out_of_range')
    whole=_make_subset(original,pages,optimize=True)
    _quality(data,whole,pages)
    mode='lossless'
    compression_quality=None
    compression_fallback_reason=None
    if len(whole)>PART_BYTES:
        try:
            reduced=shrink(whole,hashlib.sha256(whole).hexdigest(),allow_oversize=True)
            whole=base64.b64decode(reduced['data'],validate=True)
            compression_quality=reduced['manifest']['quality']
            mode='scan_review_132dpi_jpeg80_444_v2'
        except ReviewBlocked as exc:
            if str(exc) not in {'scan_review_text_layer_present','scan_review_not_image_only',
                    'scan_review_geometry_unsupported','scan_review_no_acceptable_size_benefit',
                    'scan_review_pixel_difference_too_large'}:
                raise
            # Keep the already exact-checked original representation. Failed
            # lossy metrics never authorize those bytes or lower their limits;
            # partition the original only between pages and exact-check again.
            compression_fallback_reason=str(exc)
    reader=_reader(whole)
    groups=[];start=1;count=len(reader.pages)
    while start<=count:
        accepted=None
        for end in range(start,count+1):
            candidate=_make_subset(reader,list(range(start,end+1)),optimize=True)
            if len(candidate)>PART_BYTES:
                break
            accepted=(end,candidate)
        if accepted is None:
            raise UnsafePdf('single_page_exceeds_2500000')
        end,candidate=accepted
        groups.append((list(range(start,end+1)),candidate));start=end+1
    if sum(len(raw) for _,raw in groups)>MAX_BYTES:
        raise UnsafePdf('part_total_byte_budget')
    parts=[]
    for number,(indexes,raw) in enumerate(groups,1):
        source_pages=[pages[i-1] for i in indexes]
        # Exact pixels, geometry and text preserved relative to the chosen representation.
        exact=_quality(whole,raw,indexes)
        quality={'metrics_pass':True,'mode':mode,'exact_part_pages':exact,
            'compression':compression_quality,'processing_revision':PROCESSING_REVISION,
            'scope':'technical_metrics_NOT_operator_approval'}
        if compression_fallback_reason is not None:
            quality['compression_fallback_reason']=compression_fallback_reason
        manifest={'profile_id':PROFILE,'source_sha256':source_sha256,'source_size':len(data),
            'part_number':number,'part_count':len(groups),'output_size':len(raw),
            'output_sha256':hashlib.sha256(raw).hexdigest(),
            'page_map':[{'source_page':p,'output_page':i} for i,p in enumerate(source_pages,1)],
            'quality':quality,'approved':False,'antivirus_status':'pending','can_send':False}
        parts.append({'data':base64.b64encode(raw).decode('ascii'),'manifest':manifest})
    return {'state':'candidate_set','parts':parts,'manifest':{'profile_id':PROFILE,'source_sha256':source_sha256,
        'source_size':len(data),'source_pages':pages,'part_count':len(parts),
        'approved':False,'visual_review_required':True,'can_send':False}}


def main():
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    from app.domain.drafts.pdf_text_worker import _limit_memory
    from app.domain.declarations.attachment_parts import PROFILE,MAX_JSON,MAX_BYTES
    job=_limit_memory(512*1024*1024)
    if sys.platform!='win32':
        import resource
        resource.setrlimit(resource.RLIMIT_CPU,(80,80))
    raw=sys.stdin.buffer.read(MAX_JSON+1)
    if len(raw)>MAX_JSON:raise ValueError('part_request_limit')
    request=json.loads(raw)
    if type(request) is not dict or set(request)!={'data','source_sha256','pages','profile_id'} or request['profile_id']!=PROFILE:
        raise ValueError('part_request_invalid')
    data=base64.b64decode(request['data'],validate=True);pages=request['pages'];digest=request['source_sha256']
    if (not 0<len(data)<=MAX_BYTES or type(digest) is not str or hashlib.sha256(data).hexdigest()!=digest
            or type(pages) is not list or not 1<=len(pages)<=20 or any(type(p) is not int or not 1<=p<=20 for p in pages)
            or pages!=list(range(pages[0],pages[-1]+1))):
        raise ValueError('part_request_invalid')
    return prepare(data,digest,pages)


if __name__=='__main__':
    try:
        result=main()
    except Exception as exc:
        from app.domain.declarations.attachment_derivative_worker import UnsafePdf
        from app.domain.declarations.attachment_scan_review_worker import ReviewBlocked
        reason=str(exc) if isinstance(exc,(UnsafePdf,ReviewBlocked)) else 'part_processing_failed'
        result={'state':'blocked','reason':reason,'can_send':False}
    encoded=json.dumps(result,separators=(',',':')).encode('ascii')
    if len(encoded)>22*1024*1024:
        encoded=b'{"state":"blocked","reason":"part_response_limit","can_send":false}'
    sys.stdout.buffer.write(encoded)
