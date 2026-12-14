"""Mount alongside reference_data; no declaration-write endpoint is introduced."""
from fastapi import APIRouter,Depends,Query,Request
from app.core.deps import get_db,get_current_user
from app.services.audit import log_event
from app.services.party_import import FileIn
from app.services.goods_catalogue import (GoodsIn,GoodsSelectionIn,GoodsImportIn,guard,list_goods,get_goods,
    create_goods,update_goods,select_goods,parse_goods_catalogue_file,preview_import,commit_import)

router=APIRouter(prefix='/reference-data/goods-catalogue',tags=['goods-catalogue'])

@router.get('')
def catalogue(q:str=Query('',max_length=150),offset:int=Query(0,ge=0,le=1000000),include_inactive:bool=False,all_clients:bool=False,db=Depends(get_db),current_user=Depends(get_current_user)):
    return list_goods(db,current_user,q=q,offset=offset,include_inactive=include_inactive,all_clients=all_clients)

@router.post('')
def create(payload:GoodsIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    result=create_goods(db,current_user,payload)
    log_event(db,'goods_catalogue.created',current_user.client_id,current_user.id,request,{'id':result['id']})
    return result

@router.post('/import/parse')
def parse(payload:FileIn,current_user=Depends(get_current_user)):
    guard(current_user);return parse_goods_catalogue_file(payload)

@router.post('/import/preview')
def preview(payload:GoodsImportIn,db=Depends(get_db),current_user=Depends(get_current_user)):
    return preview_import(db,current_user,payload)

@router.post('/import/commit')
def commit(payload:GoodsImportIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    result=commit_import(db,current_user,payload)
    log_event(db,'goods_catalogue.imported',current_user.client_id,current_user.id,request,{'created_ids':result['ids'],'skipped':result['skipped']})
    return result

@router.get('/{ident}')
def get(ident:str,all_clients:bool=False,db=Depends(get_db),current_user=Depends(get_current_user)):
    return get_goods(db,current_user,ident,all_clients=all_clients)

@router.patch('/{ident}')
def update(ident:str,payload:GoodsIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    result=update_goods(db,current_user,ident,payload)
    log_event(db,'goods_catalogue.updated',current_user.client_id,current_user.id,request,{'id':result['id'],'version':result['version'],'active':result['active']})
    return result

@router.post('/{ident}/selection')
def selection(ident:str,payload:GoodsSelectionIn,db=Depends(get_db),current_user=Depends(get_current_user)):
    return select_goods(db,current_user,ident,payload)
