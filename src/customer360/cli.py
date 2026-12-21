import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Thread

from .api import fetch_crm, make_server
from .contracts import ContractError
from .pipeline import PROJECT, run_batch
from .report import publish
from .seed import seed

def main(argv=None):
    parser = argparse.ArgumentParser(description='Customer 360 engineering lab (synthetic data only)')
    parser.add_argument('--data-dir', type=Path, default=PROJECT / 'data', help='Isolated input, warehouse, and export directory')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('seed', help='Create deterministic demo input batches without overwriting edits')
    demo = commands.add_parser('demo', help='Seed, fetch paginated CRM over local HTTP, process two days, publish')
    demo.add_argument('--offline', action='store_true', help='Read the seeded CRM snapshot without HTTP')
    run = commands.add_parser('run', help='Process/replay an immutable source batch and publish')
    run.add_argument('--batch', required=True)
    run.add_argument('--as-of', required=True, help='Explicit YYYY-MM-DD business date')
    commands.add_parser('publish', help='Rebuild safe exports from committed Gold tables')
    serve = commands.add_parser('serve', help='Serve only public exports on loopback')
    serve.add_argument('--port', type=int, default=8080)
    api = commands.add_parser('mock-api', help='Serve the synthetic paginated CRM API on loopback')
    api.add_argument('--port', type=int, default=8765)
    fetch = commands.add_parser('fetch-crm', help='Acquire an immutable CRM API snapshot')
    fetch.add_argument('--url', default='http://127.0.0.1:8765')
    fetch.add_argument('--batch', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'seed':
            print(seed(args.data_dir))
        elif args.command == 'demo':
            seed(args.data_dir)
            if not args.offline:
                server = make_server(args.data_dir, 0)
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    for batch in ['2026-12-01', '2026-12-02']:
                        result = fetch_crm(f'http://127.0.0.1:{server.server_port}', batch, args.data_dir)
                        print(json.dumps({'crm_fetch': result}))
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join()
            # Both batches use the final business date so the full demo is rerunnable.
            for batch in ['2026-12-01', '2026-12-02']:
                print(json.dumps(run_batch(args.data_dir, batch, '2026-12-02'), indent=2))
            print(f'Published: {publish(args.data_dir)}')
        elif args.command == 'run':
            print(json.dumps(run_batch(args.data_dir, args.batch, args.as_of), indent=2))
            print(f'Published: {publish(args.data_dir)}')
        elif args.command == 'publish':
            print(publish(args.data_dir))
        elif args.command == 'fetch-crm':
            print(json.dumps(fetch_crm(args.url, args.batch, args.data_dir)))
        elif args.command == 'mock-api':
            server = make_server(args.data_dir, args.port)
            print(f'Synthetic CRM API: http://127.0.0.1:{server.server_port}/customers?batch=2026-12-01', flush=True)
            try:
                server.serve_forever()
            finally:
                server.server_close()
        elif args.command == 'serve':
            public = args.data_dir.resolve() / 'public'
            if not (public / 'dashboard.html').exists():
                raise ValueError('Run c360 demo or c360 publish first')
            handler = partial(SimpleHTTPRequestHandler, directory=str(public))
            server = ThreadingHTTPServer(('127.0.0.1', args.port), handler)
            print(f'Dashboard: http://127.0.0.1:{server.server_port}/dashboard.html', flush=True)
            try:
                server.serve_forever()
            finally:
                server.server_close()
        return 0
    except KeyboardInterrupt:
        return 0
    except (ContractError, ValueError, FileNotFoundError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
