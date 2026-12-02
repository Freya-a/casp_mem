import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from scripts.detached_smoke import collect_completed, write_combined


def test_resume_uses_complete_readbacks_and_ignores_interrupted_json(tmp_path):
    first = tmp_path / 'first'
    second = tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    (first / 'predictions.jsonl').write_text(
        json.dumps({'sample_id': 'a', 'status': 'success', 'database_readback': [{'memory': 'old'}]}) + '\n'
        + '{"sample_id":"b"')
    (second / 'predictions.jsonl').write_text(
        json.dumps({'sample_id': 'b', 'status': 'failed', 'error': 'APIConnectionError: Connection error.', 'database_readback': []}) + '\n'
        + json.dumps({'sample_id': 'a', 'status': 'success', 'database_readback': [{'memory': 'new'}]}) + '\n')
    result = collect_completed([first, second], ['a', 'b'])
    assert set(result) == {'a'}
    assert result['a'][0]['database_readback'][0]['memory'] == 'new'
    assert result['a'][1] == second


def test_combined_results_keep_only_selected_trace_and_require_all_samples(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'trace.jsonl').write_text('\n'.join(json.dumps(x) for x in [
        {'sample_id': 'a', 'kind': 'start'}, {'sample_id': 'b', 'kind': 'start'}]) + '\n')
    row = {'sample_id': 'a', 'status': 'success', 'database_readback': []}
    completed = {'a': (row, source)}
    with pytest.raises(ValueError, match='missing'):
        write_combined(tmp_path / 'combined', ['a', 'b'], completed)
    out = write_combined(tmp_path / 'combined', ['a'], completed)
    records = [json.loads(x) for x in (out / 'predictions.jsonl').read_text().splitlines()]
    trace = [json.loads(x) for x in (out / 'trace.jsonl').read_text().splitlines()]
    assert records == [row]
    assert len(trace) == 1 and trace[0]['sample_id'] == 'a' and trace[0]['run_source'] == str(source)


def test_model_health_check_bypasses_inherited_proxy(monkeypatch):
    from scripts.detached_smoke import wait_for_server
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
        def log_message(self, *args):
            pass
    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv('http_proxy', 'http://127.0.0.1:1')
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    monkeypatch.setenv('no_proxy', '')
    monkeypatch.setenv('NO_PROXY', '')
    try:
        wait_for_server(SimpleNamespace(poll=lambda: None), timeout=2, port=server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_resume_prioritizes_unfinished_diagnostic_cases():
    from scripts.detached_smoke import next_batch
    assert next_batch(['a', 'b', 'c'], {'a': object()}, ['c']) == ['c']
    assert next_batch(['a', 'b', 'c'], {'a': object(), 'c': object()}, ['c']) == ['b']
