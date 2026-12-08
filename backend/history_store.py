"""Local conversation persistence, separate from the read-only business database."""
import json, os, tempfile, hashlib
import re
from pathlib import Path
from threading import RLock
from backend.connections.ollama import ollama_model
from db.schema.catalog import ROOT, load_profile

LOCK = RLock()
PROFILE_NAME = load_profile().name
SOURCE = os.environ.get('TAG_PG_DSN', '')
KEY = hashlib.sha256(f'{SOURCE}\n{ollama_model()}'.encode()).hexdigest()[:12]
BASE_PATH = ROOT / Path(os.getenv('CHAT_HISTORY_PATH') or f'chat_history_{KEY}.json').expanduser()
if PROFILE_NAME != 'hr':
    BASE_PATH = BASE_PATH.with_name(f'{BASE_PATH.stem}_{PROFILE_NAME}{BASE_PATH.suffix}')


class StaleConversation(ValueError):
    """A different tab reset the conversation before this tab saved."""


def browser_path(browser_id):
    if not isinstance(browser_id, str) or not re.fullmatch(r'[0-9a-f]{64}', browser_id):
        raise ValueError('Invalid browser history identifier')
    digest = hashlib.sha256(browser_id.encode('ascii')).hexdigest()
    return BASE_PATH.with_name(f'{BASE_PATH.stem}_browser_{digest}.json')


def load(browser_id):
    path = browser_path(browser_id)
    with LOCK:
        if not path.exists(): return {}
        data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data,dict): raise ValueError('Invalid chat history')
        messages = data.get('messages', [])
        recent = data.get('recent_questions', [])
        if (not isinstance(messages, list)
                or not all(isinstance(item, list) and len(item) == 2
                           and isinstance(item[0], str) and isinstance(item[1], dict)
                           for item in messages)
                or not isinstance(recent, list) or not all(isinstance(item, str) for item in recent)
                or not isinstance(data.get('show_sql', False), bool)
                or type(data.get('revision', 0)) is not int):
            raise ValueError('Invalid chat history')
        return data

def save(browser_id, messages, recent_questions, show_sql, *, expected_revision=None, reset=False):
    path = browser_path(browser_id)
    with LOCK:
        try:
            current = load(browser_id)
        except ValueError:
            if not reset:
                raise
            current = {}
        revision = current.get('revision', 0)
        if not reset and expected_revision is not None and expected_revision != revision:
            raise StaleConversation()
        if reset:
            revision += 1
        path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.history-')
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f:
                json.dump(dict(messages=messages, recent_questions=recent_questions,
                               show_sql=show_sql, revision=revision), f, ensure_ascii=False)
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        return revision
