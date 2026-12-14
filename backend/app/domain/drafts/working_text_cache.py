"""Private per-request result cache for SAME-request recovery, never an OCR runner."""
import hashlib,json,os,stat
from uuid import UUID
from pathlib import Path
from app.domain.drafts.working_sources import WorkingVersionConflict,require

LEAF='RETURNED-RESULT.json';MAX_BYTES=2_100_000

def _stamp(v):return (v.st_dev,v.st_ino,v.st_size,v.st_mode,v.st_uid,v.st_gid,v.st_nlink,v.st_mtime_ns,v.st_ctime_ns)

def _close(fd,opened,failed):
    try:os.close(fd);opened.remove(fd)
    except OSError:
        failed.add(fd);raise WorkingVersionConflict('working_text_cache_FD_finish_unknown') from None

def _directory(path,create,opened,failed,create_from=None):
    require(type(path) is type(Path()) and path.is_absolute() and '..' not in path.parts,'working_text_cache_path_invalid')
    fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY);opened.append(fd)
    root=os.fstat(fd);require(stat.S_ISDIR(root.st_mode) and root.st_uid==0 and not root.st_mode&0o022,'working_text_cache_root_invalid')
    current=Path('/')
    for part in path.parts[1:]:
        current=current/part
        try:nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
        except FileNotFoundError:
            if not create:raise
            require(create_from is not None and (current==create_from or create_from in current.parents),'working_text_cache_original_parent_missing')
            os.mkdir(part,0o700,dir_fd=fd);nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
        opened.append(nxt);_close(fd,opened,failed);fd=nxt
        st=os.fstat(fd);require(stat.S_ISDIR(st.st_mode) and st.st_uid in {0,os.geteuid()} and not st.st_mode&0o022,'working_text_cache_ancestry_invalid')
    return fd

def ensure_directory(path):
    opened=[];failed=set()
    try:
        require(path.parent.parent.name=='working-text' and path.parent.parent.parent.name=='artifacts' and path.parent.name.isdigit() and int(path.parent.name)>0 and str(UUID(path.name))==path.name,'working_text_cache_namespace_invalid')
        d=_directory(path,True,opened,failed,create_from=path.parents[2]);st=os.fstat(d)
        require(st.st_uid==os.geteuid() and stat.S_IMODE(st.st_mode)==0o700,'working_text_cache_private_directory_required')
    finally:
        for fd in list(reversed(opened)):
            if fd in failed:continue
            try:_close(fd,opened,failed)
            except WorkingVersionConflict:pass
        require(not opened and not failed,'working_text_cache_FD_finish_unknown')

def write(path,value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
    require(0<len(raw)<=MAX_BYTES,'working_text_cache_budget')
    opened=[];failed=set()
    try:
        d=_directory(path,False,opened,failed);fd=os.open(LEAF,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=d);opened.append(fd)
        offset=0
        while offset<len(raw):
            n=os.write(fd,memoryview(raw)[offset:]);require(n>0,'working_text_cache_write_incomplete');offset+=n
        os.fsync(fd);_close(fd,opened,failed);os.fsync(d)
        return hashlib.sha256(raw).hexdigest()
    finally:
        for fd in list(reversed(opened)):
            if fd in failed:continue
            try:_close(fd,opened,failed)
            except WorkingVersionConflict:pass
        require(not opened and not failed,'working_text_cache_FD_finish_unknown')

def read(path):
    opened=[];failed=set()
    try:
        try:d=_directory(path,False,opened,failed)
        except FileNotFoundError:return None
        try:fd=os.open(LEAF,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
        except FileNotFoundError:return None
        opened.append(fd);before=os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid==os.geteuid() and before.st_nlink==1 and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=MAX_BYTES,'working_text_cache_metadata_invalid')
        data=bytearray()
        while len(data)<MAX_BYTES+1:
            chunk=os.read(fd,min(65536,MAX_BYTES+1-len(data)))
            if not chunk:break
            data.extend(chunk)
        require(len(data)==before.st_size and len(data)<=MAX_BYTES and _stamp(os.fstat(fd))==_stamp(os.stat(LEAF,dir_fd=d,follow_symlinks=False))==_stamp(before),'working_text_cache_changed')
        def unique(pairs):
            v={}
            for k,item in pairs:require(k not in v,'working_text_cache_protocol');v[k]=item
            return v
        def invalid_constant(value):raise WorkingVersionConflict('working_text_cache_nonfinite')
        value=json.loads(data,object_pairs_hook=unique,parse_constant=invalid_constant)
        require(type(value) is dict,'working_text_cache_protocol')
        return value,hashlib.sha256(data).hexdigest()
    finally:
        for fd in list(reversed(opened)):
            if fd in failed:continue
            try:_close(fd,opened,failed)
            except WorkingVersionConflict:pass
        require(not opened and not failed,'working_text_cache_FD_finish_unknown')
