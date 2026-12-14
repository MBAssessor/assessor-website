"""Pure explicit SQL plan. No connection, execution or deployment side effects."""
import re


def build_ingest_history_owner_plan(*, schema, owner_role):
    for value in (schema, owner_role):
        if type(value) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', value):
            raise ValueError('history_owner_identifier_invalid')
    if owner_role.startswith('pg_'):
        raise ValueError('history_owner_reserved_role')
    s, owner = '"' + schema + '"', '"' + owner_role + '"'
    return {'scope': 'ingest_history_definer_owner_sql_plan_only', 'executed': False,
        'requires_single_transaction': True,
        'statements': [
            f'CREATE ROLE {owner} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS',
            f'GRANT USAGE ON SCHEMA {s} TO {owner}',
            f'GRANT SELECT ON {s}.preparation_ingest_history_epoch TO {owner}',
            f'GRANT INSERT ON {s}.preparation_ingest_events TO {owner}',
            f'GRANT USAGE ON SEQUENCE {s}.preparation_ingest_events_revision_seq TO {owner}',
            f'GRANT CREATE ON SCHEMA {s} TO {owner}',
            f'ALTER FUNCTION {s}.preparation_ingest_history_append() OWNER TO {owner}',
            f'REVOKE CREATE ON SCHEMA {s} FROM {owner}',
        ], 'source_change_history_verified': False, 'approved': False, 'ready_for_submission': False}
