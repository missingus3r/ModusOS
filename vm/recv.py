import sys; from http.server import *
class H(BaseHTTPRequestHandler):
    def do_PUT(self):
        open(sys.argv[1],'wb').write(self.rfile.read(int(self.headers['content-length']))); self.send_response(200); self.end_headers()
    def log_message(self,*a): pass
s=HTTPServer(('127.0.0.1',8098),H); s.timeout=25; s.handle_request()
