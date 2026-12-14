"""Project reviewed worksheet decisions, never infer a procedure from an INV."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json,re,sqlite3
from app.services.customs_code_validation import BASE

KEYS={'procedure','previous_procedure','additional_declaration_type'}
ITEM_PATHS={'procedure':('Procedure','requestedProcedure'),
            'previous_procedure':('Procedure','previousProcedure')}

def reference():
    path=BASE/'imdas-20260925.sqlite';day=date.today().isoformat()
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            available={r[0] for r in db.execute('SELECT id FROM lists')}
            if not {'17CMP','446COM','445COM','20LT'}<=available:return None
            codes={name:{r[0] for r in db.execute("SELECT code FROM entries WHERE list_id=? AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(name,day,day))} for name in ('17CMP','446COM','445COM')}
            pairs=[json.loads(r[0]) for r in db.execute("SELECT attributes FROM entries WHERE list_id='20LT' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(day,day))]
        return {'on':day,'snapshot_sha256':sha256(path.read_bytes()).hexdigest(),'codes':codes,'pairs':pairs}
    except (OSError,ValueError,sqlite3.Error):return None

def prepare(lines,binding,ref):
    result={'items':{},'scope_fields':[],'todo':[],'ready_for_submission':False,'automatic_save':False}
    additions=[]
    for row in lines:
        conditions=row.get('conditions') or {};identity=row['line_id'];selected={};todos=[]
        if not isinstance(conditions,dict):conditions={}
        def known(key,list_id,pattern):
            raw=conditions.get(key)
            return raw if (ref is not None and isinstance(raw,str) and re.fullmatch(pattern,raw)
                          and raw in ref['codes'][list_id]) else None
        requested=known('procedure','446COM',r'[0-9]{2}')
        previous=known('previous_procedure','445COM',r'[0-9]{2}')
        additional=known('additional_declaration_type','17CMP',r'[A-Z0-9]')
        source={'kind':'reviewed_goods_conditions','line_id':identity,'binding':deepcopy(binding)}
        if ref is not None:source['reference']={'on':ref['on'],'snapshot_sha256':ref['snapshot_sha256']}
        if requested is not None:selected['procedure']={'value':requested,'source':{**source,'list_id':'446COM'}}
        elif 'procedure' in conditions:todos.append('procedure_unknown_or_not_in_dated_reference')
        if previous is not None and requested is not None:
            if any(r.get('code1')==requested and r.get('code2')==previous for r in ref['pairs']):
                selected['previous_procedure']={'value':previous,'source':{**source,'list_id':'445COM','correlation':'20LT'}}
            else:
                selected={};todos.append('procedure_pair_conflict')
        elif 'previous_procedure' in conditions:todos.append('previous_procedure_requires_known_pair')
        result['items'][identity]={'fields':selected,'todo':todos,
             'unmapped_keys':sorted(set(conditions)-set(selected)-({'additional_declaration_type'} if additional is not None else set()))}
        additions.append((identity,additional,source))
        result['todo'].extend({'line_id':identity,'reason':reason} for reason in todos)
    if additions and all(value is not None for _,value,_ in additions) and len({value for _,value,_ in additions})==1:
        result['scope_fields']=[{'field':'additional_declaration_type','path':'Declaration/additionalDeclarationType',
            'value':additions[0][1],'source':{'kind':'reviewed_goods_conditions','line_ids':[item[0] for item in additions],
             'binding':deepcopy(binding),'reference':{**additions[0][2]['reference'],'list_id':'17CMP'}}}]
    elif any(value is not None for _,value,_ in additions):
        result['todo'].append({'reason':'additional_type_not_uniform_across_selected_goods'})
        for identity,value,_ in additions:
            if value is not None:result['items'][identity]['unmapped_keys'].append('additional_declaration_type')
    return result
