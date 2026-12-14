"""Bounded transport to the SAME standalone document_text_worker; no extraction rules."""
import hashlib,os,selectors,stat,subprocess,sys,time
from pathlib import Path
from threading import BoundedSemaphore

# Same-process admission only; no queue, service or cross-process claim.
_OWNED_SLOTS=BoundedSemaphore(2)

class WorkingTextTransportError(ValueError):pass

def _source(worker):
    fd=None
    try:
        fd=os.open(worker,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        before=os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_uid!=0 or before.st_mode&0o022 or before.st_nlink!=1 or not 0<before.st_size<=262144:
            raise WorkingTextTransportError('working_text_worker_source_untrusted')
        data=bytearray()
        while len(data)<262145:
            chunk=os.read(fd,min(65536,262145-len(data)))
            if not chunk:break
            data.extend(chunk)
        stamp=lambda v:(v.st_dev,v.st_ino,v.st_size,v.st_mtime_ns,v.st_ctime_ns)
        if len(data)!=before.st_size or len(data)>262144 or stamp(os.fstat(fd))!=stamp(os.stat(worker,follow_symlinks=False)) or stamp(os.fstat(fd))!=stamp(before):
            raise WorkingTextTransportError('working_text_worker_source_changed')
        return hashlib.sha256(data).hexdigest(),stamp(before)
    finally:
        if fd is not None:
            try:os.close(fd)
            except OSError:raise WorkingTextTransportError('working_text_source_FD_finish_unknown') from None

def run_owned(command,data,timeout,ocr_options,proof,*,output_limit=2_000_000):
    if type(proof) is not dict or proof:
        raise WorkingTextTransportError('working_text_transport_contract')
    if not _OWNED_SLOTS.acquire(blocking=False):
        proof.update(started=False,creation_attempted=False,own_child_closed=True,
            pipe_cleanup_complete=True,stdout_complete=False)
        raise WorkingTextTransportError('working_text_worker_busy_never_started')
    try:
        return _run_owned(command,data,timeout,ocr_options,proof,output_limit=output_limit)
    finally:
        _OWNED_SLOTS.release()

def _run_owned(command,data,timeout,ocr_options,proof,*,output_limit=2_000_000):
    if (os.name!='posix' or type(proof) is not dict or proof or type(data) is not bytes or len(data)>35*1024*1024 or type(output_limit) is not int or output_limit not in {8192,2_000_000} or set(ocr_options)!={'DOCUMENT_TESSDATA','DOCUMENT_OCR_LANG'}):
        raise WorkingTextTransportError('working_text_transport_contract')
    proof.update(schema='WORKING_TEXT_OWNED_WORKER_V1',ocr_options=dict(ocr_options),started=False,creation_attempted=False,own_child_closed=True,pipe_cleanup_complete=True,stdout_complete=False)
    worker=Path(__file__).with_name('document_text_worker.py')
    if (type(command) is not list or any(type(v) is not str for v in command) or len(command) not in {5,6} or command[:4]!=[sys.executable,'-I','-B',str(worker)] or type(timeout) not in {int,float} or not 0<timeout<=120):
        raise WorkingTextTransportError('working_text_command_contract')
    metadata=command[4] in {'--dependency-metadata','--working-text-profile-metadata'}
    if (metadata and (len(command)!=5 or data or output_limit!=8192) or not metadata and (command[4]!='.pdf' or not data or output_limit!=2_000_000)):
        raise WorkingTextTransportError('working_text_command_purpose_mismatch')
    worker_sha,source_stamp=_source(worker)
    if worker_sha!='cb4eaab73301f0a32add751c5e5a0f9a6faeee8de93f954f9ad1c4d2bfc1c4ab':
        raise WorkingTextTransportError('working_text_worker_source_changed')
    # No parent env iteration/inheritance: only fixed process necessities + 2 validated public options.
    env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1',**ocr_options}
    proof.update(worker_source_sha256=worker_sha,environment_keys=sorted(env))
    end=time.monotonic()+timeout;p=None;selector=None;out=bytearray();position=0;error=None;returncode=None;pipe_errors=[];close_attempted=set()
    def close_stream(stream):
        if id(stream) in close_attempted:return
        close_attempted.add(id(stream))
        try:stream.close()
        except OSError:pipe_errors.append('pipe_close_unknown')
    try:
        proof.update(creation_attempted=True,own_child_closed=False,pipe_cleanup_complete=False)
        p=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,start_new_session=True)
        proof.update(started=True,pid=p.pid,started_unix=time.time(),started_monotonic=time.monotonic())
        selector=selectors.DefaultSelector();os.set_blocking(p.stdin.fileno(),False);os.set_blocking(p.stdout.fileno(),False)
        selector.register(p.stdin,selectors.EVENT_WRITE,'stdin');selector.register(p.stdout,selectors.EVENT_READ,'stdout')
        while selector.get_map():
            remaining=end-time.monotonic()
            if remaining<=0:raise WorkingTextTransportError('working_text_worker_timeout')
            for key,events in selector.select(min(.1,remaining)):
                if key.data=='stdin':
                    if position<len(data):
                        try:position+=os.write(key.fileobj.fileno(),memoryview(data)[position:position+65536])
                        except BlockingIOError:continue
                    if position==len(data):selector.unregister(p.stdin);close_stream(p.stdin)
                else:
                    try:chunk=os.read(key.fileobj.fileno(),min(65536,output_limit+1-len(out)))
                    except BlockingIOError:continue
                    if not chunk:selector.unregister(p.stdout);proof['stdout_complete']=True
                    else:
                        out.extend(chunk)
                        if len(out)>output_limit:raise WorkingTextTransportError('working_text_worker_output_limit')
        remaining=end-time.monotonic()
        if remaining<=0:raise WorkingTextTransportError('working_text_worker_timeout')
        returncode=p.wait(timeout=remaining)
        if returncode!=0:raise WorkingTextTransportError('working_text_worker_failed')
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
        error=exc if isinstance(exc,WorkingTextTransportError) else WorkingTextTransportError('working_text_worker_transport_failed')
    finally:
        if selector is not None:
            try:selector.close()
            except OSError:pipe_errors.append('selector_close')
        if p is not None:
            if p.poll() is None:
                try:p.kill()
                except OSError:pipe_errors.append('own_kill_unknown')
            try:returncode=p.wait(timeout=3);proof['own_child_closed']=p.poll() is not None
            except (OSError,subprocess.TimeoutExpired):proof['own_child_closed']=False
            for stream in [p.stdin,p.stdout]:
                if stream is not None and not stream.closed:
                    close_stream(stream)
            proof.update(returncode=returncode,completed_unix=time.time(),completed_monotonic=time.monotonic(),stdout_bytes=len(out),stdin_bytes=position)
        else:proof['own_child_closed']=not proof['creation_attempted'] # failed constructor is UNKNOWN, not absence proof
        proof['pipe_cleanup_complete']=not pipe_errors;proof['finish_errors']=pipe_errors
    if not proof['own_child_closed'] or pipe_errors:raise WorkingTextTransportError('working_text_worker_finish_unknown')
    if error is not None:raise error
    if not proof['stdout_complete'] or position!=len(data):raise WorkingTextTransportError('working_text_worker_stream_incomplete')
    after_sha,after_stamp=_source(worker)
    if source_stamp!=after_stamp or after_sha!=worker_sha:
        raise WorkingTextTransportError('working_text_worker_source_changed')
    return subprocess.CompletedProcess(command,returncode,bytes(out),None)
