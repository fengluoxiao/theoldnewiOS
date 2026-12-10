"""Receive bounded diagnostic snapshots on the computer's Tailscale address."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import queue
import subprocess
import threading

PORT = 27891
MAX_REPORT = 1024 * 1024


def tailscale_ip() -> str:
    executable = Path('C:/Program Files/Tailscale/tailscale.exe')
    command = str(executable) if executable.exists() else 'tailscale'
    result = subprocess.run([command, 'ip', '-4'], capture_output=True, text=True,
                            timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    result.check_returncode()
    address = result.stdout.strip().splitlines()[0]
    ipaddress.ip_address(address)
    return address


class Collector:
    def __init__(self, folder: Path, bind: str, port: int = PORT):
        self.folder = folder.resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.latest = self.folder / 'OldNewiOS-diagnostics-live.txt'
        self.events: queue.Queue[dict] = queue.Queue(maxsize=8)
        self.lock = threading.Lock()
        collector = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_POST(self):
                if self.path != '/logs':
                    self.send_error(404); return
                try:
                    count = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    self.send_error(400); return
                if not 0 < count <= MAX_REPORT or self.headers.get('Transfer-Encoding'):
                    self.send_error(413); return
                self.connection.settimeout(8)
                try:
                    raw = self.rfile.read(count)
                    if len(raw) != count:
                        self.send_error(400); return
                    report = raw.decode('utf-8')
                    if not report.startswith('OldNewiOS diagnostic report\n'):
                        self.send_error(400); return
                    collector.accept(report, self.client_address[0])
                except (OSError, UnicodeError, ValueError):
                    self.send_error(400); return
                self.send_response(200)
                self.send_header('Content-Length', '2')
                self.send_header('Connection', 'close')
                self.end_headers()
                self.wfile.write(b'OK')
                self.close_connection = True

            def do_GET(self):
                self.send_error(405)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer((bind, port), Handler)
        self.server.daemon_threads = True
        self.thread: threading.Thread | None = None

    def accept(self, report: str, peer: str):
        header = report.split('\nBUILD\n', 1)[0]
        app = next((line[10:] for line in header.splitlines() if line.startswith('Last app: ')), '(none)')
        event = dict(report=report, app=app, peer=peer,
                     received=datetime.now(timezone.utc).isoformat(), path=str(self.latest))
        with self.lock:
            temporary = self.latest.with_suffix('.tmp')
            temporary.write_text(report, encoding='utf-8', newline='\n')
            temporary.replace(self.latest)
            # Keep each distinct application separately as well as the live view.
            import hashlib
            identity = hashlib.sha256(app.encode()).hexdigest()[:12]
            (self.folder / f'app-{identity}.txt').write_text(report, encoding='utf-8', newline='\n')
            (self.folder / 'latest.json').write_text(json.dumps(
                {k: v for k, v in event.items() if k != 'report'}, ensure_ascii=False, indent=2), encoding='utf-8')
            while self.events.full():
                try: self.events.get_nowait()
                except queue.Empty: break
            self.events.put_nowait(event)

    def start(self):
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        if self.thread: self.thread.join(timeout=3)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--bind')
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--output', type=Path, default=Path('D:/OldNewiOS/outputs/live-logs'))
    args = parser.parse_args()
    bind = args.bind or tailscale_ip()
    collector = Collector(args.output, bind, args.port)
    print(f'Listening on {bind}:{collector.server.server_port}', flush=True)
    collector.start()
    try:
        while True:
            event = collector.events.get()
            print(json.dumps({k:v for k,v in event.items() if k != 'report'}, ensure_ascii=True), flush=True)
    except KeyboardInterrupt: pass
    finally: collector.close()
