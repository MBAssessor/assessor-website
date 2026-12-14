"""Data-only copy of a declaration; no source XML, signatures or binary files saved."""
import re
from datetime import datetime, timezone
from sqlalchemy import text


def next_number(db):
    yy = datetime.now(timezone.utc).strftime('%y')
    prefix = yy + 'L30331764290'
    last = db.execute(text('SELECT last_seq FROM lrn_sequences WHERE year_yy=:yy AND user_code=\'90\''), {'yy':yy}).scalar() or 0
    for table in ('records', 'order_submissions'):
        for lrn in db.execute(text(f'SELECT lrn FROM {table} WHERE lrn LIKE :prefix'), {'prefix':prefix+'%'}).scalars():
            if re.fullmatch(re.escape(prefix)+r'\d{5}', lrn or ''):
                last = max(last, int(lrn[-5:]))
    if last >= 99999:
        raise ValueError('Šių metų LRN seka išnaudota.')
    return {'lrn':prefix+str(last+1).zfill(5), 'yy':yy, 'seq':last+1}


def clean_tree(tree):
    count = 0
    blocked = {'mrn','lrn','signature','attachment','attachments','messageidentification','preparationdateandtime'}
    def clean(node, depth=0):
        nonlocal count
        count += 1
        if depth>35 or count>20000 or not isinstance(node,dict) or set(node)-{'tag','text','children','registry_snapshot','paper_data'}:
            raise ValueError('Netinkama arba per didelė duomenų struktūra.')
        tag=node.get('tag');value=node.get('text','');children=node.get('children',[])
        if not isinstance(tag,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,100}',tag) or not isinstance(value,str) or len(value)>20000 or not isinstance(children,list):
            raise ValueError('Netinkamas deklaracijos laukas.')
        if tag.lower() in blocked:return None
        result={'tag':tag,'text':value,'children':[result for child in children if (result:=clean(child,depth+1)) is not None]}
        if 'registry_snapshot' in node:
            from app.schemas.party_registry import validate_snapshot
            result['registry_snapshot']=validate_snapshot(tag,node['registry_snapshot'])
        if 'paper_data' in node:
            from app.schemas.paper_data import validate_paper_data
            result['paper_data']=validate_paper_data(tag,node['paper_data'])
        return result
    out=clean(tree)
    if not out or out['tag']!='Declaration':raise ValueError('Trūksta Declaration duomenų.')
    return out


def party(tree, name):
    node=next((n for n in tree['children'] if n['tag']==name),None)
    values={n['tag']:n['text'] for n in node['children']} if node else {}
    snapshot=(node or {}).get('registry_snapshot',{})
    eori=values.get('identificationNumber') or ''
    # Archive labels may use the selected card; never add these names to XML fields.
    copied_name=' '.join(v for v in [snapshot.get('name'),snapshot.get('details',{}).get('name2')] if v) if 'name' not in values and snapshot.get('eori','')==eori else ''
    return {'name':values.get('name') or copied_name or None,'eori':eori or None}


def can_edit_template_draft(record, row, tree, is_staff):
    """The Records template editor's draft write gate, shared with preparation."""
    return bool(tree and is_staff and row and not record['is_archived']
                and record['status'] == 'draft' and not record['mrn']
                and row['status'] == 'draft')

