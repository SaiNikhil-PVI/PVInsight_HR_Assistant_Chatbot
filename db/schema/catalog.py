"""Load the model-facing business schema and keep it aligned with the SQL allowlist."""
from dataclasses import dataclass
from functools import lru_cache
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
PROFILES = Path(__file__).resolve().parent / 'profiles'
IDENTIFIER = re.compile(r'[a-z_][a-z0-9_]{0,62}')
load_dotenv(ROOT / '.env')


@dataclass(frozen=True)
class Profile:
    name: str
    postgres_schema: str
    reader_role: str
    dataset_marker: str | None
    source_label: str
    columns: dict
    catalog: dict
    reference_labels: tuple
    ui: dict


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


@lru_cache(maxsize=1)
def load_profile():
    name = os.getenv('CHATBOT_PROFILE', '').strip() or 'hr'
    if not IDENTIFIER.fullmatch(name):
        raise ValueError('CHATBOT_PROFILE must be a lowercase folder name such as hr or projects.')
    folder = PROFILES / name
    settings = read_json(folder / 'profile.json')
    columns = read_json(folder / 'schema.json')
    schema = settings.get('postgres_schema', '')
    role = settings.get('reader_role', '')
    marker = settings.get('dataset_marker')
    labels = settings.get('reference_labels', [])
    if not all(isinstance(value, str) and IDENTIFIER.fullmatch(value)
               for value in (schema, role, *([marker] if marker is not None else []))):
        raise ValueError('Use lowercase PostgreSQL identifiers in profile.json.')
    if schema.startswith('pg_') or schema == 'information_schema':
        raise ValueError('Choose an application schema for the authorized tables.')
    if not columns or not all(IDENTIFIER.fullmatch(table) and fields
                              and isinstance(fields, list)
                              and all(isinstance(field, str) and IDENTIFIER.fullmatch(field)
                                      for field in fields)
                              for table, fields in columns.items()):
        raise ValueError('schema.json needs a nonempty list of valid column names per table.')
    for table, field, limit in labels:
        if field not in columns.get(table, ()) or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Each reference label must use an authorized text column and a limit from 1 to 100.')
    return Profile(name, schema, role, marker, settings.get('source_label', 'PostgreSQL'),
                   columns, load_catalog(columns, folder), tuple(labels), settings.get('ui', {}))


def load_catalog(allowed_columns, folder):
    catalog = read_json(folder / 'semantic_schema.json')
    tables = catalog['tables']
    if set(tables) != set(allowed_columns):
        raise ValueError('Business schema tables do not match the SQL allowlist.')
    for name, allowed in allowed_columns.items():
        if set(tables[name]['columns']) != set(allowed):
            raise ValueError(f'Business schema columns do not match the SQL allowlist for {name}.')
    for business_set in catalog['sets'].values():
        if not set(business_set['tables']) <= tables.keys():
            raise ValueError('A business schema set names an unknown table.')
    columns = {f'{table}.{column}' for table, fields in allowed_columns.items() for column in fields}
    for relationship in catalog['joins']:
        if len(relationship) != 2 or not set(relationship) <= columns:
            raise ValueError('A business schema join names an unknown table or column.')
    return catalog


def catalog_prompt(catalog):
    sections = ['Business schema. Sets can be combined using the verified joins below.']
    for name, spec in catalog['sets'].items():
        sections.append(f"{name}: {', '.join(spec['tables'])}. {spec['use_for']}")
    sections.append('Table row meaning and permitted columns:')
    for name, table in catalog['tables'].items():
        columns = '; '.join(f"{field}: {meaning}" for field, meaning in table['columns'].items())
        sections.append(f"{name}: {table['row']} {columns}")
    sections.append('Use the following verified relationships to join records.')
    sections.extend(f'Match {left} to {right}.' for left, right in catalog['joins'])
    sections.extend(catalog['business_rules'])
    return '\n'.join(sections)
