"""Import a trusted TAG initializer into a new PostgreSQL schema."""
import argparse
from getpass import getpass
import json
import os
from pathlib import Path
import re
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from db.schema.catalog import ROOT, load_profile


HR_SCHEMA_DIR = Path(__file__).resolve().parent
TABLES = (
    'mst_tag_locations', 'mst_tag_department', 'mst_tag_designation',
    'tag_requisitions_data', 'tag_candidate_data', 'employee_data',
)
SEED_LINE = re.compile(
    r'INSERT INTO (?:' + '|'.join(TABLES[1:])
    + r')\b|UPDATE employee_data SET reporting_manager_id\s*='
)
LOCATION_INSERT = re.compile(r'INSERT INTO mst_tag_locations\s*\([^;]+?;', re.S)
CANDIDATE_ROWS = re.compile(
    r'var\s+seedRows\s*=\s*new\s*\(string CandId, string Name, string Desig, '
    r'string Exp, string Dept, string Doj, string Phone, string Email, '
    r'string Mgr, string Loc\)\s*\[\]\s*\{(.*?)\};', re.S,
)
DEPARTMENT_NAMES = {
    'automation': 'Automation and Tool Development',
    'pv design': 'PV Engineering',
    'bess': 'Battery Energy Storage',
    'pss': 'Power System Studies',
    'o&m': 'O&M',
    'civil': 'Civil',
    'structural': 'Structural',
    'substation': 'Substation',
}


def seed_statements(source):
    text = source.read_text(encoding='utf-8-sig')
    statements = LOCATION_INSERT.findall(text)
    for line in text.splitlines():
        line = line.strip()
        if SEED_LINE.match(line):
            if not line.endswith(';'):
                raise ValueError('The initializer has a seed statement in an unsupported format.')
            statements.append(line)
    if not statements:
        raise ValueError('No supported TAG seed statements were found in the initializer.')
    return [statement.replace('""', '"') for statement in statements]


def candidate_rows(source):
    text = source.read_text(encoding='utf-8-sig')
    match = CANDIDATE_ROWS.search(text)
    if not match:
        if re.search(r'\bvar\s+seedRows\b', text):
            raise ValueError('The candidate seed rows have an unsupported format.')
        return []
    rows = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line:
            continue
        if line.endswith(','):
            line = line[:-1].rstrip()
        if not line.startswith('(') or not line.endswith(')'):
            raise ValueError('A candidate seed row has an unsupported format.')
        try:
            values = json.loads('[' + line[1:-1] + ']')
        except json.JSONDecodeError as exc:
            raise ValueError('A candidate seed row has an unsupported string format.') from exc
        if len(values) != 10 or not all(isinstance(value, str) for value in values):
            raise ValueError('A candidate seed row must contain ten strings.')
        rows.append(values)
    return rows


def insert_candidates(db, rows):
    departments = {name.casefold(): id_ for id_, name in db.execute(
        'SELECT id, department_name FROM mst_tag_department ORDER BY id')}
    locations = {name.casefold(): id_ for id_, name in db.execute(
        'SELECT id, location_name FROM mst_tag_locations ORDER BY id')}
    designations = {}
    for id_, name in db.execute('SELECT id, designations FROM mst_tag_designation ORDER BY id'):
        designations.setdefault(name.casefold(), id_)

    for candidate_id, name, designation, experience, department, doj, _phone, _email, manager, location in rows:
        department_name = DEPARTMENT_NAMES.get(department.strip().casefold(), department.strip())
        department_id = departments.get(department_name.casefold())
        location_id = locations.get(location.casefold())
        designation = designation.strip()
        designation_id = designations.get(designation.casefold())
        if designation_id is None:
            cursor = db.execute(
                'INSERT INTO mst_tag_designation (designations, department, is_active) VALUES (%s, %s, TRUE) RETURNING id',
                (designation, department_id),
            )
            designation_id = cursor.fetchone()[0]
            designations[designation.casefold()] = designation_id
        db.execute(
            'INSERT INTO tag_candidate_data '
            '(candidate_id, name, designation_id, department, location, offered_date_of_joining, '
            'expected_date_of_joining, work_experience, reporting_manager, offer_status, created_by) '
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'Yet to Join', 'System')",
            (candidate_id, name, designation_id, department_id, location_id, doj, doj, experience, manager),
        )


