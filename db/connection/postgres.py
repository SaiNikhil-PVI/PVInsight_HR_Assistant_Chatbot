"""Execute model queries as a restricted PostgreSQL reader."""
from contextlib import contextmanager
import os
import re

import psycopg
from psycopg import sql
from sqlglot import exp, parse
from sqlglot.errors import ParseError, TokenError

from db.schema.catalog import load_profile

MAX_ROWS = 500

FUNCTIONS = frozenset('abs avg case cast ceil ceiling char_length coalesce concat count current_date '
                      'current_timestamp date date_part date_trunc dense_rank extract floor greatest '
                      'least length lower max min nullif rank replace round row_number string_agg '
                      'substr substring sum timestamp_trunc trim lower upper'.split())


class UnsafeQuery(ValueError):
    """The statement is outside the read-only query contract."""


def database_dsn():
    value = os.getenv('TAG_PG_DSN', '').strip()
    if not value:
        raise ValueError('Set TAG_PG_DSN in .env to the PostgreSQL reader connection.')
    return value


def select_source(demo=False):
    profile = load_profile()
    if demo:
        if not profile.dataset_marker:
            raise ValueError('Demo mode requires a dataset_marker in the active profile.')
        value = os.getenv('TAG_PG_DEMO_DSN', '').strip()
        if not value:
            raise ValueError('Set TAG_PG_DEMO_DSN to a separate fictional PostgreSQL database.')
        if value == os.getenv('TAG_PG_DSN', '').strip():
            raise ValueError('Demo mode needs a separate PostgreSQL database.')
        os.environ['TAG_PG_DSN'] = value
    os.environ['TAG_EXPECTED_DATASET'] = 'demo' if demo else 'company'
    return 'Fictional demo' if demo else profile.source_label


@contextmanager
def reader(dsn):
    profile = load_profile()
    with psycopg.connect(dsn, connect_timeout=5, cursor_factory=psycopg.RawCursor) as connection:
        connection.read_only = True
        connection.execute(sql.SQL('SET LOCAL search_path TO pg_catalog, {}, pg_temp').format(
            sql.Identifier(profile.postgres_schema)))
        connection.execute("SET LOCAL statement_timeout = '8s'")
        connection.execute("SET LOCAL lock_timeout = '2s'")
        identity = connection.execute(
            'SELECT rolname, rolsuper, rolcreaterole, rolcreatedb FROM pg_catalog.pg_roles '
            'WHERE rolname = current_user'
        ).fetchone()
        if identity != (profile.reader_role, False, False, False):
            raise ValueError(f'Configure TAG_PG_DSN with the unprivileged {profile.reader_role} account.')
        if profile.dataset_marker:
            marker = sql.Identifier(profile.postgres_schema, profile.dataset_marker)
            dataset = connection.execute(sql.SQL('SELECT kind FROM {}').format(marker)).fetchone()
            if dataset != (os.getenv('TAG_EXPECTED_DATASET', 'company'),):
                raise ValueError('The PostgreSQL database does not match the selected company or demo mode.')
        yield connection


def database_health():
    profile = load_profile()
    with reader(database_dsn()) as connection:
        counts = {}
        for table, columns in profile.columns.items():
            relation = sql.Identifier(profile.postgres_schema, table)
            fields = sql.SQL(', ').join(map(sql.Identifier, columns))
            connection.execute(sql.SQL('SELECT {} FROM {} LIMIT 0').format(fields, relation))
            counts[table] = connection.execute(
                sql.SQL('SELECT COUNT(*) FROM {}').format(relation)).fetchone()[0]
        return connection.info.dbname, counts


def query_for_postgres(statement, parameters):
    profile = load_profile()
    if len(statement) > 12000 or not re.match(r'^\s*(?:SELECT\b|WITH\b)', statement, re.I):
        raise UnsafeQuery('Expected one PostgreSQL SELECT.')
    try:
        parsed = parse(statement, read='postgres')
    except (ParseError, TokenError) as exc:
        raise UnsafeQuery('The generated query could not be parsed as PostgreSQL SELECT.') from exc
    if len(parsed) != 1 or not isinstance(parsed[0], (exp.Select, exp.SetOperation)):
        raise UnsafeQuery('Expected one PostgreSQL SELECT.')
    query = parsed[0]
    if any(isinstance(node, (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock, exp.Parameter))
           for node in query.walk()):
        raise UnsafeQuery('Only a read-only SELECT with named parameters is permitted.')
    ctes = {cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)}
    if any(node.args.get('recursive') for node in query.find_all(exp.With)):
        raise UnsafeQuery('Recursive queries are unavailable.')

    has_source_table = False
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier) or table.catalog:
            raise UnsafeQuery('Use only the authorized tables.')
        if not table.db and table.name.lower() in ctes:
            continue
        if table.db.lower() not in ('', profile.postgres_schema) or table.name.lower() not in profile.columns:
            raise UnsafeQuery('Use only the authorized tables.')
        has_source_table = True
    if not has_source_table:
        raise UnsafeQuery('The statement must read from an authorized table.')
    for item in query.find_all(exp.Star):
        if not isinstance(item.parent, exp.Count):
            raise UnsafeQuery('Select explicit columns.')
    for function in query.find_all(exp.Func):
        name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
        if isinstance(function, (exp.And, exp.Or)) or (
            isinstance(function, exp.If) and isinstance(function.parent, exp.Case)
        ):
            continue
        if isinstance(function.parent, exp.Dot) or name.lower() not in FUNCTIONS:
            raise UnsafeQuery('Use only approved PostgreSQL reporting functions.')

    names = {}
    for placeholder in list(query.find_all(exp.Placeholder)):
        name = placeholder.name
        if name not in parameters:
            raise ValueError(f'Missing SQL parameter: {name}.')
        position = names.setdefault(name, len(names) + 1)
        placeholder.replace(exp.Parameter(this=exp.Literal.number(position)))

    # Bound the result before rows are transferred to the UI.
    query_sql = f'SELECT * FROM ({query.sql(dialect="postgres")}) AS chatbot_result LIMIT {MAX_ROWS + 1}'
    return query_sql, tuple(parameters[name] for name in names)


def execute(statement, parameters, *, dsn):
    query, values = query_for_postgres(statement, parameters)
    try:
        with reader(dsn) as connection:
            cursor = connection.execute(query, values, prepare=True)
            columns = [column.name for column in cursor.description]
            rows = cursor.fetchall()
    except (psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction) as exc:
        raise UnsafeQuery('The statement requested an unauthorized operation or field.') from exc
    return columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS


def reference_labels(dsn):
    profile = load_profile()
    if not profile.reference_labels:
        return {}
    labels = {}
    with reader(dsn) as connection:
        for table, column, limit in profile.reference_labels:
            rows = connection.execute(sql.SQL(
                'SELECT label FROM (SELECT DISTINCT BTRIM({field}) AS label FROM {table}) AS labels '
                'WHERE LENGTH(label) BETWEEN 1 AND 80 ORDER BY LOWER(label), label LIMIT $1'
            ).format(field=sql.Identifier(column), table=sql.Identifier(profile.postgres_schema, table)), (limit + 1,)).fetchall()
            labels[f'{table}.{column}'] = {
                'values': [row[0] for row in rows[:limit]],
                'partial': len(rows) > limit,
            }
    return labels
