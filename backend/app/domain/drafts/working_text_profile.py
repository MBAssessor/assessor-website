"""Exact nonsecret per-call OCR profile for the existing extractor; no OCR initialization."""
import hashlib,json,os,re,stat,sys,time
from pathlib import Path
from app.domain.drafts.working_sources import WorkingVersionConflict,require

PROFILE_ID='tessdata-fast-139ff127-eng-lit-rus-osd-v1'
COMMIT='139ff127aaee3cb0270fd29411fec75d610d728c'
MODELS={'eng':(4113088,'7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'),'lit':(3154896,'1e383df5b055583bc01cb5764ecdf74c540753f2cb3f8205e7105361da4bc989'),'rus':(3861738,'e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225')}
# OSD is the existing orientation-only model, not another recognition language.
ORIENTATION_MODELS={'osd':(10562727,'9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff')}
PROFILE_MODELS={**MODELS,**ORIENTATION_MODELS}
ROOTS=('/srv/assessor/test-releases','/srv/assessor/preparation-releases')

def _stamp(v):
    return (v.st_dev,v.st_ino,v.st_size,v.st_uid,v.st_gid,v.st_mode,v.st_nlink,v.st_mtime_ns,v.st_ctime_ns)

def configured_directory():
    # Source-bound payload layout, never a client path, ambient env or directory search.
    release=Path(__file__).resolve().parents[5]
    require(str(release.parent) in ROOTS and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,159}',release.name) is not None,'working_text_profile_root_unknown')
    return release/'tessdata'

def _close(fd,opened,failed):
    try:os.close(fd);opened.remove(fd)
    except OSError:
        failed.add(fd)
        raise WorkingVersionConflict('working_text_profile_FD_finish_unknown') from None

def _directory(path,opened,failed,end):
    require(path.is_absolute() and '..' not in path.parts,'working_text_profile_path_invalid')
    fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY);opened.append(fd)
    root=os.fstat(fd);require(stat.S_ISDIR(root.st_mode) and root.st_uid==0 and not root.st_mode&0o022,'working_text_profile_unsafe_root')
    for part in path.parts[1:]:
        require(time.monotonic()<end,'working_text_profile_timeout')
        nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);opened.append(nxt)
        _close(fd,opened,failed);fd=nxt
        v=os.fstat(fd);require(stat.S_ISDIR(v.st_mode) and v.st_uid==0 and not v.st_mode&0o022,'working_text_profile_unsafe_directory')
    return fd

def model_snapshot(directory=None):
    path=configured_directory() if directory is None else directory
    require(type(path) is type(Path()) and str(path.parent.parent) in ROOTS and path.name=='tessdata','working_text_profile_path_invalid')
    end=time.monotonic()+8;opened=[];failed=set();errors=[];result=[]
    try:
        d=_directory(path,opened,failed,end);directory_before=_stamp(os.fstat(d))
        for language,(size,pin) in PROFILE_MODELS.items():
            require(time.monotonic()<end,'working_text_profile_timeout')
            name=language+'.traineddata';fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d);opened.append(fd)
            before=os.fstat(fd)
            require(stat.S_ISREG(before.st_mode) and before.st_uid==0 and before.st_nlink==1 and not before.st_mode&0o022 and before.st_size==size,'working_text_model_metadata_invalid')
            digest=hashlib.sha256();count=0
            while count<size+1:
                require(time.monotonic()<end,'working_text_profile_timeout')
                chunk=os.read(fd,min(65536,size+1-count))
                if not chunk:break
                count+=len(chunk);digest.update(chunk)
            require(count==size and digest.hexdigest()==pin,'working_text_model_hash_mismatch')
            require(_stamp(os.fstat(fd))==_stamp(os.stat(name,dir_fd=d,follow_symlinks=False))==_stamp(before),'working_text_model_changed')
            _close(fd,opened,failed)
            result.append(dict(language=language,bytes=size,sha256=pin,stat=list(_stamp(before))))
        check=_directory(path,opened,failed,end)
        require(_stamp(os.fstat(check))==_stamp(os.fstat(d))==directory_before,'working_text_model_directory_changed')
        return dict(profile_id=PROFILE_ID,upstream_commit=COMMIT,models=result,model_directory_stat=list(directory_before),configured_public_path=str(path))
    except (OSError,ValueError,TypeError) as error:
        if isinstance(error,WorkingVersionConflict):raise
        raise WorkingVersionConflict('working_text_model_profile_unavailable') from error
    finally:
        # Never retry an ambiguous close; failure cannot become a readiness PASS.
        for fd in list(reversed(opened)):
            if fd in failed:continue
            try:_close(fd,opened,failed)
            except WorkingVersionConflict:errors.append('close_unknown')
        require(not opened and not errors,'working_text_profile_FD_finish_unknown')

