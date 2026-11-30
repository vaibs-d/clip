#!/usr/bin/env python3
"""Same-origin demo server for the BBG Credit renewal UI.

Serves web/index.html on http://localhost:PORT and reverse-proxies the API
paths to a RWAP backend (default: the live ALB). Because the browser only ever
talks to localhost, there is no CORS to configure - the deployed ALB does not
answer OPTIONS preflights, so a proxy is the reliable way to demo the hosted
backend from a local page.

Usage:
    python web/serve_demo.py                       # -> live ALB, port 8788
    python web/serve_demo.py --backend http://host --port 9000

Outbound calls honour HTTP_PROXY / HTTPS_PROXY from the environment, so this
works from behind the corporate proxy. Open the printed URL, click
"Connect with a workspace key", leave the base URL blank (same origin), and
paste the rya_sk_... key. (Do not use port 8932 - the UI treats that port as a
separate-API dev split; any other port serves same-origin.)
"""
import argparse
import http.server
import os
import urllib.error
import urllib.request

DEFAULT_BACKEND = "http://loan-r-LoadB-zgIzVfu9YTjx-2105324260.us-east-1.elb.amazonaws.com"
# Path prefixes that are forwarded to the backend; everything else is a static file.
API_PREFIXES = ("/agents", "/approvals", "/files", "/runs", "/v1", "/healthz")
WEB_DIR = os.path.dirname(os.path.abspath(__file__))


def make_handler(backend: str):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=WEB_DIR, **kw)

        def _is_api(self) -> bool:
            return self.path.startswith(API_PREFIXES)

        def _proxy(self):
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(length) if length else None
            url = backend + self.path
            req = urllib.request.Request(url, data=body, method=self.command)
            for h in ("Authorization", "Content-Type", "Accept"):
                if h in self.headers:
                    req.add_header(h, self.headers[h])
            try:
                with urllib.request.urlopen(req, timeout=300) as resp:
                    data = resp.read()
                    self.send_response(resp.status)
                    ct = resp.headers.get("Content-Type", "application/json")
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
            except urllib.error.HTTPError as e:
                data = e.read()
                self.send_response(e.code)
                self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:  # noqa: BLE001 - surface as 502 for the UI
                msg = f'{{"error":"proxy_failed","detail":{e!r}}}'.encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)

        def do_GET(self):
            if self._is_api():
                return self._proxy()
            if self.path in ("/", ""):
                self.path = "/index.html"
            return super().do_GET()

        def do_POST(self):
            return self._proxy() if self._is_api() else self.send_error(404)

        def do_PUT(self):
            return self._proxy() if self._is_api() else self.send_error(404)

        def log_message(self, fmt, *args):  # quieter console
            if self._is_api() if hasattr(self, "path") else False:
                super().log_message(fmt, *args)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default=DEFAULT_BACKEND, help="RWAP backend base URL")
    ap.add_argument("--port", type=int, default=8788)
    args = ap.parse_args()
    backend = args.backend.rstrip("/")
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(backend))
    print(f"BBG Credit demo UI   ->  http://localhost:{args.port}")
    print(f"proxying API         ->  {backend}")
    print("Open the URL, click 'Connect with a workspace key', leave base blank, paste rya_sk_...")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
