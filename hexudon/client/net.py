"""Tầng HTTP dùng chung cho các kênh mạng: SSL, User-Agent, chặn cứng đồng hồ.

Chỉ dùng thư viện chuẩn. Hai bài học đo được trên server thi thật ngày
2026-09-21 nằm ở đây, thay vì rải trong từng client:

- Cloudflare trả 403 "error code: 1010" cho User-Agent mặc định Python-urllib;
- Python cài từ python.org trên macOS không mang kho CA, HTTPS nào cũng lỗi SSL.
"""

import base64
import http.client
import json
import os
import socket
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

USER_AGENT = "hexudon-bot/1.0"


@dataclass
class Response:
    status: int                                    # 0 nghĩa là lỗi mạng hoặc quá hạn
    payload: object = None                         # JSON đã đọc; body lạ thành {"raw": ...}
    headers: Dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None                    # lỗi mạng đã scrub, nếu status == 0


def load_env(path: str) -> Dict[str, str]:
    """Đọc file .env dạng KEY=VALUE; thiếu file thì trả rỗng."""
    values: Dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def jwt_claims(token: str) -> dict:
    """Đọc claims của JWT (id đội, tên đội, hạn dùng) mà không xác minh chữ ký.

    Bot không có khoá và chỉ cần đọc; server mới là bên kiểm tra. Token hỏng
    thì trả {} thay vì ném lỗi.
    """
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        claims = json.loads(base64.urlsafe_b64decode(part))
    except Exception:
        return {}
    return claims if isinstance(claims, dict) else {}


def default_ca_files() -> List[str]:
    """Kho CA dự phòng theo thứ tự ưu tiên."""
    return [os.environ.get("SSL_CERT_FILE", ""), "/etc/ssl/cert.pem",
            "/etc/ssl/certs/ca-certificates.crt"]


def make_ssl_context(log: Optional[Callable[[str], None]] = None,
                     base: Optional[ssl.SSLContext] = None,
                     ca_files: Optional[Sequence[str]] = None) -> ssl.SSLContext:
    """Ngữ cảnh SSL luôn có kho CA. Không bao giờ tắt xác minh chứng chỉ."""
    log = log or (lambda msg: None)
    ctx = base if base is not None else ssl.create_default_context()
    if ctx.get_ca_certs():
        return ctx
    for path in (default_ca_files() if ca_files is None else ca_files):
        if path and os.path.isfile(path):
            ctx.load_verify_locations(cafile=path)
            log(f"Python không có kho CA riêng; dùng {path}")
            return ctx
    return ctx


def _parse_body(raw: bytes):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw.decode("utf-8", "replace")[:500]}


