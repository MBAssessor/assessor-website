"""Read-only browsing of the pinned installed-Avilda EX commodity snapshot."""
import gzip
import hashlib
import html
import io
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from fastapi import HTTPException

REFERENCE = Path(__file__).resolve().parents[1] / 'customs' / 'reference'
SNAPSHOT = REFERENCE / 'avilda-ex-kn-20260927.json.gz'
MANIFEST = REFERENCE / 'avilda-ex-kn-20260927-manifest.json'
SNAPSHOT_SHA256 = '31ef0794823b5f83770984ad4a8d128fb2d85042b3f7e3c444c718fa7b8cea1e'


def _fold(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _load_catalog(snapshot_path=str(SNAPSHOT), manifest_path=str(MANIFEST)):
    try:
        path = Path(snapshot_path)
        if path.stat().st_size > 1024*1024 or Path(manifest_path).stat().st_size > 65536:
            raise ValueError('Snapshot bounds')
        packed = path.read_bytes()
        manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8-sig'))
        if manifest.get('snapshot_sha256') != SNAPSHOT_SHA256 or hashlib.sha256(packed).hexdigest() != SNAPSHOT_SHA256:
            raise ValueError('Snapshot integrity')
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
            raw = stream.read(8*1024*1024+1)
        if len(raw) > 8*1024*1024:
            raise ValueError('Uncompressed snapshot bounds')
        parsed = json.loads(raw)
        records, meta = parsed['records'], parsed['metadata']
        if parsed.get('schema_version') != 2 or not isinstance(records, list) or not 1 <= len(records) <= 20000:
            raise ValueError('Snapshot structure')
        if len(records) != manifest['row_count'] or meta['source_sha256'] != manifest['source_sha256']:
            raise ValueError('Snapshot provenance')
        by_id, by_path, children, searchable = {}, {}, {}, {}
        for record in records:
            ident, path = record['source_row'], record['ident2']
            if type(ident) is not int or ident <= 0 or ident in by_id or path in by_path:
                raise ValueError('Snapshot record identity')
            if record['selectable'] and not re.fullmatch(r'[0-9]{8}', record['code']):
                raise ValueError('Snapshot commodity code')
            by_id[ident], by_path[path] = record, record
            children.setdefault(record['parent_path'] or '', []).append(record)
            searchable[ident] = _fold(record['kodas']+' '+record['pavfu']+' '+record['mtvnt'])
        missing_parents = sum(bool(r['parent_path'] and r['parent_path'] not in by_path) for r in records)
        notes = {}
        for kind, count, key_length in [('section', 21, 1), ('chapter', 98, 2)]:
            rows = parsed['notes'][kind]
            if not isinstance(rows, list) or len(rows) != count or manifest['notes']['row_counts'][kind] != count:
                raise ValueError('Snapshot notes count')
            notes[kind] = {}
            for note in rows:
                key = note['kodas']
                if not isinstance(key, str) or len(key) != key_length or key in notes[kind]:
                    raise ValueError('Snapshot notes identity')
                if not isinstance(note['pastab'], str) or len(note['pastab']) > 20000:
                    raise ValueError('Snapshot notes bounds')
                if not all(isinstance(note[field], str) and len(note[field]) <= 32 for field in ['ddatanuo', 'ddataiki']):
                    raise ValueError('Snapshot notes source dates')
                notes[kind][key] = note
        source = {'label': 'Įdiegtos Avildos KN klasifikatoriaus kopija',
                  'snapshot_sha256': SNAPSHOT_SHA256, 'database_sha256': meta['source_sha256'],
                  'table': 'pkodai8', 'revision': meta['classifversion']['iversija'],
                  'updated_at': meta['classifversion']['lastchanged'],
                  'rows': len(records), 'selectable_rows': meta['selectable_rows'],
                  'missing_parent_rows': missing_parents,
                  'note_tables': ('skyriai', 'grupes'), 'note_rows': 119,
                  'date_validity_verified': False,
                  'notice': 'Klasifikatoriaus kopija neturi įrašų galiojimo datų. Kodo tinkamumą deklaracijos datai patikrinkite LITAR / TARIC.'}
        return {'records': records, 'by_id': by_id, 'by_path': by_path,
                'children': children, 'searchable': searchable, 'notes': notes, 'source': source}
    except (OSError, ValueError, KeyError, TypeError, gzip.BadGzipFile, EOFError) as exc:
        raise HTTPException(503, 'KN klasifikatoriaus kopija nepasiekiama arba neatitinka kontrolinės sumos.') from exc


def _ancestors(catalog, record):
    result, parent = [], record['parent_path']
    # Four source rows reference absent parent paths. Preserve them in search
    # and the expanded list; do not invent an ancestor absent from the catalog.
    while parent and parent in catalog['by_path']:
        row = catalog['by_path'][parent]
        result.append({'id': row['source_row'], 'path': row['ident2'],
                       'display_code': row['kodas'], 'description': row['pavfu']})
        parent = row['parent_path']
    return list(reversed(result))


def _public(catalog, record):
    return {'id': record['source_row'], 'path': record['ident2'], 'parent': record['parent_path'] or '',
            'code': record['code'], 'display_code': record['kodas'], 'description': record['pavfu'],
            'unit': record['mtvnt'], 'additional_units': [u for u in (record['mtvnt1'], record['mtvnt2']) if u],
            'selectable': record['selectable'], 'has_children': bool(catalog['children'].get(record['ident2'])),
            'hierarchy_incomplete': bool(record['parent_path'] and record['parent_path'] not in catalog['by_path']),
            'ancestors': _ancestors(catalog, record)}


def _notes(catalog, record):
    """Exact native keys, including headers and duplicate-code hierarchy rows."""
    result = {}
    for kind, key, table in [('section', record['ident2'][:1], 'skyriai'),
                             ('chapter', record['ident'][:2], 'grupes')]:
        note = catalog['notes'][kind].get(key)
        text = html.unescape(note['pastab']) if note else ''
        if len(text) > 20000:
            raise HTTPException(503, 'KN pastabų tekstas viršija leidžiamą dydį.')
        result[kind] = None if note is None else {
            'key': key, 'source_row': note['source_row'], 'table': table,
            # Vendor notes contain HTML entities, but are displayed as plain text.
            # One pass only; never render the returned text as HTML.
            'text': text, 'source_valid_from': note['ddatanuo'],
            'source_valid_to': note['ddataiki'], 'source_revision': note['iversija'],
            'date_validity_verified': False}
    return result


def list_ex_commodity_codes(q='', parent='', offset=0, limit=50, expanded=False, record_id=None):
    if not isinstance(q, str) or len(q) > 100 or not isinstance(parent, str) or len(parent) > 32:
        raise HTTPException(422, 'Netinkama KN paieškos užklausa.')
    if type(offset) is not int or offset < 0 or offset > 20000 or type(limit) is not int or not 1 <= limit <= 200 or type(expanded) is not bool:
        raise HTTPException(422, 'Netinkamas KN sąrašo puslapis.')
    if record_id is not None and (type(record_id) is not int or record_id <= 0):
        raise HTTPException(422, 'Netinkamas KN įrašo numeris.')
    catalog = _load_catalog()
    if parent and parent not in catalog['by_path']:
        raise HTTPException(404, 'KN hierarchijos skyrius nerastas.')
    query = q.strip()
    if record_id is not None:
        record = catalog['by_id'].get(record_id)
        if not record:
            raise HTTPException(404, 'KN įrašas nerastas.')
        rows = [record]
    elif query or expanded:
        rows = [r for r in catalog['records'] if not parent or (r['ident2'].startswith(parent) and r['ident2'] != parent)]
        if query:
            numeric = re.sub(r'[.\s]', '', query)
            if re.fullmatch(r'[0-9]{1,8}', numeric):
                rows = [r for r in rows if r['code'].startswith(numeric)]
            else:
                terms = _fold(query).split()
                rows = [r for r in rows if all(t in catalog['searchable'][r['source_row']] for t in terms)]
    else:
        rows = catalog['children'].get(parent, [])
    page = rows[offset:offset+limit]
    breadcrumb = _ancestors(catalog, catalog['by_path'][parent]) + [{
        'id': catalog['by_path'][parent]['source_row'], 'path': parent,
        'display_code': catalog['by_path'][parent]['kodas'], 'description': catalog['by_path'][parent]['pavfu']}] if parent else []
    return {'items': [_public(catalog, r) for r in page], 'total': len(rows), 'offset': offset, 'limit': limit,
            'next_offset': offset+len(page) if offset+len(page) < len(rows) else None,
            'parent': parent, 'q': query, 'expanded': expanded, 'breadcrumb': breadcrumb,
            'source': dict(catalog['source']),
            # Notes are fetched only for the selected row, not repeated in every page.
            'notes': _notes(catalog, rows[0]) if record_id is not None else None}
