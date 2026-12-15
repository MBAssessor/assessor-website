"""Real PG/FS regressions for durable intake quotas and per-UID progress."""
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
import asyncio
import io
import json
import multiprocessing

import pytest
from sqlalchemy import create_engine, select, text
from starlette.datastructures import UploadFile

from daybreak_pg_fixture import pg_security_db, create_tables
from app.core.config import settings
from app.models.imap_mailbox import ImapMailbox
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.document_ingest import DocumentIngest
from app.models.order_draft import OrderDraft
from app.models.draft_document import DraftDocument
from app.models.audit_log import AuditLog
from app.services import storage_budget as budget, document_pipeline as pipeline
from app.services import imap_pipeline_recovery as recovery
from app.services.imap_ingest import ImapIngestService, ImapIngestError, PermanentMimeError

MIGRATION = Path(__file__).parents[1] / 'app/db/migrations/postgresql/0200_document_storage_budget.sql'
DOWN = MIGRATION.with_name('0200_document_storage_budget__rollback.sql')


@pytest.fixture
def intake(pg_security_db, monkeypatch, tmp_path):
    engine, sessions = pg_security_db
    create_tables(engine, [ImapMailbox, InboundMessage, InboundMessageAttachment,
                           DocumentIngest, OrderDraft, DraftDocument, AuditLog])
    with engine.begin() as conn:
        conn.exec_driver_sql(MIGRATION.read_text())
    monkeypatch.setattr(budget, 'engine', engine)
    for scope in ('GLOBAL', 'MAILBOX', 'SENDER', 'CLIENT'):
        monkeypatch.setattr(settings, 'STORAGE_QUOTA_' + scope + '_BYTES', 10 * 1024 * 1024)
        monkeypatch.setattr(settings, 'STORAGE_QUOTA_' + scope + '_JOBS', 100)
    monkeypatch.setattr(settings, 'STORAGE_QUOTA_MIN_FREE_BYTES', 0)
    monkeypatch.setattr(settings, 'INBOUND_AUTO_ASSIGN_CLIENT', True)
    monkeypatch.setattr(pipeline, 'get_imap_storage_dir', lambda: tmp_path)
    with sessions() as db:
        db.add(ImapMailbox(id=1, host='mail.test.invalid', port=993,
                           username='intake@test.invalid', mailbox='INBOX'))
        db.commit()
    service = ImapIngestService(host='mail.test.invalid', port=993,
        username='intake@test.invalid', password='synthetic', mailbox='INBOX',
        storage_root=tmp_path, mailbox_id=1)
    return SimpleNamespace(engine=engine, sessions=sessions, root=tmp_path, service=service)


def mail(filename='ok.txt', payload=b'accepted', sender='Known Client <client@example.test>'):
    msg = EmailMessage()
    msg['From'] = sender
    msg['Subject'] = 'Synthetic isolated intake'
    msg['Authentication-Results'] = 'untrusted.invalid; spf=pass; dkim=pass; dmarc=pass'
    msg.set_content('Synthetic test')
    msg.add_attachment(payload, maintype='application', subtype='octet-stream', filename=filename)
    return msg.as_bytes()


class Mailbox:
    def __init__(self, messages, generation=7):
        self.messages, self.generation, self.closed = messages, generation, False
    def response(self, name):
        assert name == 'UIDVALIDITY'
        return name, [str(self.generation).encode()]
    def logout(self):
        self.closed = True


def connect(intake, monkeypatch, messages, generation=7):
    box = Mailbox(messages, generation)
    monkeypatch.setattr(intake.service, '_connect', lambda: box)
    monkeypatch.setattr(intake.service, '_search_uids',
                        lambda imap, since: [u for u in sorted(messages) if since is None or u > since])
    def fetch(imap, uid):
        value = messages[uid]
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(intake.service, '_fetch_message', fetch)
    return box


def cursor(intake):
    with intake.sessions() as db:
        return db.get(ImapMailbox, 1).last_uid