def sync_identity(db, schema):
    for table in TABLES:
        maximum, = db.execute(sql.SQL('SELECT MAX(id) FROM {}').format(sql.Identifier(table))).fetchone()
        db.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), %s, %s)",
                   (f'{schema}.{table}', max(maximum or 1, 1), maximum is not None))


def setup(dsn, source=None, *, demo=False, password=None):
    profile = load_profile()
    if profile.name != 'hr':
        raise ValueError('The built-in importer supports the hr profile. Provision project databases with their own schema SQL.')
    if demo:
        from db.schema.profiles.hr.demo.build_demo import seed_demo
    else:
        source = (source or ROOT / 'DbInitializer.cs').expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f'Initializer not found: {source}. Pass --initializer with the path to your existing DbInitializer.cs.')
        statements = seed_statements(source)
        candidates = candidate_rows(source)

    options = {'password': password} if password is not None else {}
    with psycopg.connect(dsn, connect_timeout=8, **options) as db:
        if db.execute('SELECT current_user').fetchone()[0] == profile.reader_role:
            raise ValueError('Run the import as the database owner, using an admin connection.')
        if not db.execute('SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = %s', (profile.reader_role,)).fetchone():
            raise ValueError(f'Create the PostgreSQL login role {profile.reader_role} before importing.')
        if db.execute('SELECT to_regnamespace(%s)', (profile.postgres_schema,)).fetchone()[0] is not None:
            raise ValueError(f'Schema {profile.postgres_schema} already exists. Use a new database for a fresh import.')

        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(profile.postgres_schema)))
        db.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(profile.postgres_schema)))
        db.execute((HR_SCHEMA_DIR / 'schema.sql').read_text(encoding='utf-8'))
        if demo:
            seed_demo(db)
        else:
            for statement in statements:
                db.execute(statement)
            if not db.execute('SELECT 1 FROM tag_candidate_data LIMIT 1').fetchone():
                sync_identity(db, profile.postgres_schema)
                insert_candidates(db, candidates)
            db.execute(
                'UPDATE employee_data SET personal_email=NULL, personal_phone_number=NULL, employee_work_email=NULL'
            )
            db.execute('UPDATE tag_candidate_data SET personal_email=NULL, personal_phone_number=NULL')
        sync_identity(db, profile.postgres_schema)
        db.execute(sql.SQL('REVOKE ALL ON SCHEMA {} FROM PUBLIC').format(sql.Identifier(profile.postgres_schema)))
        db.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO {}').format(
            sql.Identifier(profile.postgres_schema), sql.Identifier(profile.reader_role)))
        db.execute("CREATE TABLE dataset_info (kind TEXT PRIMARY KEY CHECK (kind IN ('demo', 'company')))")
        db.execute('INSERT INTO dataset_info (kind) VALUES (%s)', ('demo' if demo else 'company',))
        db.execute(sql.SQL('GRANT SELECT ON dataset_info TO {}').format(sql.Identifier(profile.reader_role)))
        counts = {}
        for table, columns in profile.columns.items():
            db.execute(sql.SQL('GRANT SELECT ({}) ON {} TO {}').format(
                sql.SQL(', ').join(map(sql.Identifier, columns)), sql.Identifier(profile.postgres_schema, table),
                sql.Identifier(profile.reader_role)))
            counts[table] = db.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(sql.Identifier(table))).fetchone()[0]
        return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--initializer', type=Path)
    source.add_argument('--demo', action='store_true', help='Seed a separate database with fictional records.')
    parser.add_argument('--admin-dsn', default=os.getenv('TAG_PG_ADMIN_DSN'),
                        help='Owner connection details, without a password if you want to be prompted.')
    args = parser.parse_args(argv)
    if not args.admin_dsn:
        parser.error('Set TAG_PG_ADMIN_DSN or pass --admin-dsn to identify the target PostgreSQL database.')
    try:
        connection_info = conninfo_to_dict(args.admin_dsn)
        password = None
        if not (connection_info.get('password') or connection_info.get('passfile') or os.getenv('PGPASSWORD')):
            password = getpass('PostgreSQL owner password: ')
        counts = setup(args.admin_dsn, args.initializer, demo=args.demo, password=password)
    except psycopg.Error as error:
        parser.exit(1, f'Import failed and was rolled back. PostgreSQL error {error.sqlstate or type(error).__name__}.\n')
    except (OSError, ValueError) as error:
        parser.exit(1, f'Import failed: {error}\n')
    print(f'Created PostgreSQL schema {load_profile().postgres_schema}.')
    for table, count in counts.items():
        print(f'{table}: {count:,}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
