import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError
from urllib.request import urlopen


class FixtureHandler(BaseHTTPRequestHandler):
    def send_body(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class BackendHandler(FixtureHandler):
    def do_GET(self):
        if self.path != "/data":
            self.send_error(404)
            return

        self.send_body(200, "text/plain; charset=utf-8", b"Hello from the shared backend")


class FrontendHandler(FixtureHandler):
    def do_GET(self):
        try:
            with urlopen(self.server.backend_url, timeout=3) as response:
                message = response.read().decode("utf-8")
        except (URLError, TimeoutError):
            self.send_error(502, "Shared backend unavailable")
            return

        name = escape(self.server.frontend_name)
        path = escape(self.path)
        body = (
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            f"<title>{name}</title><h1>{name}</h1>"
            f"<p>{escape(message)}</p><p>Requested path: {path}</p></html>"
        ).encode("utf-8")
        self.send_body(200, "text/html; charset=utf-8", body)


def main():
    role = os.environ["ROLE"]
    port = int(os.environ.get("PORT", "8000"))
    if role == "backend":
        handler = BackendHandler
    elif role == "frontend":
        handler = FrontendHandler
    else:
        raise ValueError(f"Unknown HTTP fixture role: {role}")

    with ThreadingHTTPServer(("0.0.0.0", port), handler) as server:
        if role == "frontend":
            server.frontend_name = os.environ["FRONTEND_NAME"]
            server.backend_url = os.environ["BACKEND_URL"]
        server.serve_forever()


if __name__ == "__main__":
    main()
