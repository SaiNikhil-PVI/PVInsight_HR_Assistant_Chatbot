"""Start the local PostgreSQL-backed chatbot."""
import argparse
import os
import shutil
import socket
import subprocess
import sys
from urllib.error import URLError
from urllib.request import urlopen

import psycopg

from backend.connections.ollama import OLLAMA_URL, ollama_model
from backend.prompts.planning import system_prompt
from db.connection.postgres import database_health, select_source
from db.schema.catalog import ROOT


def open_port(host):
    for port in range(8501, 8521):
        with socket.socket() as probe:
            try:
                probe.bind((host, port))
            except OSError:
                continue
            return port
    raise OSError(f'Could not bind {host} on ports 8501 through 8520. Check the server IP and ports.')


def start_ollama_if_available():
    try:
        with urlopen(f'{OLLAMA_URL}/api/tags', timeout=2):
            return
    except (URLError, OSError):
        ollama = shutil.which('ollama')
        if ollama:
            subprocess.Popen([ollama, 'serve'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            print('Ollama was not found. Install it and pull the configured model before asking questions.')


def main():
    if sys.argv[1:2] == ['--import']:
        from db.schema.profiles.hr.importer import main as load
        return load(sys.argv[2:])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--check', action='store_true', help='Verify the database without starting the UI.')
    args = parser.parse_args()
    try:
        system_prompt()
        label = select_source(args.demo)
        os.environ['TAG_DATA_LABEL'] = label
        name, counts = database_health()
        print(f'Data source: {label}\nPostgreSQL database: {name}', flush=True)
        if args.check:
            for table, count in counts.items():
                print(f'{table}: {count:,}')
            return 0
        print(f'Local model: {ollama_model()}', flush=True)
        start_ollama_if_available()
        host = os.getenv('CHATBOT_BIND_ADDRESS') or os.getenv('HR_BIND_ADDRESS') or '127.0.0.1'
        port = open_port(host)
        print(f'Chat URL: http://{host}:{port}', flush=True)
        return subprocess.call([
            sys.executable, '-m', 'streamlit', 'run', 'frontend/app.py',
            '--server.address', host, '--server.port', str(port),
            '--browser.gatherUsageStats', 'false',
        ], cwd=ROOT)
    except psycopg.Error as exc:
        print(f'Startup failed: PostgreSQL connection or database error ({exc.sqlstate or type(exc).__name__}). '
              'Check that PostgreSQL is running, the reader credentials are correct, and the data was imported.',
              file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f'Startup failed: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
