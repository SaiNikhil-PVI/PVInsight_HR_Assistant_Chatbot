"""Local Streamlit workspace for the PVInsight chatbot."""
import base64
from html import escape
import os
import psycopg
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.components.v1 import declare_component

from backend import history_store
from backend.connections.ollama import ollama_model
from backend.question_runner import format_response_time, run_question
from db.connection.postgres import MAX_ROWS, database_health
from db.schema.catalog import load_profile


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / 'assets'
PROFILE = load_profile()
UI = PROFILE.ui
TITLE = UI.get('title', 'Data Assistant')
WORKSPACE = UI.get('workspace', 'Data')
DESCRIPTION = UI.get('description', 'Ask about the records in the selected database.')
CARDS = UI.get('cards', [])
SUGGESTIONS = UI.get('suggestions', [])


st.set_page_config(
    page_title=f'PVInsight · {TITLE}',
    page_icon=str(ASSETS / 'pvinsight-icon.png'),
    layout='wide',
    initial_sidebar_state='expanded',
)
st.markdown(
    '<style>' + (ASSETS / 'workspace.css').read_text(encoding='utf-8') + '</style>',
    unsafe_allow_html=True,
)

browser_identity = declare_component('browser_history', path=ROOT / 'browser_history')
browser_id = browser_identity(key='browser_history_identity', default=None)
if browser_id is None:
    st.stop()
try:
    history_store.browser_path(browser_id)
except ValueError:
    st.error('The browser could not initialize chat history. Reload the page to try again.')
    st.stop()


@st.cache_resource
def query_workers():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix='database-query')


def persist(*, reset=False):
    try:
        st.session_state.history_revision = history_store.save(
            browser_id,
            st.session_state.messages, st.session_state.recent_questions, st.session_state.show_sql,
            expected_revision=st.session_state.history_revision, reset=reset,
        )
    except history_store.StaleConversation:
        # A previously cleared conversation takes precedence over an older reply.
        st.session_state.pop('history_error', None)
    except (OSError, ValueError):
        st.session_state.history_error = 'Chat history could not be saved. Check write access to the history file.'
    else:
        st.session_state.pop('history_error', None)


def discard_pending():
    current = st.session_state.pop('current_query', None)
    if current:
        current[1].cancel()
    st.session_state.pop('queued_questions', None)
    st.session_state.pop('pending_question', None)


def reset_conversation(clear_recent=False):
    discard_pending()
    st.session_state.messages = []
    if clear_recent:
        st.session_state.recent_questions = []
    st.session_state.composer_revision += 1
    persist(reset=True)


try:
    saved = history_store.load(browser_id)
except (OSError, ValueError):
    saved = {'revision': st.session_state.get('history_revision', 0)}
    if 'history_revision' not in st.session_state:
        st.session_state.history_error = 'Saved chat history could not be read.'
revision = saved.get('revision', 0)
if st.session_state.get('history_revision') != revision:
    discard_pending()
    for key, default in (('messages', []), ('recent_questions', []), ('show_sql', False)):
        st.session_state[key] = saved.get(key, default)
    st.session_state.history_revision = revision
    st.session_state.composer_revision = st.session_state.get('composer_revision', -1) + 1

composer_key = f"composer_{st.session_state.composer_revision}"


def fill_suggestion():
    question = st.session_state.get('question_suggestion')
    if question:
        st.session_state[composer_key] = question
    st.session_state.question_suggestion = ''


def start_query(question):
    context = tuple(st.session_state.messages)
    future = query_workers().submit(run_question, question, context)
    st.session_state.current_query = (question, future, st.session_state.history_revision)


@st.fragment(run_every=0.35)
def pending_reply():
    active = st.session_state.get('current_query')
    if not active:
        return
    question, future, started_revision = active
    if not future.done():
        st.caption(f'Waiting for {ollama_model()}…')
        return
    try:
        result = future.result()
    except Exception:
        result = {'message': 'Unable to retrieve results. Check the database connection and the local Ollama service.'}
    st.session_state.pop('current_query', None)
    if started_revision == st.session_state.history_revision:
        st.session_state.messages.append((question, result))
        recent = [previous for previous in st.session_state.recent_questions if previous != question]
        st.session_state.recent_questions = [question, *recent[:19]]
        persist()
        queued = st.session_state.get('queued_questions')
        if queued:
            start_query(queued.pop(0))
    st.rerun()


with st.sidebar:
    logo = base64.b64encode((ASSETS / 'pvinsight-logo.png').read_bytes()).decode('ascii')
    st.markdown(
        f'<div class="brand-lockup"><img src="data:image/png;base64,{logo}" alt="PVinsight Inc."></div>'
        f'<p class="workspace-label">{escape(WORKSPACE)}</p>',
        unsafe_allow_html=True,
    )
    st.button('＋ New conversation', use_container_width=True, key='new_conversation',
              on_click=reset_conversation)
    st.button('Clear conversation', use_container_width=True, key='clear_conversation',
              on_click=reset_conversation, args=(True,))
    st.markdown('#### Recent questions')
    if not st.session_state.recent_questions:
        st.caption('Your recent questions will appear here.')
    for i, question in enumerate(st.session_state.recent_questions):
        if st.button(question[:72], key=f'recent_{i}', help=question, use_container_width=True):
            st.session_state.pending_question = question
    st.divider()
    st.caption(f'Local model · {ollama_model()}')
    show_sql = st.toggle('Show SQL', key='show_sql', on_change=persist)
    if SUGGESTIONS:
        st.selectbox(
            'Suggested questions', ('', *SUGGESTIONS),
            format_func=lambda value: value or 'Choose a question',
            key='question_suggestion', on_change=fill_suggestion,
        )
    if st.session_state.get('history_error'):
        st.warning(st.session_state.history_error)
    else:
        st.caption('Conversation history is specific to this browser.')

