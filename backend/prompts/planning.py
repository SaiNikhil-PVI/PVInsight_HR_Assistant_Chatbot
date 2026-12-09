"""Assemble the prompt for the selected database profile."""
from functools import lru_cache
from pathlib import Path

from db.schema.catalog import catalog_prompt, load_profile

PROMPTS = Path(__file__).resolve().parent

ACTIONS = ('query', 'clarify', 'unavailable', 'refuse', 'guidance')
PLAN_FORMAT = {
    'type': 'object',
    'properties': {
        'action': {'type': 'string', 'enum': list(ACTIONS)},
        'sql': {'type': 'string'},
        'message': {'type': 'string'},
        'interpreted_question': {'type': 'string'},
        'parameters': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'name': {'type': 'string'},
                    'value': {'type': ['string', 'number', 'null']},
                },
                'required': ['name', 'value'],
            },
        },
    },
    'required': ['action', 'sql', 'message'],
}

@lru_cache(maxsize=1)
def system_prompt():
    profile = load_profile()
    paths = (PROMPTS / 'query_contract.txt', PROMPTS / profile.name / 'domain.txt')
    return '\n\n'.join([
        paths[0].read_text(encoding='utf-8-sig').strip(),
        catalog_prompt(profile.catalog),
        paths[1].read_text(encoding='utf-8-sig').strip(),
    ])
