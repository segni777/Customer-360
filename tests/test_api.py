from threading import Thread
import json
from urllib.error import HTTPError

import pytest

from customer360 import api
from customer360.api import fetch_crm, make_server
from customer360.seed import seed

def test_real_paginated_http_roundtrip(tmp_path):
    source = tmp_path / 'source'
    target = tmp_path / 'target'
    seed(source)
    server = make_server(source, 0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = fetch_crm(f'http://127.0.0.1:{server.server_port}', '2026-12-01', target)
        assert result['records'] == 25
        assert result['pages'] == 4
        assert (source / 'private/incoming/2026-12-01/crm.json').read_bytes() == (target / 'private/incoming/2026-12-01/crm.json').read_bytes()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

class Response:
    def __init__(self, result):
        self.result = result
    def __enter__(self):
        import io
        return io.StringIO(json.dumps(self.result))
    def __exit__(self, *_args):
        pass

def test_retry_transient_http_error(tmp_path, monkeypatch):
    calls = []
    def request(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise HTTPError(url, 503, 'Unavailable', {}, None)
        return Response({'fields': [], 'records': [], 'next_page': None})
    monkeypatch.setattr(api, 'urlopen', request)
    monkeypatch.setattr(api.time, 'sleep', lambda _: None)
    result = fetch_crm('http://localhost:9999', 'test', tmp_path)
    assert len(calls) == 2
    assert result['records'] == 0

def test_pagination_cycle_never_publishes_partial_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(api, 'urlopen', lambda *args, **kw: Response({'fields': [], 'records': [], 'next_page': 1}))
    with pytest.raises(ValueError, match='cyclic'):
        fetch_crm('http://localhost:9999', 'test', tmp_path)
    assert not (tmp_path / 'private/incoming/test/crm.json').exists()