def inspect_profile():
    require(os.name=='posix','working_text_linux_profile_required')
    snapshot=model_snapshot()
    from app.domain.drafts.working_text_transport import run_owned
    proof={};command=[sys.executable,'-I','-B',str(Path(__file__).with_name('document_text_worker.py')),'--working-text-profile-metadata']
    try:
        completed=run_owned(command,b'',8,options(snapshot),proof,output_limit=8192)
        def unique(pairs):
            value={}
            for key,item in pairs:
                require(key not in value,'working_text_profile_protocol')
                value[key]=item
            return value
        value=json.loads(completed.stdout,object_pairs_hook=unique)
        require(type(value) is dict and set(value)=={'schema','status','reason','configured_public_path','configured_languages','engine','models','model_directory_CAS','fd_cleanup_complete','document_IO','model_initialization'},'working_text_profile_protocol')
        require(value['schema']=='DOCUMENT_OCR_DEPENDENCY_METADATA_V1' and value['status']=='MATCHES_DOCUMENTED_DEPENDENCIES_METADATA_ONLY' and value['reason']=='DOCUMENTED_REFERENCE_MATCH' and value['configured_public_path']==snapshot['configured_public_path'] and value['configured_languages']=='eng+lit+rus' and value['model_directory_CAS'] is True and value['fd_cleanup_complete'] is True and value['document_IO'] is False and value['model_initialization'] is False,'working_text_dependency_preflight_HOLD')
        engine=value['engine'];require(type(engine) is dict and set(engine)=={'module_present','package_version','native_version'} and engine['module_present'] is True and engine['package_version']=='2.11.0' and engine['native_version']=='5.5.1','working_text_engine_reference_differs')
        require(type(value['models']) is list and len(value['models'])==len(MODELS),'working_text_profile_protocol')
        for item,(language,(size,pin)) in zip(value['models'],MODELS.items()):
            require(type(item) is dict and set(item)=={'language','bytes','sha256','reference_match','current_CAS'} and item['language']==language and type(item['bytes']) is int and item['bytes']==size and item['sha256']==pin and item['reference_match'] is True and item['current_CAS'] is True,'working_text_profile_protocol')
    except (OSError,ValueError,TypeError,KeyError) as error:
        if isinstance(error,WorkingVersionConflict):raise
        raise WorkingVersionConflict('working_text_dependency_preflight_unavailable') from error
    require(proof.get('own_child_closed') is True and proof.get('pipe_cleanup_complete') is True,'working_text_profile_worker_finish_unknown')
    snapshot.update(tesserocr_version=engine['package_version'],native_version=engine['native_version'],preflight_execution=proof,model_initialization=False,document_IO=False)
    return snapshot

def options(snapshot):
    require(type(snapshot) is dict and snapshot.get('profile_id')==PROFILE_ID,'working_text_profile_invalid')
    return {'DOCUMENT_TESSDATA':snapshot['configured_public_path'],'DOCUMENT_OCR_LANG':'eng+lit+rus'}

def recheck(snapshot):
    require(model_snapshot()=={k:v for k,v in snapshot.items() if k not in {'tesserocr_version','native_version','preflight_execution','model_initialization','document_IO'}},'working_text_profile_changed')