label = os.getenv('TAG_DATA_LABEL', PROFILE.source_label)
demo = os.getenv('TAG_EXPECTED_DATASET') == 'demo'
try:
    _, counts = database_health()
    ready = True
except (OSError, ValueError, psycopg.Error):
    ready = False
    counts = {}
    st.error('The chatbot could not read the selected database. Check the data source.')

st.markdown(
    '<section class="workspace-hero">'
    f'<div class="workspace-kicker">PVINSIGHT &nbsp; / &nbsp; {escape(WORKSPACE.upper())}</div>'
    f'<h1>{escape(TITLE)}</h1>'
    f'<p>{escape(DESCRIPTION)}</p>'
    '</section>',
    unsafe_allow_html=True,
)
if demo:
    st.info('Sample data is active. Launch with the configured company PostgreSQL connection to use company records.')
if ready and not any(counts.values()):
    st.warning('The selected tables are empty.')
if counts:
    with st.expander(f'{label} · Read-only database'):
        st.dataframe(
            [{'Table': table, 'Records': count} for table, count in counts.items()],
            hide_index=True, use_container_width=True,
        )


def display_result(result):
    interpreted = result.get('interpreted_question')
    if interpreted:
        st.caption('Interpreted question')
        st.text(interpreted[0].upper() + interpreted[1:])
    non_query_labels = {
        'guidance': 'AI guidance', 'clarify': 'Clarification',
        'unavailable': 'Unavailable data', 'refuse': 'Request declined',
    }
    label = non_query_labels.get(result.get('reply_type'))
    if label:
        st.caption(f'{label} · No database result')
    st.text(result.get('message', 'No response.'))
    if isinstance(result.get('response_ms'), (int, float)):
        timing = ['Response time · ' + format_response_time(result['response_ms'])]
        if result.get('model_calls'):
            timing.append(result['model'])
            if result['model_calls'] > 1:
                timing.append(f"{result['model_calls']} model calls")
        st.caption(' · '.join(timing))
    if result.get('suggested_question'):
        st.caption('Suggested question')
        st.text(result['suggested_question'])
    rows, columns = result.get('rows', []), result.get('columns', [])
    numeric_answer = len(rows) == len(columns) == 1 and isinstance(rows[0][0], (int, float))
    if rows and not numeric_answer:
        # Preserve all result columns if a query returns duplicate labels.
        labels = []
        for column in columns:
            label = column
            suffix = 2
            while label in labels:
                label = f'{column} ({suffix})'
                suffix += 1
            labels.append(label)
        st.dataframe(pd.DataFrame(rows, columns=labels), hide_index=True, use_container_width=True)
    if result.get('truncated'):
        st.caption(f'Showing the first {MAX_ROWS} records.')
    with st.expander('SQL statement', expanded=show_sql):
        if result.get('sql'):
            st.code(result['sql'], language='sql')
            if result.get('parameters'):
                st.json(result['parameters'])
        else:
            st.caption('No SQL statement was executed for this reply.')


def display_question(question, index):
    with st.container(key=f'userbubble_{index}'), st.chat_message('user'):
        st.text(question)


if not st.session_state.messages and CARDS:
    st.markdown('### Start with a question')
    for first in range(0, len(CARDS), 3):
        for column, card in zip(st.columns(3), CARDS[first:first + 3]):
            label = card['label']
            description = card.get('demo_description', card['description']) if demo else card['description']
            question = card.get('demo_question', card['question']) if demo else card['question']
            with column:
                if st.button(
                    f'**{label}**  \n{description}', key=f'suggest_{first}_{label}',
                    use_container_width=True, disabled=not ready,
                ):
                    st.session_state.pending_question = question

for index, (question, result) in enumerate(st.session_state.messages):
    display_question(question, index)
    with st.chat_message('assistant'):
        display_result(result)

if st.session_state.get('current_query'):
    index = len(st.session_state.messages)
    display_question(st.session_state.current_query[0], index)
    with st.chat_message('assistant'):
        pending_reply()
    queued = len(st.session_state.get('queued_questions', []))
    if queued:
        st.caption('One question is queued.' if queued == 1 else f'{queued} questions are queued.')

typed = st.chat_input(UI.get('placeholder', 'Ask a question about your data'), key=composer_key,
                      disabled=not ready, max_chars=2000)
clicked = st.session_state.pop('pending_question', '')
question = (typed or clicked).strip()
if question and ready:
    if not st.session_state.get('current_query'):
        start_query(question)
        st.rerun()
    else:
        st.session_state.setdefault('queued_questions', []).append(question)
        st.rerun()
