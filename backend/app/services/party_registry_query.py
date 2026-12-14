"""Allowlisted party-list filters/order applied before bounded pagination."""
import json
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import text

COLUMNS = frozenset(('eori','company_code','name','representative_name','certificate_number','address',
                     'phone','email','bank_account','bank_code','bank_name','passport_number','personal_code',
                     'manager','notes','pm_user_code','vat_number','trusted'))


class ColumnKey(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    key: str = Field(min_length=1, max_length=40)

    @field_validator('key')
    @classmethod
    def allowed_key(cls, value):
        if value not in COLUMNS:
            raise ValueError('unknown registry column')
        return value


class ColumnFilter(ColumnKey):
    operator: Literal['contains','eq','starts_with','is_empty','is_not_empty']
    value: str = Field(default='', max_length=150)


class ColumnOrder(ColumnKey):
    direction: Literal['asc','desc']


def _array(raw, model, maximum, field):
    if not isinstance(raw, str) or len(raw) > (12000 if field == 'filters' else 2048):
        raise HTTPException(422, 'Netinkamas registro sąrašo parametras: '+field)
    try:
        value = json.loads(raw)
        if not isinstance(value, list) or len(value) > maximum:
            raise ValueError('array bound')
        result = [model.model_validate(item) for item in value]
        if model is ColumnFilter:
            for item in result:
                if item.operator in ('is_empty','is_not_empty'):
                    if item.value:
                        raise ValueError('empty operator has no value')
                elif item.key == 'trusted' and item.value not in ('true','false'):
                    raise ValueError('trusted must be true or false')
        return result
    except (ValueError, TypeError, ValidationError):
        raise HTTPException(422, 'Netinkamas registro sąrašo parametras: '+field) from None


def _escape(value):
    return value.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')


def _expressions(dialect):
    def detail(key):
        # key is selected only from this fixed, server-owned whitelist.
        if dialect == 'postgresql':
            return "COALESCE((p.details_json::jsonb ->> '"+key+"'), '')"
        return "COALESCE(json_extract(p.details_json, '$."+key+"'), '')"
    expr = {key:detail(key) for key in COLUMNS if key not in ('eori','name','address','trusted')}
    expr.update({key:'COALESCE(p.'+key+", '')" for key in ('eori','name')})
    def joined(first, second):
        first='trim('+first+')';second='trim('+second+')'
        return 'trim('+first+" || CASE WHEN "+second+" <> '' THEN ' ' || "+second+" ELSE '' END)"
    # Native columns show both stored lines as one displayed name. Query the
    # same value; never concatenate or alter the underlying registry data.
    expr['name']=joined(expr['name'],detail('name2'))
    expr['bank_name']=joined(expr['bank_name'],detail('bank_name2'))
    expr['address'] = "trim(COALESCE(p.street, '')"+''.join(
        " || CASE WHEN COALESCE(p."+key+", '') <> '' THEN ' ' || p."+key+" ELSE '' END"
        for key in ('country','postcode','city'))+')'
    raw = detail('trusted')
    # Missing legacy trusted means false, matching the card's checkbox.
    expr['trusted'] = "CASE WHEN "+raw+(" = 'true'" if dialect == 'postgresql' else ' = 1')+" THEN 'true' ELSE 'false' END"
    return expr


def query_parties(db, *, client_id, q='', include_inactive=False, registry_kind=None,
                  offset=0, all_clients=False, filters='[]', sort='[]', group='[]'):
    selected_filters = _array(filters, ColumnFilter, 18, 'filters')
    selected_sort = _array(sort, ColumnOrder, 3, 'sort')
    selected_group = _array(group, ColumnOrder, 3, 'group')
    if type(offset) is not int or not 0 <= offset <= 1000000:
        raise HTTPException(422, 'Netinkama registro puslapio pradžia.')
    if not isinstance(q, str) or len(q) > 150:
        raise HTTPException(422, 'Per ilga registro paieška.')
    dialect = db.get_bind().dialect.name
    if dialect not in ('postgresql','sqlite'):
        raise HTTPException(503, 'Registro paieška nepalaiko šios duomenų bazės.')
    fold = 'lower'
    if dialect == 'sqlite':
        # SQLite lower() is ASCII-only; match PostgreSQL Unicode lower() for
        # Lithuanian text without changing stored values or DB schema.
        db.connection().connection.driver_connection.create_function(
            'assessor_registry_lower', 1, lambda value:str(value or '').lower(), deterministic=True)
        fold = 'assessor_registry_lower'
    expr = _expressions(dialect)
    clauses = ['(:all_clients=1 OR p.client_id=:cid)',
               '('+fold+'('+expr['name']+") LIKE :q ESCAPE '\\' OR "+fold+"(p.eori) LIKE :q ESCAPE '\\')"]
    args = {'cid':client_id, 'all_clients':int(all_clients), 'q':'%'+_escape(q.lower())+'%', 'offset':offset}
    if not include_inactive:
        clauses.append('p.active=1')
    if registry_kind:
        clauses.append('p.registry_kind=:kind');args['kind']=registry_kind
    for i,item in enumerate(selected_filters):
        column = expr[item.key]
        if item.operator in ('is_empty','is_not_empty'):
            clauses.append('('+column+") "+('=' if item.operator=='is_empty' else '<>')+" ''")
            continue
        bind = 'filter_'+str(i);value=item.value.lower()
        if item.operator == 'eq':
            clauses.append(fold+'('+column+') = :'+bind);args[bind]=value
        else:
            clauses.append(fold+'('+column+") LIKE :"+bind+" ESCAPE '\\'")
            args[bind]=('%' if item.operator=='contains' else '')+_escape(value)+'%'
    order=[];used=set()
    for grouping,items in ((True,selected_group),(False,selected_sort)):
        for item in items:
            if item.key in used:
                continue
            used.add(item.key);direction=item.direction.upper()
            order.append(fold+'('+expr[item.key]+') '+direction)
            # UI group headers use the exact displayed value. Keep case-only
            # variants contiguous before sorting records within each group.
            if grouping:
                order.append('('+expr[item.key]+') '+direction)
    # Keep the old default name,id order unchanged and deterministic ties for
    # custom views. Grouping orders rows; it never drops/aggregates records.
    if 'name' not in used:
        order.append('p.name ASC')
    order.append('p.id ASC')
    where=' AND '.join(clauses)
    total=db.execute(text('SELECT count(*) FROM declaration_parties p WHERE '+where),args).scalar_one()
    rows=db.execute(text('SELECT p.* FROM declaration_parties p WHERE '+where+' ORDER BY '+', '.join(order)+' LIMIT 101 OFFSET :offset'),args).mappings().all()
    return {'rows':rows[:100], 'has_more':len(rows)>100, 'total':int(total)}