@pytest.mark.parametrize('bad', [mail('bad.exe'), mail(payload=b'')])
def test_rejected_attachment_commits_receipt_and_later_uid(intake, monkeypatch, bad):
    box = connect(intake, monkeypatch, {1: bad, 2: mail()})
    # Even a known presentation sender and legacy enable flag confer no tenant.
    monkeypatch.setattr(intake.service, '_resolve_suggested_client_id',
                        lambda *args: pytest.fail('From must not authorize intake'))
    with intake.sessions() as db:
        stats = intake.service.ingest(db=db, since_uid=None)
    assert stats['processed'] == 1 and cursor(intake) == 2 and box.closed
    with intake.sessions() as db:
        messages = list(db.scalars(select(InboundMessage)))
        assert len(messages) == 1 and messages[0].client_id is None and messages[0].order_id is None
        jobs = list(db.scalars(select(DocumentIngest)))
        assert len(jobs) == 1 and jobs[0].client_id is None
        assert (jobs[0].work_status, jobs[0].error_code) == ('BLOCKED', 'source_client_unassigned')
        assert list(db.scalars(select(OrderDraft))) == []
        events = list(db.scalars(select(AuditLog)))
        rejected = [json.loads(e.meta_json) for e in events if e.event_type == 'admin.imap.message_skipped']
        assert len(rejected) == 1 and rejected[0]['uid'] == 1
        assert sum(e.event_type == 'admin.imap.uid_committed' for e in events) == 2


def test_earlier_uid_commit_survives_later_transport_failure_and_restart(intake, monkeypatch):
    box = connect(intake, monkeypatch, {1: mail(), 2: OSError('synthetic temporary transport')})
    with intake.sessions() as db, pytest.raises(OSError):
        intake.service.ingest(db=db, since_uid=None)
    assert cursor(intake) == 1 and box.closed
    connect(intake, monkeypatch, {1: mail(), 2: mail(payload=b'second')})
    with intake.sessions() as db:
        assert intake.service.ingest(db=db, since_uid=cursor(intake))['processed'] == 1
    assert cursor(intake) == 2
    with intake.sessions() as db:
        assert len(list(db.scalars(select(InboundMessage)))) == 2


@pytest.mark.parametrize('error', [ValueError('unexpected'), TypeError('unexpected'),
                                  ImapIngestError('unknown'), budget.StorageBudgetExceeded('quota')])
def test_unknown_validation_errors_are_not_permanent_rejections(intake, monkeypatch, error):
    connect(intake, monkeypatch, {1: mail()})
    def fail(*args):
        raise error
    monkeypatch.setattr(intake.service, '_validated_parts', fail)
    with intake.sessions() as db, pytest.raises(type(error)):
        intake.service.ingest(db=db, since_uid=None)
    assert cursor(intake) is None
    with intake.sessions() as db:
        assert not db.scalar(select(AuditLog).where(AuditLog.event_type == 'admin.imap.message_skipped'))
    assert list(intake.root.iterdir()) == []


def test_quota_defers_before_raw_and_does_not_advance_cursor(intake, monkeypatch):
    monkeypatch.setattr(settings, 'STORAGE_QUOTA_MAILBOX_BYTES', 1)
    connect(intake, monkeypatch, {1: mail(), 2: mail()})
    with intake.sessions() as db, pytest.raises(budget.StorageBudgetExceeded):
        intake.service.ingest(db=db, since_uid=None)
    assert cursor(intake) is None and list(intake.root.iterdir()) == []
    with intake.sessions() as db:
        assert not db.scalar(select(InboundMessage))
        assert not db.scalar(select(AuditLog).where(AuditLog.event_type == 'admin.imap.message_skipped'))


def test_uidvalidity_change_never_reuses_old_cursor(intake, monkeypatch):
    connect(intake, monkeypatch, {1: mail()})
    with intake.sessions() as db:
        intake.service.ingest(db=db, since_uid=None)
    connect(intake, monkeypatch, {2: mail()}, generation=8)
    with intake.sessions() as db, pytest.raises(ImapIngestError, match='uid_validity_changed'):
        intake.service.ingest(db=db, since_uid=1)
    assert cursor(intake) == 1


