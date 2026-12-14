"""Read projections for a committed manual repository ACK, never send permission.

The immutable attempt and checkpoint remain authoritative; no historical rows
are backfilled. SQL expressions are shared by display and pre-pagination filters.
Repository acknowledgement does not mean that customs accepted a declaration.
"""
from sqlalchemy import Boolean, DateTime, Integer, String, and_, case, cast, column, func, literal_column, select, table
from sqlalchemy.orm import aliased

from app.models.order_submission import OrderSubmission

KEY = 'record_ie515_test_v1'
_attempts = table('order_submission_attempts',
    column('order_submission_id', Integer), column('attempt_no', Integer),
    column('mode', String), column('provider', String), column('provider_ok', Boolean),
    column('provider_error_code', String), column('created_at', DateTime(timezone=True)))


def expressions(row=OrderSubmission):
    state = row.last_result_json[KEY]
    binding = state['binding']
    count = (select(func.count()).select_from(_attempts)
             .where(_attempts.c.order_submission_id == row.id).correlate(row).scalar_subquery())
    attempt = and_(_attempts.c.order_submission_id == row.id,
                   _attempts.c.attempt_no == 1, _attempts.c.mode == 'real',
                   _attempts.c.provider == 'direct_emvartai', _attempts.c.provider_ok.is_(True),
                   _attempts.c.provider_error_code.is_(None), _attempts.c.created_at.is_not(None))
    positive_attempt = select(1).select_from(_attempts).where(attempt).correlate(row).exists()
    ack = and_(
        row.record_submission_id.is_not(None), row.order_id.is_(None),
        row.transport == 'direct_emvartai', row.status.in_(('sending', 'submitted', 'awaiting_response')),
        row.max_retries == 0, row.retry_count == 0, row.next_retry_at.is_(None), row.next_poll_at.is_(None),
        state['mode'].as_string() == 'manual_test', state['recording'].as_string() == 'COMMITTED',
        state['phase'].as_string() == 'AWAITING_RESPONSE',
        state['delivery'].as_string() == 'REPOSITORY_ACKNOWLEDGED',
        # Preserve JSON scalar type: a quoted "true"/"1" is not a boolean.
        cast(state['submit_consumed'], String).in_(('true', '1')),
        func.length(func.trim(state['doc_id'].as_string())) > 0,
        func.length(func.trim(state['attempt_ref'].as_string())) > 0,
        binding['environment'].as_string() == 'test',
        cast(binding['submission_id'], String) == cast(row.id, String),
        cast(binding['record_submission_id'], String) == cast(row.record_submission_id, String),
        binding['xml_sha256'].as_string() == row.sha256,
        count == 1, positive_attempt)
    at = (select(_attempts.c.created_at).where(attempt).correlate(row).scalar_subquery())
    status = case((ack, 'awaiting_response'), else_=row.status)
    return dict(
        ack=ack, status=status,
        last_attempt_no=case((ack, func.coalesce(row.last_attempt_no, 1)), else_=row.last_attempt_no),
        last_attempt_at=case((ack, func.coalesce(row.last_attempt_at, at)), else_=row.last_attempt_at),
        last_provider_ok=case((ack, func.coalesce(row.last_provider_ok, True)), else_=row.last_provider_ok),
        summary_source=case((and_(ack, (row.status != 'awaiting_response') |
            row.last_attempt_no.is_(None) | row.last_attempt_at.is_(None) | row.last_provider_ok.is_(None)),
            'committed_manual_checkpoint_and_attempt'), else_='stored_transport_columns'))


def load_summaries(db, rows):
    ids = [row.id for row in rows]
    if not ids:
        return {}
    fields = expressions()
    stmt = select(OrderSubmission.id, *(
        expr.label(name) for name, expr in fields.items() if name != 'ack')).where(OrderSubmission.id.in_(ids))
    # Display must never flush or alter a caller's pending transaction.
    with db.no_autoflush:
        return {row['id']: dict(row) for row in db.execute(stmt).mappings()}


def record_status_sql(db, source_alias='rs'):
    """Fixed internal alias only; return a dialect-specific scalar SQL expression."""
    if source_alias != 'rs':
        raise ValueError('unreviewed_record_source_alias')
    transport = aliased(OrderSubmission, name='manual_summary_transport')
    fields = expressions(transport)
    original = literal_column('rs.status')
    projected = case((and_(fields['ack'], original.in_(('sending', 'submitted', 'awaiting_response'))),
                      'awaiting_response'), else_=original)
    latest = (select(projected).where(transport.record_submission_id == literal_column('rs.id'))
              .order_by(transport.id.desc()).limit(1).scalar_subquery())
    return str(func.coalesce(latest, original).compile(
        dialect=db.get_bind().dialect, compile_kwargs={'literal_binds': True}))
