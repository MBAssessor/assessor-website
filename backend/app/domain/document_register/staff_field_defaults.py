"""Only explicit per-staff defaults, never inferred procedures or offices."""
from copy import deepcopy
import sqlite3
from fastapi import HTTPException
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.declaration_preferences import get_preference,validate_settings,PreferenceSettings,_today
from app.services.customs_forms import profile,inspect

PATH=('additionalDeclarationType',)

def apply_default(proposal, preference, client_id, actor_id, *, reference_day):
    output=deepcopy(proposal)
    report={'status':'unconfigured','fields':[],'ready_for_submission':False,
            'preference_version':preference['version']}
    output['staff_defaults']=report
    value=preference['settings'].get('additional_declaration_type_default')
    if value is None:return output
    nodes=[n for n in output['declaration'].get('children',[]) if n['tag']==PATH[0]]
    if len(nodes)>1 or (nodes and nodes[0].get('text','') not in ('',value)):
        report.update(status='conflict',reason='staff_default_existing_value_conflict');return output
    _set_leaf(output['declaration'],profile(output['profile_id'])['tree'],PATH,value)
    report.update(status='proposed',fields=[{'field':'additional_declaration_type',
        'path':'Declaration/additionalDeclarationType','value':value,
        'source':{'kind':'staff_declaration_preferences','client_id':client_id,'actor_id':actor_id,
                  'preference_version':preference['version'],
                  'preference_sha256':packages._digest(preference['settings']),
                  'reference_day':reference_day,'list_id':'17CMP'}}])
    output['inspection']=inspect(output['profile_id'],output['declaration'])
    return output

def augment_proposal(db, client_id, actor_id, proposal):
    preference=get_preference(db,client_id=client_id,user_id=actor_id)
    value=preference['settings'].get('additional_declaration_type_default')
    if value is not None:
        try:day=validate_settings(PreferenceSettings(additional_declaration_type_default=value))
        except (HTTPException,OSError,sqlite3.Error):
            output=deepcopy(proposal)
            output['staff_defaults']={'status':'unavailable','fields':[],
                'reason':'staff_default_reference_unavailable_or_invalid','ready_for_submission':False}
            return output
    else:day=_today()
    return apply_default(proposal,preference,client_id,actor_id,reference_day=day)
