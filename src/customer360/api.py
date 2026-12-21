"""Paginated loopback CRM API and a bounded, retrying snapshot client."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from .pipeline import private_dir, validate_batch_id

def make_server(data_dir, port=8765):
    incoming = private_dir(data_dir) / 'incoming'
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            try:
                if parsed.path != '/customers':
                    self.send_error(404)
                    return
                batch = query.get('batch', [''])[0]
                validate_batch_id(batch)
                page = int(query.get('page', ['1'])[0])
                if page < 1:
                    raise ValueError()
                envelope = json.loads((incoming / batch / 'crm.json').read_text())
                size = 7
                start = (page-1)*size
                records = envelope['records'][start:start+size]
                result = {'fields': envelope['fields'], 'records': records,
                          'next_page': page+1 if start+size < len(envelope['records']) else None}
                body = json.dumps(result).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (ValueError, FileNotFoundError):
                self.send_error(400, 'Unknown batch or invalid request')
        def log_message(self, *_args):
            pass  # Do not log source data or arbitrary query strings.
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)

def fetch_crm(base_url, batch_id, data_dir):
    validate_batch_id(batch_id)
    parsed = urlsplit(base_url)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError('Expected an HTTP(S) base URL without query or fragment')
    records, fields, seen, page = [], None, set(), 1
    while page is not None:
        if type(page) is not int or page < 1 or page in seen or len(seen) >= 10000:
            raise ValueError('Invalid or cyclic pagination')
        seen.add(page)
        url = base_url.rstrip('/') + '/customers?' + urlencode({'batch': batch_id, 'page': page})
        for attempt in range(3):
            try:
                with urlopen(url, timeout=10) as response:
                    result = json.load(response)
                break
            except HTTPError as exc:
                if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                    raise
                time.sleep(0.1 * (2 ** attempt))
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(0.1 * (2 ** attempt))
        if not isinstance(result, dict) or not isinstance(result.get('records'), list) or not isinstance(result.get('fields'), list):
            raise ValueError('Invalid API response')
        if 'next_page' not in result:
            raise ValueError('Missing pagination marker')
        if fields is not None and fields != result['fields']:
            raise ValueError('Schema changed during API pagination')
        fields = result['fields']
        records.extend(result['records'])
        page = result['next_page']
    content = json.dumps({'fields': fields, 'records': records}, indent=2) + '\n'
    directory = private_dir(data_dir) / 'incoming' / batch_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'crm.json'
    if path.exists() and path.read_text() != content:
        raise ValueError('Existing CRM snapshot differs; use a new batch ID')
    temp = path.with_suffix('.json.tmp')
    temp.write_text(content)
    temp.replace(path)
    return {'records': len(records), 'pages': len(seen), 'path': str(path)}