def test_temp_and_publication_are_precharged_and_enqueue_cannot_reuse_credit(intake):
    payload = b'12345678'
    meta = pipeline.store_bytes(payload, 'ok.txt', 'text/plain', root=intake.root)
    with intake.engine.connect() as conn:
        assert conn.execute(text("SELECT reserved_bytes,reserved_jobs FROM storage_quota_usage WHERE scope='global'")).one() == (16, 1)
    with intake.sessions() as db:
        job = pipeline.enqueue(db, meta, source='draft_upload')
        db.rollback()
    # Business rollback does not erase the file, debit or unique job claim.
    with intake.sessions() as db, pytest.raises(RuntimeError, match='job_allocation_required'):
        pipeline.enqueue(db, meta, source='draft_upload')
    job = SimpleNamespace(**meta, scan_status='CLEAN')
    pipeline._promote(job, payload)
    pipeline._promote(job, payload)  # Existing exact same file is reused, not copied.
    assert sum(p.stat().st_size for p in intake.root.rglob('*') if p.is_file()) == 16
    with intake.engine.connect() as conn:
        assert conn.execute(text("SELECT reserved_bytes FROM storage_quota_usage WHERE scope='global'")).scalar_one() == 16


def _process_reserve(url, schema, root, name, queue):
    # New physical DB connection and module state, as after a worker restart.
    budget.engine = create_engine(url, connect_args={'options': '-csearch_path=' + schema})
    for kind in ('GLOBAL', 'MAILBOX', 'SENDER', 'CLIENT'):
        setattr(settings, 'STORAGE_QUOTA_' + kind + '_BYTES', 60)
        setattr(settings, 'STORAGE_QUOTA_' + kind + '_JOBS', 100)
    settings.STORAGE_QUOTA_MIN_FREE_BYTES = 0
    try:
        target = Path(root) / name
        reservation = budget.reserve(Path(root), target, 20, jobs=1,
                                     context={'mailbox':'one', 'sender':'one'})
        with target.open('xb') as f:
            f.write(b'x' * 20)
        budget.written(reservation)
        queue.put('written')
    except budget.StorageBudgetExceeded:
        queue.put('deferred')
    finally:
        budget.engine.dispose()


def test_concurrent_processes_and_restart_cannot_overspend(intake):
    with intake.engine.connect() as conn:
        schema = conn.execute(text('SELECT current_schema()')).scalar_one()
    ctx = multiprocessing.get_context('fork')
    queue = ctx.Queue()
    processes = [ctx.Process(target=_process_reserve, args=(str(intake.engine.url), schema,
                   str(intake.root), str(i), queue)) for i in range(5)]
    try:
        for p in processes:
            p.start()
        for p in processes:
            p.join(15)
            assert p.exitcode == 0
        results = [queue.get(timeout=3) for p in processes]
        assert results.count('written') == 3 and results.count('deferred') == 2
        assert sum(p.stat().st_size for p in intake.root.iterdir()) == 60
        with intake.engine.connect() as conn:
            assert conn.execute(text("SELECT reserved_bytes,reserved_jobs FROM storage_quota_usage WHERE scope='global'")).one() == (60, 3)
    finally:
        for p in processes:
            if p.is_alive():
                p.terminate()
                p.join()
        queue.close()


def test_unknown_existing_root_and_used_rollback_fail_closed(intake):
    (intake.root / 'legacy').write_bytes(b'old')
    with pytest.raises(RuntimeError, match='baseline_requires_operator_review'):
        budget.reserve(intake.root, intake.root / 'new', 10)
    with intake.engine.begin() as conn:
        conn.exec_driver_sql(DOWN.read_text())
        conn.exec_driver_sql(DOWN.read_text())
        conn.exec_driver_sql(MIGRATION.read_text())
        conn.exec_driver_sql(MIGRATION.read_text())
    root = intake.root / 'fresh'
    root.mkdir()
    budget.reserve(root, root / 'not-yet-written', 10)
    with pytest.raises(Exception, match='used_ledger_requires_verified_archive'):
        with intake.engine.begin() as conn:
            conn.exec_driver_sql(DOWN.read_text())


