"""Explicit reviewed CMR registration labels; never a plate-format inference."""
from datetime import date
from hashlib import sha256
import re
import sqlite3
from app.services.customs_code_validation import BASE

LABEL = 'Kelių transporto priemonės registracijos numeris'
# The second spelling is the bounded OCR witness present in the retained CMR.
ENGLISH = re.compile(r'^\s*Registration\s+number\s+of\s+(?:Vehicle|Veliiele)\b', re.I)
LITHUANIAN = re.compile(r'^\s*Transporto\s+priemonės\s+(?:valstybinis\s+)?registracijos\s+numeris\b', re.I)
TRAILER = re.compile(r'\b(?:trailer|priekab\w*)\b', re.I)

def registration_excerpt(content, selected):
    """Require the already reviewed entire identifier next to an explicit label."""
    if not isinstance(content,str) or not isinstance(selected,str) or not selected:
        return None
    compact=lambda s: re.sub(r'\s+','',s).casefold()
    lines=content.splitlines();matches=[]
    for index,line in enumerate(lines):
        heading=ENGLISH.match(line) or LITHUANIAN.match(line)
        if not heading:continue
        following=[v for v in lines[index+1:] if v.strip()][:2]
        witness='\n'.join([line,*following])
        if TRAILER.search(witness):continue
        tail=line[heading.end():].lstrip(' :=—–-')
        if any(compact(v)==compact(selected) for v in [tail,*following]):
            matches.append(witness[:700])
    return matches[0] if len(matches)==1 else None

def registration_reference():
    path=BASE/'imdas-20260925.sqlite';day=date.today().isoformat()
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            rows=db.execute("SELECT label FROM entries WHERE list_id='467COM' AND code='30' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(day,day)).fetchall()
        if rows!=[(LABEL,)]:return None
        return {'list_id':'467COM','code':'30','on':day,
                'snapshot_sha256':sha256(path.read_bytes()).hexdigest(),'label':LABEL}
    except (OSError,sqlite3.Error):return None

def identification_proposal(content, selected):
    excerpt=registration_excerpt(content,selected)
    if excerpt is None:return None
    reference=registration_reference()
    if reference is None:return None
    return {'value':reference['code'],'excerpt':excerpt,'reference':reference,
            'derivation':'explicit_reviewed_cmr_registration_label',
            'nationality_inferred':False,'border_leg_inferred':False}
