"""Time the same prompt-to-result flow in the chat and the benchmark."""
from time import perf_counter_ns

from backend.engine import ask


def run_question(question, context=()):
    started = perf_counter_ns()
    result = ask(question, context)
    result['response_ms'] = (perf_counter_ns() - started) / 1_000_000
    return result


def format_response_time(milliseconds):
    if milliseconds < 1000:
        return f'{milliseconds:.1f} ms'
    return f'{milliseconds / 1000:.2f} s'
