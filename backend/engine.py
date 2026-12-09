"""Ask the local model for a query plan and execute authorized PostgreSQL queries."""
from datetime import date, datetime
import json
import logging
import math
import os
import re
from decimal import Decimal
import psycopg

import requests

from backend.connections.ollama import QWEN_MODEL, ollama_model, ollama_request
from backend.prompts.planning import ACTIONS, PLAN_FORMAT, system_prompt
from db.connection.postgres import UnsafeQuery, database_dsn, execute, reference_labels


class InvalidPlan(ValueError):
    """Ollama returned an invalid or incomplete query plan."""


def request_plan(model, details):
    payload = {
        'model': model,
        'stream': False,
        'format': PLAN_FORMAT,
        'keep_alive': '15m',
        'options': {'temperature': 0, 'num_ctx': 8192, 'num_predict': 850},
        'messages': [
            {'role': 'system', 'content': system_prompt()},
            {'role': 'user', 'content': json.dumps(details, ensure_ascii=False, separators=(',', ':'))},
        ],
    }
    if model == QWEN_MODEL:
        payload['think'] = False
    response = ollama_request('chat', payload, timeout=(4, 180))
    try:
        plan = json.loads(response['message']['content'])
        if (not isinstance(plan, dict) or plan.get('action') not in ACTIONS
                or not isinstance(plan.get('sql'), str) or not isinstance(plan.get('message'), str)):
            raise InvalidPlan('Ollama did not return a valid action.')
        if plan['action'] == 'query' and not plan['sql'].strip():
            raise InvalidPlan('The query plan has no SQL.')
        if plan['action'] != 'query' and (plan['sql'].strip() or not plan['message'].strip()):
            raise InvalidPlan('The reply needs a message and empty SQL.')
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise InvalidPlan('Ollama did not return a complete JSON plan.') from error
    return plan


def query_parameters(items):
    if not isinstance(items, list) or len(items) > 40:
        raise InvalidPlan('SQL parameters must be a list of up to 40 bindings.')
    bindings = {}
    for item in items:
        if not isinstance(item, dict) or 'value' not in item:
            raise InvalidPlan('Each SQL parameter needs a name and a value.')
        name, value = item.get('name'), item['value']
        if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', name)
                or name in bindings or type(value) not in (str, int, float, type(None))
                or (isinstance(value, str) and len(value) > 2000)
                or (isinstance(value, float) and not math.isfinite(value))
                or (type(value) is int and not -(2 ** 63) <= value < 2 ** 63)):
            raise InvalidPlan('An SQL parameter has an invalid name or value.')
        bindings[name] = value
    return bindings


def previous_turns(context):
    turns = []
    for question, reply in context[-4:]:
        turn = {'question': question[:600]}
        sql = reply.get('sql')
        if 'rows' in reply and sql and len(sql) <= 2400:
            turn['sql'] = sql
            turn['parameters'] = reply.get('parameters', {})
            turn['columns'] = reply.get('columns', [])
        turns.append(turn)
    return turns


def result_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def database_result(sql, parameters, dsn):
    columns, rows, truncated = execute(sql, parameters, dsn=dsn)
    rows = [tuple(result_value(value) for value in row) for row in rows]
    if not rows:
        message = 'No matching records in the selected database.'
    elif len(rows) == len(columns) == 1:
        label = columns[0].replace('_', ' ').capitalize()
        value = rows[0][0]
        if value is None:
            message = f'{label} is not recorded.'
        elif isinstance(value, (int, float)):
            message = f'{label}: {value:,}'
        else:
            message = f'{label}: {value}'
    else:
        count = len(rows)
        noun = 'record' if count == 1 else 'records'
        message = f'Showing {count:,} matching {noun}.' if truncated else f'Found {count:,} matching {noun}.'
    return dict(message=message, reply_type='database result', sql=sql, parameters=parameters,
                columns=columns, rows=rows, truncated=truncated)


def ask(question, context=()):
    model = ollama_model()
    metadata = {'model': model, 'model_calls': 0}

    def failure(message):
        return dict(metadata, message=message, reply_type='error')

    if not question.strip() or len(question) > 2000:
        return failure('Enter a question of up to 2,000 characters.')

    try:
        dsn = database_dsn()
        labels = reference_labels(dsn)
    except (OSError, ValueError, psycopg.Error):
        return failure('The selected database could not be read. Check the configured data source.')

    details = dict(question=question, local_date=date.today().isoformat(),
                   reference_labels=labels, recent_turns=previous_turns(context))
    for attempt in range(2):
        plan = None
        try:
            metadata['model_calls'] += 1
            plan = request_plan(model, details)
            action = plan['action']
            if action == 'query':
                result = database_result(plan['sql'].strip(), query_parameters(plan.get('parameters', [])), dsn)
            else:
                result = dict(message=plan['message'].strip()[:1500], reply_type=action)
        except requests.RequestException:
            return failure(f'Could not get a reply from {model}. Check that Ollama is running and the model is installed.')
        except (UnsafeQuery, ValueError, psycopg.ProgrammingError, psycopg.DataError) as error:
            if isinstance(error, UnsafeQuery):
                if os.environ.get('PVINSIGHT_DEBUG_SQL_REJECTION') == '1':
                    rejected_sql = plan['sql'].strip() if plan else ''
                    logging.getLogger(__name__).warning(
                        'PVInsight rejected generated SQL: %r', rejected_sql[:2400], exc_info=True
                    )
                if attempt == 1:
                    return failure('The generated SQL did not meet the read-only database access rules.')
            elif attempt == 1:
                return failure(f'{model} could not produce a valid query or reply. Try rephrasing the question.')
            details['repair'] = {
                'previous_sql': plan['sql'][:2400] if plan else '',
                'error': str(error)[:280],
            }
            continue
        except psycopg.Error:
            return failure('PostgreSQL could not complete the query.')

        interpreted = plan.get('interpreted_question')
        if isinstance(interpreted, str) and interpreted.strip() and interpreted.strip() != question:
            result['interpreted_question'] = interpreted.strip()[:2000]
        return dict(result, **metadata)
