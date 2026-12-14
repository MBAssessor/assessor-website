"""Private sweep-local document observations; never authorization tokens.

The independently usable public v1/v2/v3 verifiers do not accept these objects.
This coordinator is called only with actual selected v3 journal entries. Two
sampled file observations do not attest continuous filesystem or ACL history.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from . import description_sources as sources, description_links as links
from . import description_revision_binding as revisions
from . import description_context_binding as contexts
from . import description_revision_links as v2, description_context_links as v3
from . import description_context_reviews as reviews


@dataclass(frozen=True)
class _BatchWitness:
    scope: dict
    expected: dict
    resolution_digest: str
    metadata_digest: str
    digest: str


def _fail():
    raise packages.DeclarationAttachmentConflictError('description_document_batch_unavailable')


def _job_values(job):
    values = {}
    for column in job.__table__.columns:
        name = column.name
        value = getattr(job, name)
        if name == 'extraction':
            value = {'artifact_sha256': sources.artifact_digest(value)}
        elif name == 'upload_options':
            value = {'options_sha256': packages._digest(value)}
        elif isinstance(value, datetime):
            value = {'datetime': value.isoformat()}
        values[name] = deepcopy(value)
    return values


def _resolve(db, scope, expected):
    """Resolve actual case membership and jobs again; never follow an input ID."""
    if db.new or db.dirty or db.deleted:
        _fail()
    db.expire_all()
    draft, docs, client_id = packages._context(db, scope['draft_id'], scope['actor_id'])
    by_id = {doc.id: doc for doc in docs}
    resolved, values = {}, {}
    for document_id in sorted(expected):
        doc = by_id.get(document_id)
        if doc is None:
            _fail()
        try:
            job = sources._resolve_verified_document_job(
                db, draft=draft, doc=doc, client_id=client_id,
                expected_original_sha256=expected[document_id]['original'])
        except (ValueError, OSError) as exc:
            raise packages.DeclarationAttachmentConflictError(
                'description_document_batch_unavailable') from exc
        resolved[document_id] = (draft, doc, job, client_id)
        values[document_id] = {
            'document': deepcopy(packages._snapshot(draft, [doc])),
            'job': _job_values(job)}
    return resolved, {'client_id': client_id, 'case': deepcopy(packages._snapshot(draft, docs)),
                      'documents': values}


def _identity(db, schema):
    relation = f'"{schema}"."document_ingests"'
    row = db.execute(text(
        "SELECT pg_catalog.to_regclass('document_ingests')::oid::bigint AS current_oid, "
        'pg_catalog.to_regclass(:relation)::oid::bigint AS explicit_oid, '
        '(SELECT oid::bigint FROM pg_catalog.pg_namespace WHERE nspname=:schema) AS schema_oid, '
        '(SELECT oid::bigint FROM pg_catalog.pg_database '
        'WHERE datname=pg_catalog.current_database()) AS database_oid'),
        {'relation': relation, 'schema': schema}).mappings().one()
    if (any(type(row[key]) is not int or row[key] <= 0
            for key in ('current_oid', 'explicit_oid', 'schema_oid', 'database_oid'))
            or row['current_oid'] != row['explicit_oid']):
        _fail()
    oids = contexts._relation_oids(db, schema)
    if oids is None:
        _fail()
    return {'source_relation_oid': row['explicit_oid'], 'schema_oid': row['schema_oid'],
            'database_oid': row['database_oid'], 'relation_oids': oids}


def _lock_ingest(db, schema, ingest_id):
    row = db.execute(text(
        f'SELECT s.id,s.token,s.tableoid::bigint AS source_oid, '
        '(SELECT oid::bigint FROM pg_catalog.pg_namespace WHERE nspname=:schema) AS schema_oid, '
        '(SELECT oid::bigint FROM pg_catalog.pg_database '
        'WHERE datname=pg_catalog.current_database()) AS database_oid '
        f'FROM "{schema}"."document_ingests" s WHERE s.id=:id FOR UPDATE OF s'),
        {'schema': schema, 'id': ingest_id}).mappings().first()
    if row is None:
        _fail()
    return dict(row)


def _lock_discovered(db, scope, resolved, identity):
    # All ingests precede all document-context locks, as in public v3.
    for ingest_id in sorted({item[2].id for item in resolved.values()}):
        row = _lock_ingest(db, scope['schema'], ingest_id)
        if (row['source_oid'] != identity['source_relation_oid']
                or row['schema_oid'] != identity['schema_oid']
                or row['database_oid'] != identity['database_oid']):
            _fail()
    selected = {
        'draft_documents': set(resolved),
        'inbound_message_attachments': {item[1].inbound_message_attachment_id
                                       for item in resolved.values()},
        'order_documents': {item[1].order_document_id for item in resolved.values()}}
    for table in contexts._TABLES:
        for row_id in sorted(value for value in selected[table] if value is not None):
            row = contexts._lock_row(db, scope['schema'], table, row_id)
            if row is None or row['relation_oid'] != identity['relation_oids'][table]:
                _fail()


def _metadata(db, scope, expected, resolution_digest):
    report, targets = links._context(
        db, scope['draft_id'], scope['actor_id'], scope['record_id'])
    resolved, actual = _resolve(db, scope, expected)
    if packages._digest(actual) != resolution_digest:
        _fail()
    identity = _identity(db, scope['schema'])
    catalog = revisions.inspect_ingest_protection_snapshot_in_session(db, schema=scope['schema'])
    if (not catalog['current_checks_match'] or catalog['identity_binding'] != {
            key: identity[key] for key in ('database_oid', 'schema_oid', 'source_relation_oid')}):
        _fail()
    documents = {}
    for document_id, (draft, doc, job, client_id) in sorted(resolved.items()):
        row = _lock_ingest(db, scope['schema'], job.id)
        if (row['token'] != job.token or row['source_oid'] != identity['source_relation_oid']
                or row['database_oid'] != identity['database_oid']
                or row['schema_oid'] != identity['schema_oid']):
            _fail()
        revision = revisions.observe_ingest_revision_in_session(
            db, schema=scope['schema'], ingest_id=job.id, token=job.token)
        if revision['state'] != 'observed_untrusted':
            _fail()
        content_identity = {'document_id': doc.id, 'original_sha256': doc.sha256}
        rows = contexts._linked_rows(
            db, schema=scope['schema'], draft_id=scope['draft_id'], draft=draft,
            client_id=client_id, content=content_identity, oids=identity['relation_oids'])
        if rows is None:
            _fail()
        observations = contexts._observations(db, schema=scope['schema'], rows=rows)
        if observations is None:
            _fail()
        documents[document_id] = {
            'ingest_row': row, 'revision': revision, 'context_rows': rows,
            'link_identity': contexts._link_identity(draft, client_id, rows),
            'context_observations': observations}
    return deepcopy({'scope': scope, 'resolution': actual, 'identity': identity,
                     'catalog': catalog, 'documents': documents,
                     'report': report, 'targets': targets})


def _content_pass(db, scope, expected, resolution_digest, requests):
    # Reauthorize/re-resolve ALL documents before any original in this pass.
    resolved, actual = _resolve(db, scope, expected)
    if packages._digest(actual) != resolution_digest:
        _fail()
    observations, contents = {}, {}
    for document_id, (draft, doc, job, client_id) in sorted(resolved.items()):
        observation = sources._observe_verified_document(
            draft=draft, doc=doc, client_id=client_id, job=job)
        observations[document_id] = {
            'draft_id': observation.draft_id, 'client_id': observation.client_id,
            'document_id': observation.document_id, 'ingest_id': observation.ingest_id,
            'original_sha256': observation.original_sha256,
            'extraction_sha256': observation.extraction_sha256,
            'method': observation.method, 'filename': observation.filename,
            'artifact_sha256': sources.artifact_digest(observation.artifact)}
        for index, request in enumerate(requests):
            if request.evidence.request.document_id != document_id:
                continue
            locate = sources._text_location if request.evidence.kind == 'text' else sources._cell_location
            location, warnings = sources._select_verified_evidence(
                observation, request.evidence.request, locate)
            context_sha = sources.artifact_digest(packages._snapshot(draft, [doc]))
            contents[index] = sources._evidence_receipt(
                observation, request.evidence.request, location, warnings, context_sha)
    return observations, contents


def _observe_document_batch_in_session(db, *, schema, draft_id, actor_id, record_id, entries):
    # Match the public source verifier's filesystem error boundary for every
    # caller, including facts/composition which invoke the private sweep.
    try:
        return _observe_document_batch(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, entries=entries)
    except (OSError, ValueError) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_document_batch_unavailable') from exc


def _observe_document_batch(db, *, schema, draft_id, actor_id, record_id, entries):
    """Two fresh document passes; only the private review sweep calls this."""
    reviews.legacy_reviews._ids(draft_id, actor_id, record_id)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail()
    reviews._read_committed(db)
    report, targets = links._context(db, draft_id, actor_id, record_id)
    if type(entries) is not list or not 1 <= len(entries) <= 20:
        _fail()
    requests = []
    expected = {}
    for entry in entries:
        if entry['record_id'] != record_id:
            _fail()
        request = v3.ContextDescriptionLinkIn.model_validate(entry['request']['link'])
        target = next((item for item in targets
                       if item['goods_item_number'] == request.target_goods_item_number), None)
        if (request.expected_dataset_id != report['dataset_id']
                or request.expected_dataset_sha256 != report['dataset_sha256']
                or request.expected_preflight_fingerprint != report['fingerprint']
                or target is None or request.expected_target_sha256 != target['target_sha256']):
            _fail()
        evidence = request.evidence.request
        hashes = {'original': evidence.expected_original_sha256,
                  'extraction': evidence.expected_extraction_sha256}
        if evidence.document_id in expected and expected[evidence.document_id] != hashes:
            _fail()
        expected[evidence.document_id] = hashes
        requests.append(request)
    scope = {'schema': schema, 'draft_id': draft_id, 'actor_id': actor_id, 'record_id': record_id}
    identity = _identity(db, schema)
    resolved, discovery = _resolve(db, scope, expected)
    discovery_digest = packages._digest(discovery)
    _lock_discovered(db, scope, resolved, identity)
    initial = _metadata(db, scope, expected, discovery_digest)
    if initial['identity'] != identity:
        _fail()
    observations, contents = _content_pass(db, scope, expected, discovery_digest, requests)
    final_observations, final_contents = _content_pass(db, scope, expected, discovery_digest, requests)
    if (packages._digest(observations) != packages._digest(final_observations)
            or packages._digest(contents) != packages._digest(final_contents)):
        _fail()
    final = _metadata(db, scope, expected, discovery_digest)
    if packages._digest(initial) != packages._digest(final):
        _fail()
    previews = []
    for index, (entry, request) in enumerate(zip(entries, requests)):
        content = final_contents[index]
        target = next(item for item in final['targets']
                      if item['goods_item_number'] == request.target_goods_item_number)
        metadata = final['documents'][request.evidence.request.document_id]
        revision = revisions._build_description_revision_binding(
            schema=schema, content=content, row=metadata['ingest_row'],
            revision=metadata['revision'], catalog=final['catalog'])
        context = contexts._build_description_context_binding(
            schema=schema, content=content, schema_row=final['identity'],
            relation_oids=final['identity']['relation_oids'],
            link_identity=metadata['link_identity'],
            context_observations=metadata['context_observations'])
        if (content['receipt_sha256'] != request.expected_content_receipt_sha256
                or revision['receipt_sha256'] != request.expected_revision_receipt_sha256
                or context['receipt_sha256'] != request.expected_context_receipt_sha256):
            _fail()
        preview = links._build_description_link_preview(
            draft_id=draft_id, record_id=record_id, report=final['report'], target=target,
            property=request.property, attribute=request.attribute,
            claimed_source_kind=request.claimed_source_kind, content=content)
        preview = v2._build_revision_link_preview(preview=preview, bound=revision)
        preview = v3._build_context_link_preview(preview=preview, context=context)
        if packages._digest(preview) != packages._digest(entry['link_receipt']):
            _fail()
        previews.append(preview)
    metadata_digest = packages._digest(final)
    witness = _BatchWitness(
        scope=deepcopy(scope), expected=deepcopy(expected), resolution_digest=discovery_digest,
        metadata_digest=metadata_digest, digest=packages._digest({
            'metadata': metadata_digest, 'observations': final_observations, 'previews': previews}))
    return previews, witness


def _recheck_document_batch_in_session(db, witness):
    """Live metadata guard after the sweep's final history work; no file reuse."""
    current = _metadata(db, witness.scope, witness.expected, witness.resolution_digest)
    if packages._digest(current) != witness.metadata_digest:
        _fail()
    return witness.digest
