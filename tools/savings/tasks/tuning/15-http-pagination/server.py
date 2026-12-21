from http.server import BaseHTTPRequestHandler, HTTPServer
import json
ITEMS = list(range(1, 11))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({'items': ITEMS}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args): pass
if __name__ == '__main__': HTTPServer(('127.0.0.1', 8000), Handler).serve_forever()
