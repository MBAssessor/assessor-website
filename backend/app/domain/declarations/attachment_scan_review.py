"""Explicit scan-only review candidate. No routes, persistence, AV or transport.

Caller authenticates tenant/source ownership and current CLEAN receipt. This
utility never changes the original or the existing lossless-copy policy.
"""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore

PROFILE = 'scan_review_132dpi_jpeg80_444_v2'
MAX_SOURCE_BYTES = 15 * 1024 * 1024
MAX_OUTPUT_BYTES = 2_500_000
MAX_JSON = 22 * 1024 * 1024
_SLOTS = BoundedSemaphore(1)


def _blocked(reason):
    return {'state': 'blocked', 'reason': reason, 'can_send': False}


def prepare_scan_review_copy(data, expected_source_sha256, *, profile_id=None, review_only=False):
    """Return an unapproved candidate requiring visual review and a fresh AV scan."""
    if review_only is not True or profile_id != PROFILE:
        return _blocked('scan_review_profile_not_explicitly_selected')
    if type(data) is not bytes or not 0 < len(data) <= MAX_SOURCE_BYTES:
        return _blocked('source_size_or_type')
    if (type(expected_source_sha256) is not str or re.fullmatch(r'[0-9a-f]{64}', expected_source_sha256) is None
            or hashlib.sha256(data).hexdigest() != expected_source_sha256):
        return _blocked('source_sha_mismatch')
    request = json.dumps({'data': base64.b64encode(data).decode('ascii'), 'source_sha256': expected_source_sha256,
                          'profile_id': PROFILE}, separators=(',', ':')).encode('ascii')
    if len(request) > MAX_JSON:
        return _blocked('request_size_limit')
    if not _SLOTS.acquire(blocking=False):
        return _blocked('scan_review_worker_busy')
    try:
        process = subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).with_name('attachment_scan_review_worker.py'))],
                                 input=request, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45,
                                 creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
        if process.returncode or len(process.stdout) > MAX_JSON:
            return _blocked('scan_review_worker_failed')
        result = json.loads(process.stdout)
        if type(result) is not dict:
            return _blocked('scan_review_response_invalid')
        if result.get('state') == 'blocked':
            reason = result.get('reason')
            return _blocked(reason if type(reason) is str and len(reason) < 100 else 'scan_review_worker_blocked')
        if set(result) != {'state', 'data', 'manifest'} or result['state'] != 'candidate':
            return _blocked('scan_review_response_invalid')
        output = base64.b64decode(result['data'], validate=True)
        manifest = result['manifest']
        if (type(manifest) is not dict or not 0 < len(output) <= MAX_OUTPUT_BYTES or len(output) >= len(data)
                or manifest.get('source_sha256') != expected_source_sha256
                or manifest.get('output_sha256') != hashlib.sha256(output).hexdigest()
                or manifest.get('source_size') != len(data) or manifest.get('output_size') != len(output)
                or manifest.get('profile_id') != PROFILE or manifest.get('approved') is not False
                or manifest.get('visual_review_required') is not True or manifest.get('can_send') is not False
                or manifest.get('antivirus_status') != 'pending'
                or type(manifest.get('page_map')) is not list or not 1 <= len(manifest['page_map']) <= 20
                or manifest['page_map'] != [{'source_page': p, 'output_page': p} for p in range(1, len(manifest['page_map']) + 1)]
                or manifest.get('quality', {}).get('metrics_pass') is not True
                or manifest.get('quality', {}).get('exact_pixels_match') is not False
                or manifest.get('parameters') != {'dpi':132,'jpeg_quality':80,'color':'RGB','chroma_subsampling':'4:4:4',
                                                   'optimize':True,'page_splitting':False}):
            return _blocked('scan_review_manifest_invalid')
        return {'state': 'candidate', 'data': output, 'manifest': manifest}
    except subprocess.TimeoutExpired:
        return _blocked('scan_review_worker_timeout')
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return _blocked('scan_review_worker_failed')
    finally:
        _SLOTS.release()