class JsonHttp:
    """Gọi JSON qua HTTP(S) với Keep-Alive và chặn cứng theo đồng hồ treo tường."""

    def __init__(self, base_url: str, timeout: float = 2.0,
                 log: Optional[Callable[[str], None]] = None,
                 replay: Optional[Callable[[dict], None]] = None,
                 secrets: Optional[Callable[[], Sequence[str]]] = None,
                 ssl_context: Optional[ssl.SSLContext] = None):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.raw_log = log or (lambda msg: None)
        self.replay = replay or (lambda entry: None)
        self.secrets = secrets or (lambda: ())
        # Thread lock ensures at most one HTTP worker is in flight at any time,
        # while _conn_lock protects swapping/aborting persistent sockets.
        self._attempt_lock = threading.Lock()
        self._conn_lock = threading.Lock()
        self._idle_conn: Optional[http.client.HTTPConnection] = None
        self._active_conn: Optional[http.client.HTTPConnection] = None
        self._parsed = urllib.parse.urlsplit(self.base)
        if ssl_context is None and self.base.startswith("https://"):
            ssl_context = make_ssl_context(self.log)
        self.ssl_context = ssl_context

    def _close_conn_obj(self, conn: Optional[http.client.HTTPConnection],
                        shutdown_socket: bool = False) -> None:
        if conn is None:
            return
        if shutdown_socket:
            sock = getattr(conn, "sock", None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                try:
                    sock.close()
                except Exception:
                    pass
        try:
            conn.close()
        except Exception:
            pass

    def _close_conn(self, shutdown_active: bool = False) -> bool:
        """Đóng mọi kết nối idle/đang mở; trả True nếu có socket đang chạy bị ngắt."""
        with self._conn_lock:
            idle = self._idle_conn
            self._idle_conn = None
            active = self._active_conn
            self._active_conn = None
        self._close_conn_obj(idle, shutdown_socket=False)
        if active is not None:
            self._close_conn_obj(active, shutdown_socket=shutdown_active)
            return True
        return False

    def close(self) -> None:
        """Đóng kết nối Keep-Alive đang giữ."""
        self._close_conn(shutdown_active=True)

    def _open_conn(self, timeout: float) -> http.client.HTTPConnection:
        host = self._parsed.hostname or ""
        port = self._parsed.port
        if self._parsed.scheme == "https":
            return http.client.HTTPSConnection(
                host, port=port, timeout=timeout, context=self.ssl_context
            )
        return http.client.HTTPConnection(host, port=port, timeout=timeout)

    def scrub(self, text: str) -> str:
        """Thay mọi token trong chuỗi bằng <token> trước khi ghi ra ngoài."""
        for secret in self.secrets():
            if secret:
                text = text.replace(secret, "<token>")
        return text

    def log(self, msg: str) -> None:
        self.raw_log(self.scrub(msg))

    def call(self, method: str, path: str, params: Optional[dict] = None, body=None,
             headers: Optional[Dict[str, str]] = None,
             deadline: Optional[float] = None, timeout: Optional[float] = None) -> Response:
        """Một lời gọi, không bao giờ sống quá `timeout` hay quá `deadline`.

        `timeout` của socket chỉ áp cho MỖI LẦN ĐỌC: một server nhả body từng
        byte kéo được một request dài vô hạn mà không hề timeout (đo được 58 s
        với timeout 2 s). Nên lời gọi chạy trong luồng riêng và bị bỏ rơi khi
        hết giờ — thà mất một request còn hơn mất cả ngày. `deadline` là mốc
        time.monotonic(); `timeout` riêng của lời gọi thay cho timeout chung.
        """
        budget = self.timeout if timeout is None else timeout
        if deadline is not None:
            budget = min(budget, deadline - time.monotonic())
        if budget <= 0:
            self.log(f"bỏ qua {method} {path}: đã quá hạn của ngày")
            return Response(0)
        started = time.monotonic()
        attempts = 0
        last_error = None
        while True:
            remaining = budget - (time.monotonic() - started)
            if remaining <= 0:
                last_error = f"wall-clock timeout {budget:.1f}s"
                break
            if not self._attempt_lock.acquire(timeout=remaining):
                last_error = "previous HTTP attempt still in flight"
                break
            remaining = budget - (time.monotonic() - started)
            if remaining <= 0:
                self._attempt_lock.release()
                last_error = f"wall-clock timeout {budget:.1f}s"
                break
            attempt_budget = remaining
            if self.base.startswith("https://"):
                cap = 10.0 if budget > 5.0 else 4.5
                attempt_budget = min(attempt_budget, cap)
            done: List[Response] = []

            def run_attempt(budget_for_attempt=attempt_budget):
                try:
                    done.append(self._blocking(
                        method, path, params, body, headers, budget_for_attempt))
                finally:
                    self._attempt_lock.release()

            worker = threading.Thread(
                target=run_attempt,
                daemon=True,
            )
            try:
                worker.start()
            except Exception:
                self._attempt_lock.release()
                raise
            worker.join(attempt_budget)
            attempts += 1
            if done:
                response = done[0]
                if response.status != 0:
                    return response
                last_error = response.error or "network error"
            else:
                last_error = f"wall-clock timeout {attempt_budget:.1f}s"
                # Đóng socket thật đang treo để luồng worker thoát nhanh và nhả _attempt_lock.
                if self._close_conn(shutdown_active=True):
                    worker.join(min(0.02, max(0.0, budget - (time.monotonic() - started))))
            if attempts >= 3 or time.monotonic() - started >= budget - 0.05:
                break
            # Give the server/TLS stack a short chance to release the failed
            # connection before opening the next one.
            time.sleep(min(0.05, max(0.0, budget - (time.monotonic() - started))))
        self.log(f"lỗi mạng {method} {path}: {last_error}, bỏ cuộc gọi")
        self.replay({"t": time.time(), "method": method, "path": path,
                     "status": 0, "error": last_error})
        return Response(0, error=last_error)

    def _blocking(self, method, path, params, body, headers, timeout) -> Response:
        if self._parsed.scheme not in ("http", "https") or not self._parsed.hostname:
            self.log(f"URL không hợp lệ cho {method} {path}: {self.base!r}")
            return Response(0, error="invalid URL")
        req_path = self._parsed.path.rstrip("/") + path
        if not req_path.startswith("/"):
            req_path = "/" + req_path
        if params:
            req_path += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        all_headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Connection": "keep-alive",
        }
        if data is not None:
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        entry = {"t": time.time(), "method": method, "path": path}
        if params:
            entry["params"] = dict(params)
        deadline_t = time.monotonic() + max(0.05, timeout)

        for attempt in range(2):
            reused = False
            with self._conn_lock:
                conn = self._idle_conn
                self._idle_conn = None
            attempt_t = max(0.05, deadline_t - time.monotonic())
            if conn is not None:
                reused = True
                conn.timeout = attempt_t
                sock = getattr(conn, "sock", None)
                if sock is not None:
                    try:
                        sock.settimeout(attempt_t)
                    except OSError:
                        self._close_conn_obj(conn)
                        conn = self._open_conn(attempt_t)
                        reused = False
            else:
                conn = self._open_conn(attempt_t)

            with self._conn_lock:
                self._active_conn = conn
            try:
                conn.request(method, req_path, body=data, headers=all_headers)
                resp = conn.getresponse()
                status = resp.status
                raw = resp.read()
                hdrs = dict(resp.headers.items())
                keep = not getattr(resp, "will_close", True)
                if all_headers.get("Connection", "").lower() == "close":
                    keep = False
            except Exception as exc:
                with self._conn_lock:
                    was_active = self._active_conn is conn
                    if was_active:
                        self._active_conn = None
                self._close_conn_obj(conn)
                if (reused and attempt == 0 and was_active
                        and not isinstance(exc, (TimeoutError, socket.timeout))
                        and deadline_t - time.monotonic() > 0.1):
                    # Kết nối keep-alive cũ có thể đã bị server đóng; mở lại một kết nối mới ngay.
                    continue
                error = self.scrub(repr(exc))
                return Response(0, error=error)

            with self._conn_lock:
                was_active = self._active_conn is conn
                if was_active:
                    self._active_conn = None
                if keep and was_active and self._idle_conn is None:
                    self._idle_conn = conn
                    conn = None
            if conn is not None:
                self._close_conn_obj(conn)
            payload = _parse_body(raw)
            self.replay({**entry, "status": status, "response": payload})
            return Response(status, payload, hdrs)
        return Response(0, error="network error")
