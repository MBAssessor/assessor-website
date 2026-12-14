"""Bounded page-part preparation. Caller verifies current tenant-owned CLEAN source.

Explicit profile only; no persistence, approval, transport or automatic retry.
"""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore

PROFILE = 'page_parts_2500k_v1'
MAX_BYTES = 15 * 1024 * 1024
PART_BYTES = 2_500_000
MAX_JSON = 22 * 1024 * 1024
_SLOTS = BoundedSemaphore(1)


def blocked(reason):
    return {'state':'blocked','reason':reason,'can_send':False}


def validate_parts(result, source_sha256, source_size, pages):
    if type(result) is not dict or set(result) != {'state','parts','manifest'} or result['state'] != 'candidate_set':
        raise ValueError('part_set_invalid')
    parts, manifest = result['parts'], result['manifest']
    if (type(parts) is not list or not 1 <= len(parts) <= 20 or type(manifest) is not dict
            or manifest.get('profile_id') != PROFILE or manifest.get('source_sha256') != source_sha256
            or type(manifest.get('source_size')) is not int or manifest['source_size'] != source_size
            or manifest.get('source_pages') != pages or type(manifest.get('part_count')) is not int
            or manifest['part_count'] != len(parts) or manifest.get('can_send') is not False
            or manifest.get('approved') is not False or manifest.get('visual_review_required') is not True):
        raise ValueError('part_binding_invalid')
    found, total = [], 0
    for index, part in enumerate(parts,1):
        if type(part) is not dict or set(part) != {'data','manifest'}:
            raise ValueError('part_invalid')
        data, m = part['data'], part['manifest']
        if (type(data) is not bytes or not data.startswith(b'%PDF-') or not 0 < len(data) <= PART_BYTES
                or type(m) is not dict or m.get('source_sha256') != source_sha256
                or type(m.get('part_number')) is not int or m['part_number'] != index
                or type(m.get('part_count')) is not int or m['part_count'] != len(parts)
                or type(m.get('output_size')) is not int or m['output_size'] != len(data)
                or m.get('output_sha256') != hashlib.sha256(data).hexdigest()
                or m.get('profile_id') != PROFILE or m.get('antivirus_status') != 'pending'
                or m.get('can_send') is not False or m.get('approved') is not False
                or type(m.get('page_map')) is not list or not m['page_map']
                or type(m.get('quality')) is not dict or m['quality'].get('metrics_pass') is not True):
            raise ValueError('part_manifest_invalid')
        for number, mapping in enumerate(m['page_map'],1):
            if (type(mapping) is not dict or set(mapping) != {'source_page','output_page'}
                    or type(mapping['source_page']) is not int or type(mapping['output_page']) is not int
                    or mapping['output_page'] != number):
                raise ValueError('part_page_map_invalid')
            found.append(mapping['source_page'])
        total += len(data)
    if found != pages or total > MAX_BYTES:
        raise ValueError('part_coverage_or_budget_invalid')
    return parts, manifest


def prepare_document_parts(data, source_sha256, pages, *, profile_id=None):
    if profile_id != PROFILE:
        return blocked('part_profile_not_selected')
    if (type(data) is not bytes or not 0 < len(data) <= MAX_BYTES
            or type(source_sha256) is not str or re.fullmatch(r'[0-9a-f]{64}',source_sha256) is None
            or hashlib.sha256(data).hexdigest() != source_sha256):
        return blocked('source_invalid')
    if (type(pages) is not list or not 1 <= len(pages) <= 20
            or any(type(p) is not int or not 1 <= p <= 20 for p in pages)
            or pages != list(range(pages[0],pages[-1]+1))):
        return blocked('contiguous_pages_required')
    if not _SLOTS.acquire(blocking=False):
        return blocked('part_worker_busy')
    try:
        request=json.dumps({'data':base64.b64encode(data).decode('ascii'),'source_sha256':source_sha256,'pages':pages,'profile_id':PROFILE}).encode('ascii')
        if len(request)>MAX_JSON:
            return blocked('part_request_limit')
        process=subprocess.run([sys.executable,'-I','-B',str(Path(__file__).with_name('attachment_parts_worker.py'))],
            input=request,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=90,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
        if process.returncode or len(process.stdout)>MAX_JSON:
            return blocked('part_worker_failed')
        result=json.loads(process.stdout)
        if type(result) is dict and result.get('state')=='blocked':
            reason=result.get('reason')
            return blocked(reason if type(reason) is str and len(reason)<100 else 'part_worker_blocked')
        for part in result['parts']:
            part['data']=base64.b64decode(part['data'],validate=True)
        validate_parts(result,source_sha256,len(data),pages)
        return result
    except subprocess.TimeoutExpired:
        return blocked('part_worker_timeout')
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return blocked('part_worker_failed')
    finally:
        _SLOTS.release()