def test_new_uuid_after_rollback_requires_new_debit(intake, monkeypatch):
    monkeypatch.setattr(settings, 'STORAGE_QUOTA_GLOBAL_BYTES', 20)
    first = pipeline.store_bytes(b'12345678', 'one.txt', 'text/plain', root=intake.root)
    with intake.sessions() as db:
        pipeline.enqueue(db, first, source='draft_upload')
        db.rollback()
    with pytest.raises(budget.StorageBudgetExceeded):
        pipeline.store_bytes(b'12345678', 'two.txt', 'text/plain', root=intake.root)
    assert sum(p.stat().st_size for p in intake.root.rglob('*') if p.is_file()) == 8


@pytest.mark.parametrize('scope', ['GLOBAL','MAILBOX','SENDER','CLIENT'])
@pytest.mark.parametrize('dimension', ['BYTES','JOBS'])
def test_each_scope_limit_is_checked_atomically_before_any_write(intake, monkeypatch, scope, dimension):
    monkeypatch.setattr(settings, 'STORAGE_QUOTA_' + scope + '_' + dimension, 1)
    with pytest.raises(budget.StorageBudgetExceeded):
        budget.reserve(intake.root, intake.root/'new', 2, jobs=2,
                       context={'mailbox':'one', 'sender':'one', 'client_id':2})
    assert list(intake.root.iterdir()) == []
    with intake.engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM storage_quota_reservations')).scalar_one() == 0
        assert conn.execute(text('SELECT count(*) FROM storage_quota_usage')).scalar_one() == 0


def test_quota_infrastructure_failure_after_raw_defers_and_preserves_charge(intake, monkeypatch):
    raw = mail()
    connect(intake, monkeypatch, {1:raw})
    real_store = pipeline.store_bytes
    def fail(*args, **kwargs):
        raise OSError('synthetic disk failure')
    monkeypatch.setattr(pipeline, 'store_bytes', fail)
    with intake.sessions() as db, pytest.raises(OSError):
        intake.service.ingest(db=db, since_uid=None)
    assert cursor(intake) is None
    with intake.engine.connect() as conn:
        assert conn.execute(text("SELECT reserved_bytes FROM storage_quota_usage WHERE scope='global'")).scalar_one() == len(raw)
    monkeypatch.setattr(pipeline, 'store_bytes', real_store)
    with intake.sessions() as db:
        intake.service.ingest(db=db, since_uid=None)
    assert cursor(intake) == 1
    with intake.engine.connect() as conn:
        assert conn.execute(text("SELECT reserved_bytes FROM storage_quota_usage WHERE scope='global'")).scalar_one() == 2*len(raw)+2*len(b'accepted')


def test_mailbox_lease_remains_exclusive_across_business_commits(intake):
    with intake.sessions() as first, intake.sessions() as second:
        with recovery.provider_lock(first, 'same-mailbox') as check:
            first.commit()
            check()
            with pytest.raises(recovery.IngestRecoveryError, match='provider_busy'):
                with recovery.provider_lock(second, 'same-mailbox'):
                    pytest.fail('competing poller entered')
        with recovery.provider_lock(second, 'same-mailbox') as check:
            check()


@pytest.mark.parametrize('kind', ['size','count','message'])
def test_finite_mime_size_and_count_rejections(intake, monkeypatch, kind):
    raw = mail(payload=b'12')
    from email import message_from_bytes
    msg = message_from_bytes(raw)
    if kind == 'size':
        monkeypatch.setattr(pipeline, 'MAX_FILE_BYTES', 1)
        reason = 'file_size_limit'
    elif kind == 'count':
        monkeypatch.setattr(pipeline, 'MAX_ATTACHMENTS', 0)
        reason = 'attachment_count_limit'
    else:
        monkeypatch.setattr(pipeline, 'MAX_MESSAGE_BYTES', 1)
        reason = 'message_size_limit'
    with pytest.raises(PermanentMimeError, match=reason):
        intake.service._validated_parts(msg, raw)


