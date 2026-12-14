"""Pinned catalog history for provenance display only; never active legal rules.

No generic revision alias, schema migration, Apply or submission permission.
The current profile remains the sole input to current rule inspection.
"""
from pathlib import Path
import hashlib
import json
import re

_HISTORY = Path(__file__).resolve().parents[1] / 'customs/forms/history'
_TRUSTED = {
    '821f156eadab0f6b555bddf2531eee517cced4769902b362b43cb6654ec13d17': {
        'profile_id': 'ex-ie515-3.10',
        'tree_sha256': '2b5063624b6dfade6455c89a1cdaaf353ef34fa10f9701c6c8c5d4bee6ffe1fa',
    },
}
_SHA = re.compile(r'[0-9a-f]{64}\Z')


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def compatible_history(origin_sha256, current_spec):
    """Authenticate an explicitly retained history record and equal field tree.

    Equal trees establish read compatibility, not equal legal rules. A caller
    must opt into historical reads and continue to require a current review.
    """
    if not isinstance(origin_sha256,str) or not _SHA.fullmatch(origin_sha256):
        raise ValueError('catalog_history_sha_invalid')
    trusted=_TRUSTED.get(origin_sha256)
    if trusted is None or not isinstance(current_spec,dict):
        raise ValueError('catalog_history_unknown')
    path=_HISTORY/(origin_sha256+'.json')
    if path.is_symlink() or not path.is_file() or path.stat().st_size>2_000_000:
        raise ValueError('catalog_history_unavailable')
    try:
        historical=json.loads(path.read_bytes())
        valid=(isinstance(historical,dict)
            and historical.get('id')==trusted['profile_id']==current_spec.get('id')
            and _digest(historical)==origin_sha256
            and _digest(historical.get('tree'))==trusted['tree_sha256']
            and _digest(current_spec.get('tree'))==trusted['tree_sha256'])
    except (OSError,ValueError,TypeError,RecursionError):
        raise ValueError('catalog_history_invalid') from None
    if not valid:
        raise ValueError('catalog_history_incompatible')
    return {'origin_catalog_sha256':origin_sha256,
            'current_catalog_sha256':_digest(current_spec),
            'schema_equal':True,'rules_review_required':True,
            'catalog_revision_status':'historical_source_requires_current_review'}
