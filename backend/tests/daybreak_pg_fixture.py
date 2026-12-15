"""Private PostgreSQL schemas only; never use an application deployment DB."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def pg_security_db():
    url = make_url(os.environ['DATABASE_URL'])
    # This suite deliberately refuses shared/runtime and TCP databases.
    assert url.database == 'daybreak_security_test'
    assert not url.host and url.query.get('host') == '/home/assessor-test/daybreak-security-20261215/socket'
    assert url.query.get('port') == '55497'
    admin = create_engine(url)
    schema = 'daybreak_' + uuid4().hex
    with admin.begin() as conn:
        assert conn.execute(text('SHOW listen_addresses')).scalar_one() == ''
        conn.execute(text('CREATE SCHEMA ' + schema))
    engine = create_engine(url, connect_args={'options': '-csearch_path=' + schema + ' -cstatement_timeout=10000'})
    try:
        yield engine, sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()
        # Only the literal schema allocated by this fixture is removed.
        with admin.begin() as conn:
            conn.execute(text('DROP SCHEMA ' + schema + ' CASCADE'))
        admin.dispose()


def create_tables(engine, models):
    tables = set()
    def include(table):
        if table in tables:
            return
        tables.add(table)
        for fk in table.foreign_keys:
            include(fk.column.table)
    for model in models:
        include(model.__table__)
    from app.db.session import Base
    Base.metadata.create_all(engine, tables=list(tables))