def test_authorized_upload_clients_have_distinct_budgets(intake, monkeypatch):
    monkeypatch.setattr(settings, 'STORAGE_QUOTA_CLIENT_BYTES', 16)
    def upload(client):
        return asyncio.run(pipeline.store_upload(UploadFile(io.BytesIO(b'12345678'), filename='test.txt'),
                          root=intake.root, quota_context={'client_id':client}))
    upload(1)
    with pytest.raises(budget.StorageBudgetExceeded, match='client'):
        upload(1)
    upload(2)
    with intake.engine.connect() as conn:
        rows = list(conn.execute(text("SELECT scope_key,reserved_bytes FROM storage_quota_usage WHERE scope='client' ORDER BY scope_key")))
        assert rows == [('1',16),('2',16)]


@pytest.mark.parametrize('uid', [2147483648,4294967295])
def test_unsigned_imap_uid_is_durable_on_postgresql(intake, monkeypatch, uid):
    connect(intake, monkeypatch, {uid:mail()})
    with intake.sessions() as db:
        assert intake.service.ingest(db=db, since_uid=None)['last_uid'] == uid
    assert cursor(intake) == uid
    with intake.engine.connect() as conn:
        assert conn.execute(text("SELECT data_type FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='imap_mailboxes' AND column_name='last_uid'")).scalar_one() == 'bigint'


@pytest.mark.parametrize('scan_status', ['CLEAN','INFECTED'])
def test_real_pg_queue_scan_and_publication_keep_prepaid_bound(intake, scan_status):
    from app.services.document_scanner import ScanVerdict
    meta = pipeline.store_bytes(b'original', 'one.txt', 'text/plain', root=intake.root)
    with intake.sessions() as db:
        job = pipeline.enqueue(db, meta, source='draft_upload')
        db.commit()
        assert pipeline.run_one(db, SimpleNamespace(scan=lambda _:ScanVerdict(scan_status)),
                                extractor=lambda *args: {'text':'synthetic','warnings':[],'locations':[]})
        db.refresh(job)
        assert job.scan_status == scan_status
        assert job.work_status == ('COMPLETE' if scan_status=='CLEAN' else 'BLOCKED')
    assert sum(p.stat().st_size for p in intake.root.rglob('*') if p.is_file()) == 16


def test_image_artifact_is_reserved_before_extractor_writes(intake, monkeypatch):
    from app.services.document_scanner import ScanVerdict
    from app.domain.drafts import text_extract
    import hashlib
    for kind in ('GLOBAL','CLIENT'):
        monkeypatch.setattr(settings, 'STORAGE_QUOTA_'+kind+'_BYTES', 64*1024*1024)
    def extract(data, filename, mime, *, artifact_directory):
        with intake.engine.connect() as conn:
            assert conn.execute(text("SELECT reserved_bytes FROM storage_quota_usage WHERE scope='global'")).scalar_one() == 16+pipeline.MAX_NORMALIZED_ARTIFACT_BYTES
        target = artifact_directory/'normalized.pdf'
        encoded = b'%PDF-synthetic'
        with target.open('xb') as f:
            f.write(encoded)
        return {'text':'synthetic','warnings':[],'locations':[], 'normalized_artifact':{
            'filename':target.name,'size_bytes':len(encoded),'sha256':hashlib.sha256(encoded).hexdigest()}}
    monkeypatch.setattr(text_extract, 'extract_clean_document', extract)
    meta = pipeline.store_bytes(b'original', 'one.png', 'image/png', root=intake.root)
    with intake.sessions() as db:
        job = pipeline.enqueue(db, meta, source='draft_upload')
        db.commit()
        pipeline.run_one(db, SimpleNamespace(scan=lambda _:ScanVerdict('CLEAN')))
        db.refresh(job)
        assert job.work_status == 'COMPLETE'
        assert job.extraction['normalized_artifact']['storage_key'].endswith('/normalized.pdf')
    with intake.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM storage_quota_reservations WHERE state='WRITTEN'")).scalar_one() == 2


