"""Local native HTTP transport fixtures; never installed in a guest app."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.do_POST()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if self.path == '/redirect':
            self.send_response(307)
            self.send_header('Location', '/echo')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if self.path == '/slow':
            time.sleep(3)
        if self.path == '/cookie':
            body = self.headers.get('Cookie', '').encode()
        elif self.path == '/echo':
            body = self.command.encode() + b':' + self.headers.get('X-Probe', '').encode() + b':' + body
        self.send_response(404 if self.path == '/missing' else 200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Length', str(len(body)))
        if self.path == '/set-cookie':
            self.send_header('Set-Cookie', 'transport_probe=retained; Path=/')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


def start():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_port}'
