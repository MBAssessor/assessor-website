"""0198 structural acceptance kernel; no mutations or deployment authority."""
from dataclasses import dataclass
import re
from sqlalchemy import inspect,text

UP_SHA='e2e2b0dedcfa08fa868851e63524669449576788258f1445fa2479b872b5b46a'
ACTIVE='em_journal_message_reading'
ARCHIVE=ACTIVE+'_archive_0198'
class GuardBlocked(RuntimeError):pass

@dataclass(frozen=True)
class Target:
 database: str
 database_oid: int
 schema: str
 pg_version_num: int

@dataclass(frozen=True)
class Assessment:
 state: str
 execution_authorized: bool=False

def blocked(reason):raise GuardBlocked(reason)
def normalized(value):
 # Normalize SQL formatting only outside string literals: regex case/spaces
 # inside a CHECK literal change its semantics and must remain significant.
 parts=re.split(r"('(?:''|[^'])*')",str(value))
 return ''.join(part if i%2 else re.sub(r'[\s()]','',part.lower()).replace('::text','') for i,part in enumerate(parts))

def check(conn,target:Target,*,_writer=False):
 """Caller must open a stable READ ONLY transaction; never executes DDL/DML."""
 if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}',target.schema):blocked('INVALID_EXPLICIT_SCHEMA')
 if conn.dialect.name!='postgresql' or not conn.in_transaction():blocked('EXPLICIT_PG_READONLY_SNAPSHOT_REQUIRED')
 identity=conn.execute(text("SELECT current_database() AS db,(SELECT oid FROM pg_database WHERE datname=current_database()) AS oid,current_schema() AS schema,current_setting('server_version_num') AS version,current_setting('transaction_read_only') AS readonly,current_setting('transaction_isolation') AS isolation")).mappings().one()
 if _writer:
  if identity['readonly']!='off' or identity['isolation']!='serializable':blocked('SERIALIZABLE_WRITER_REQUIRED')
 elif identity['readonly']!='on' or identity['isolation'] not in {'repeatable read','serializable'}:blocked('READONLY_STABLE_SNAPSHOT_REQUIRED')
 if (identity['db'],identity['oid'],identity['schema'],int(identity['version']))!=(target.database,target.database_oid,target.schema,target.pg_version_num):blocked('TARGET_IDENTITY_MISMATCH')
 if target.pg_version_num!=130023:blocked('PG13_23_TARGET_REQUIRED')
 view=inspect(conn);schema=target.schema
 for parent in ['clients','users','order_submission_messages']:
  if not view.has_table(parent,schema=schema):blocked('MISSING_SAME_SCHEMA_PARENT')
  pc={x['name']:x for x in view.get_columns(parent,schema=schema)}
  if 'id' not in pc or pc['id']['nullable'] or str(pc['id']['type']).upper() not in {'SMALLINT','INTEGER','BIGINT'} or view.get_pk_constraint(parent,schema=schema)['constrained_columns']!=['id']:blocked('PARENT_PRIMARY_KEY_MISMATCH')
 active=view.has_table(ACTIVE,schema=schema);archive=view.has_table(ARCHIVE,schema=schema)
 if active and archive:blocked('ACTIVE_ARCHIVE_COLLISION')
 ledger=[]
 if view.has_table('schema_migrations',schema=schema):
  lc={x['name'] for x in view.get_columns('schema_migrations',schema=schema)}
  if not {'version','checksum','applied_at'}<=lc or view.get_pk_constraint('schema_migrations',schema=schema)['constrained_columns']!=['version']:blocked('LEDGER_SHAPE_MISMATCH')
  # Identifier is validated above; values remain bound. No fallback schema.
  ledger=conn.execute(text('SELECT checksum FROM "'+schema+'".schema_migrations WHERE version=:version'),{'version':'0198'}).scalars().all()
 if len(ledger)>1:blocked('DUPLICATE_LEDGER_VERSION')
 if ledger and ledger[0]!=UP_SHA:blocked('LEDGER_CHECKSUM_MISMATCH')
 if active and not ledger:blocked('DDL_LEDGER_GAP')
 if not active and ledger:blocked('LEDGER_WITHOUT_ACTIVE_TABLE')
 if not active and not archive:return Assessment('UP_CANDIDATE')
 table=ACTIVE if active else ARCHIVE
 columns=conn.execute(text("SELECT a.attname AS name,format_type(a.atttypid,a.atttypmod) AS type,a.attnotnull AS required,pg_get_expr(d.adbin,d.adrelid) AS default_value FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum WHERE n.nspname=:schema AND c.relname=:table AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum"),{'schema':schema,'table':table}).mappings().all()
 expected={'client_id':'integer','user_id':'integer','message_id':'integer','payload_sha256':'text','is_read':'boolean','revision':'integer','updated_at':'timestamp with time zone'}
 if {c['name']:c['type'] for c in columns}!=expected or not all(c['required'] and c['default_value'] is None for c in columns):blocked('READING_COLUMNS_MISMATCH')
 if view.get_pk_constraint(table,schema=schema)['constrained_columns']!=['client_id','user_id','message_id']:blocked('PERSONAL_PRIMARY_KEY_MISMATCH')
 fks=view.get_foreign_keys(table,schema=schema)
 expected_fk={('client_id','clients'),('user_id','users'),('message_id','order_submission_messages')}
 got=set()
 for fk in fks:
  if len(fk['constrained_columns'])!=1 or fk['referred_columns']!=['id'] or fk['referred_schema'] not in {None,schema} or fk.get('options',{}).get('ondelete')!='RESTRICT':blocked('READING_FOREIGN_KEY_MISMATCH')
  got.add((fk['constrained_columns'][0],fk['referred_table']))
 if len(fks)!=3 or got!=expected_fk:blocked('READING_FOREIGN_KEY_MISMATCH')
 constraints=conn.execute(text("SELECT k.contype AS type,k.convalidated AS validated,pg_get_constraintdef(k.oid,true) AS definition FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema AND c.relname=:table"),{'schema':schema,'table':table}).mappings().all()
 if not all(c['validated'] for c in constraints):blocked('UNVALIDATED_CONSTRAINT')
 checks={normalized(c['definition']).removeprefix('check') for c in constraints if c['type']=='c'}
 if checks!={"payload_sha256~'^[a-f0-9]{64}$'",'revision>0'}:blocked('READING_CHECK_CONSTRAINT_MISMATCH')
 return Assessment('APPLIED' if active else 'ARCHIVED')