def test_artifact_quota_failure_precedes_directory_and_extractor(intake, monkeypatch):
    from app.services.document_scanner import ScanVerdict
    from app.domain.drafts import text_extract
    monkeypatch.setattr(text_extract, 'extract_clean_document',
                        lambda *args,**kwargs: pytest.fail('must reserve before extractor'))
    meta = pipeline.store_bytes(b'original', 'one.png', 'image/png', root=intake.root)
    with intake.sessions() as db:
        job = pipeline.enqueue(db, meta, source='draft_upload')
        db.commit()
        pipeline.run_one(db, SimpleNamespace(scan=lambda _:ScanVerdict('CLEAN')))
        db.refresh(job)
        assert job.work_status == 'FAILED'
    assert not list(intake.root.rglob('artifacts'))


def test_normalized_image_encoding_is_bounded_and_exclusive_before_disk_write(intake, monkeypatch):
    from app.domain.drafts import document_text_worker as worker
    from PIL import Image
    image = io.BytesIO()
    Image.new('RGB',(16,16),'white').save(image,format='PNG')
    monkeypatch.setattr(worker, '_ocr_image', lambda image: {'text':'','locations':[],'warnings':[]})
    target = intake.root/'artifact'
    target.mkdir()
    result = worker.image_ocr(image.getvalue(),target)
    assert 0 < result['normalized_artifact']['size_bytes'] <= pipeline.MAX_NORMALIZED_ARTIFACT_BYTES
    with pytest.raises(FileExistsError):
        worker.image_ocr(image.getvalue(),target)
    blocked = intake.root/'blocked'
    blocked.mkdir()
    monkeypatch.setattr(worker, 'MAX_NORMALIZED_ARTIFACT_BYTES', 1)
    with pytest.raises(ValueError,match='normalized_artifact_size_limit'):
        worker.image_ocr(image.getvalue(),blocked)
    assert list(blocked.iterdir()) == []


def test_legacy_reprocess_preserves_two_authorized_client_budgets_and_job_owners(intake, monkeypatch):
    import hashlib
    monkeypatch.setattr(settings, 'STORAGE_QUOTA_CLIENT_BYTES', 16)
    # Register a genuinely empty current root through a prior budgeted write.
    # Then add synthetic legacy originals: they are never adopted as free new
    # output. Reprocessing must reserve each new physical copy for its owner.
    pipeline.store_bytes(b'baseline', 'baseline.txt', 'text/plain', root=intake.root)
    legacy = intake.root/'legacy'
    legacy.mkdir()
    for client in (1,2):
        path = legacy/f'{client}.txt'
        path.write_bytes(b'12345678')
    with intake.sessions() as db:
        for client in (1,2):
            doc = SimpleNamespace(id=client, inbound_message_attachment_id=None,
                storage_key=f'legacy/{client}.txt',filename='old.txt',mime_type='text/plain',
                sha256=hashlib.sha256(b'12345678').hexdigest(),status='pending',extracted_fields={})
            pipeline.request_reprocess(db, doc, authorized_client_id=client)
        db.commit()
        jobs=list(db.scalars(select(DocumentIngest).order_by(DocumentIngest.draft_document_id)))
        assert [(j.draft_document_id,j.client_id) for j in jobs] == [(1,1),(2,2)]
        third=SimpleNamespace(id=3,inbound_message_attachment_id=None,storage_key='legacy/1.txt',
            filename='old.txt',mime_type='text/plain',sha256=hashlib.sha256(b'12345678').hexdigest(),
            status='pending',extracted_fields={})
        with pytest.raises(budget.StorageBudgetExceeded, match='client'):
            pipeline.request_reprocess(db,third,authorized_client_id=1)
    with intake.engine.connect() as conn:
        assert list(conn.execute(text("SELECT scope_key,reserved_bytes FROM storage_quota_usage WHERE scope='client' AND scope_key<>'unassigned' ORDER BY scope_key"))) == [('1',16),('2',16)]
