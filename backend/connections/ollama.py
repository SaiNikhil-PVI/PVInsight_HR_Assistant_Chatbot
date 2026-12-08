"""Connection to the local Ollama service."""
import os

import requests

OLLAMA_URL = 'http://127.0.0.1:11434'
QWEN_MODEL = 'qwen3.5:9b'


def ollama_model():
    return os.getenv('OLLAMA_MODEL', '').strip() or QWEN_MODEL


def ollama_request(endpoint, payload, *, timeout):
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(f'{OLLAMA_URL}/api/{endpoint}', json=payload,
                                timeout=timeout, allow_redirects=False)
        if 300 <= response.status_code < 400:
            raise requests.ConnectionError('The local Ollama endpoint redirected the request.')
        response.raise_for_status()
        return response.json()


