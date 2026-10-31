"""Serves the production build with the API behind /api, like the deployed app.

`ng serve` never runs the service worker, so the installable app (PWA) can
only be tried on a production build. This server does what the reverse proxy
will do in deployment: it serves dist/frontend/browser, sends every page URL
to index.html, and forwards /api/... to FastAPI with the /api prefix removed
(the same rule as proxy.conf.json). Standard library only.

    cd frontend
    npx ng build
    python tools/serve.py                       # http://localhost:4300
    python tools/serve.py --port 4300 --api http://127.0.0.1:8000
    python tools/serve.py --host 0.0.0.0        # also reachable from a phone on the same Wi-Fi

Browsers allow service workers on https:// and on localhost only. To try the
installed app on a phone, connect it by USB and use Chrome's port forwarding
(chrome://inspect, "Port forwarding": 4300 -> localhost:4300), then open
http://localhost:4300 on the phone. With --host 0.0.0.0 a phone on the same
network opens http://<laptop IP>:4300 and uses the app in its browser; over
plain http on an IP address the browser does not run the service worker, so
installation needs localhost (USB forwarding) or an https:// address.
"""
import argparse
import http.client
import os
import socket
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.normpath(os.path.join(HERE, "..", "dist", "frontend", "browser"))

# Files that must be checked again on every load: the page and the service
# worker's own files. Everything else has a content hash in its name.
NO_CACHE = {"/index.html", "/ngsw-worker.js", "/ngsw.json", "/safety-worker.js", "/worker-basic.min.js",
            "/manifest.webmanifest"}

# Hop-by-hop headers are not forwarded (RFC 9110, section 7.6.1).
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
       "transfer-encoding", "upgrade", "host"}


def make_handler(api: str):
    target = urlsplit(api)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=DIST, **kw)

        def log_message(self, fmt, *args):  # one short line per request
            sys.stderr.write("%s %s\n" % (self.command, self.path))

        # ------------------------------------------------------------ API

        def proxy(self) -> None:
            path = self.path[len("/api"):] or "/"
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            conn = http.client.HTTPConnection(target.hostname, target.port or 80, timeout=300)
            try:
                conn.request(self.command, path, body=body, headers=headers)
                res = conn.getresponse()
                data = res.read()
            except OSError:
                self.send_error(502, "FastAPI does not answer: start it with uvicorn app.main:app")
                return
            finally:
                conn.close()
            self.send_response(res.status, res.reason)
            for k, v in res.getheaders():  # several Set-Cookie headers stay separate
                if k.lower() not in HOP and k.lower() != "content-length":
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.startswith("/api/") or self.path == "/api":
                return self.proxy()
            path = urlsplit(self.path).path
            if path == "/" or not os.path.isfile(os.path.join(DIST, path.lstrip("/"))):
                self.path = "/index.html"   # an app route: the app's router takes it from here
            return super().do_GET()

        def do_HEAD(self):
            return self.do_GET()

        def do_POST(self):
            return self.proxy() if self.path.startswith("/api/") else self.send_error(405)

        do_PUT = do_POST
        do_PATCH = do_POST
        do_DELETE = do_POST

        def end_headers(self):
            if not self.path.startswith("/api"):
                path = urlsplit(self.path).path
                cache = "no-cache" if path in NO_CACHE else "public, max-age=31536000, immutable"
                self.send_header("Cache-Control", cache)
            super().end_headers()

    Handler.extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                              ".webmanifest": "application/manifest+json", ".js": "text/javascript"}
    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=4300)
    ap.add_argument("--api", default="http://127.0.0.1:8000", help="FastAPI address")
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on; 0.0.0.0 opens the server to the local network")
    args = ap.parse_args()
    if not os.path.isfile(os.path.join(DIST, "index.html")):
        sys.exit(f"No build in {DIST}: run `npx ng build` first.")
    print(f"Khedma on http://localhost:{args.port}  (API: {args.api})")
    if args.host == "0.0.0.0":
        print(f"On the local network: http://{lan_ip()}:{args.port}")
    ThreadingHTTPServer((args.host, args.port), make_handler(args.api)).serve_forever()


def lan_ip() -> str:
    """The address other devices on the network use to reach this computer."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # no packet is sent: this only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "<this computer's IP>"
    finally:
        s.close()


if __name__ == "__main__":
    main()
