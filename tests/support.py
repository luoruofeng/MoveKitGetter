"""测试用的本地 HTTP 模拟服务器。"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from typing import Callable

Response = tuple[int, dict[str, str], bytes]
Responder = Callable[[str], Response]


class StubHttpServer:
    """记录请求路径并按 responder 返回响应的本地服务器。"""

    def __init__(self, responder: Responder) -> None:
        self.requests: list[str] = []
        self._responder = responder
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                owner.requests.append(self.path)
                status, headers, body = owner._responder(self.path)
                self.send_response(status)
                response_headers = {"Content-Type": "text/html; charset=utf-8"}
                response_headers.update(headers)
                for name, value in response_headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "StubHttpServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> "StubHttpServer":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.stop()
