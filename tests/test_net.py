"""Tầng HTTP chung: .env, JWT, SSL dự phòng, User-Agent, không lộ token."""

import base64
import json
import os
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from hexudon.client.net import Response, USER_AGENT, JsonHttp, jwt_claims, load_env, make_ssl_context


def fake_jwt(claims: dict) -> str:
    def part(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    return f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part(claims)}.chu-ky"


class EchoServer:
    """Trả lại User-Agent và đường dẫn; chặn Python-urllib như Cloudflare của server thật."""

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, code, body, content_type):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                ua = self.headers.get("User-Agent", "")
                if ua.startswith("Python-urllib"):
                    return self._reply(403, b"error code: 1010", "text/plain")
                if self.path.startswith("/slow"):
                    time.sleep(0.5)
                code = 500 if self.path.startswith("/boom") else 200
                body = json.dumps({"ua": ua, "path": self.path}).encode()
                self._reply(code, body, "application/json")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class EnvFileTest(unittest.TestCase):
    def test_reads_quotes_comments_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".env")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('# bình luận\nTOKEN=abc\n\nTEST_DAU_01="x.y.z"\n'
                         "export TEST_DAU_02='q'\nDONG_RAC\n")
            self.assertEqual(load_env(path),
                             {"TOKEN": "abc", "TEST_DAU_01": "x.y.z", "TEST_DAU_02": "q"})

    def test_missing_file_is_empty(self):
        self.assertEqual(load_env("/khong/co/file/nay.env"), {})


class JwtTest(unittest.TestCase):
    def test_reads_team_id_name_and_expiry(self):
        token = fake_jwt({"id": 78, "name": "DAU 2", "exp": 1790065363})
        self.assertEqual(jwt_claims(token), {"id": 78, "name": "DAU 2", "exp": 1790065363})

    def test_broken_token_gives_empty_claims(self):
        self.assertEqual(jwt_claims("khong-phai-jwt"), {})
        self.assertEqual(jwt_claims("a.@@@.c"), {})


class SslTest(unittest.TestCase):
    @unittest.skipUnless(os.path.isfile("/etc/ssl/cert.pem"), "máy không có /etc/ssl/cert.pem")
    def test_falls_back_to_the_system_store_when_python_has_none(self):
        empty = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.assertEqual(empty.get_ca_certs(), [])
        messages = []
        ctx = make_ssl_context(messages.append, base=empty,
                               ca_files=["/khong/co", "/etc/ssl/cert.pem"])
        self.assertGreater(len(ctx.get_ca_certs()), 0)
        self.assertTrue(any("/etc/ssl/cert.pem" in m for m in messages))

    def test_verification_is_never_disabled(self):
        ctx = make_ssl_context(base=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), ca_files=[])
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)


class JsonHttpTest(unittest.TestCase):
    def setUp(self):
        self.server = EchoServer()
        self.addCleanup(self.server.close)

    def test_requests_carry_our_user_agent_not_python_urllib(self):
        resp = JsonHttp(self.server.url).call("GET", "/x")
        self.assertEqual(resp.status, 200, "Cloudflare giả chặn nghĩa là UA vẫn là Python-urllib")
        self.assertEqual(resp.payload["ua"], USER_AGENT)

    def test_query_parameters_are_encoded(self):
        resp = JsonHttp(self.server.url).call("GET", "/api/game/state", params={"game_id": "q1:78"})
        self.assertEqual(resp.payload["path"], "/api/game/state?game_id=q1%3A78")

    def test_http_errors_come_back_with_status_and_body(self):
        resp = JsonHttp(self.server.url).call("GET", "/boom")
        self.assertEqual(resp.status, 500)
        self.assertEqual(resp.payload["path"], "/boom")

    def test_token_never_reaches_log_or_replay(self):
        secret = "SECRET-TOKEN-123"
        logs, entries = [], []
        http = JsonHttp(self.server.url, log=logs.append, replay=entries.append,
                        secrets=lambda: [secret])
        http.call("GET", "/boom", headers={"Authorization": "Bearer " + secret})
        JsonHttp("http://127.0.0.1:1", timeout=0.5, log=logs.append, replay=entries.append,
                 secrets=lambda: [secret]).call("GET", "/x", headers={"Authorization": secret})
        self.assertNotIn(secret, json.dumps(entries))
        self.assertNotIn(secret, " ".join(logs))
        self.assertEqual(http.scrub(f"lỗi {secret} ở đây"), "lỗi <token> ở đây")

    def test_a_per_call_timeout_overrides_the_default_but_not_the_deadline(self):
        http = JsonHttp(self.server.url, timeout=0.2)
        self.assertEqual(http.call("GET", "/slow").status, 0)
        self.assertEqual(http.call("GET", "/slow", timeout=2.0).status, 200)
        self.assertEqual(http.call("GET", "/slow", timeout=2.0, deadline=time.monotonic() + 0.2).status, 0)

    def test_unreachable_server_is_status_zero_not_an_exception(self):
        resp = JsonHttp("http://127.0.0.1:1", timeout=0.5).call("GET", "/x")
        self.assertEqual(resp.status, 0)

    def test_https_transient_network_error_retries_inside_request_budget(self):
        http = JsonHttp("https://example.invalid", timeout=1.0)
        calls = []

        def blocking(*args):
            calls.append(1)
            return (Response(0, error="URLError(TimeoutError('handshake'))")
                    if len(calls) == 1 else Response(200, {"ok": True}))

        with mock.patch.object(http, "_blocking", side_effect=blocking):
            response = http.call("GET", "/state")
        self.assertEqual(response.status, 200)
        self.assertEqual(len(calls), 2)

    def test_https_retry_still_respects_hard_deadline(self):
        http = JsonHttp("https://example.invalid", timeout=2.0)

        def blocking(*args):
            time.sleep(0.2)
            return Response(0, error="handshake")

        with mock.patch.object(http, "_blocking", side_effect=blocking):
            started = time.monotonic()
            response = http.call("GET", "/state", deadline=started + 0.1)
        self.assertEqual(response.status, 0)
        self.assertLess(time.monotonic() - started, 0.5)

    def test_https_post_match_budget_allows_long_replay_attempts(self):
        http = JsonHttp("https://example.invalid", timeout=30.0)
        budgets = []

        def blocking(*args):
            budgets.append(args[-1])
            return Response(200, {"ok": True})

        with mock.patch.object(http, "_blocking", side_effect=blocking):
            response = http.call("GET", "/api/game/replay", timeout=30.0)
        self.assertEqual(response.status, 200)
        self.assertEqual(budgets, [10.0])

    def test_timed_out_worker_does_not_spawn_overlapping_requests(self):
        http = JsonHttp("https://example.invalid", timeout=0.05)
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def blocking(*args):
            calls.append(1)
            if len(calls) == 1:
                entered.set()
                release.wait(1.0)
            return Response(200, {"ok": True})

        with mock.patch.object(http, "_blocking", side_effect=blocking):
            self.assertEqual(http.call("GET", "/state").status, 0)
            self.assertTrue(entered.is_set())
            # The first worker is still blocked. A second call must not create
            # another worker for the same HTTP client.
            self.assertEqual(http.call("GET", "/state").status, 0)
            self.assertEqual(len(calls), 1)
            release.set()
            response = http.call("GET", "/state", timeout=0.5)
        self.assertEqual(response.status, 200)
        self.assertEqual(len(calls), 2)

    def test_keep_alive_reuses_persistent_socket_and_recovers_on_close(self):
        client_ports = []

        class KeepAliveHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                client_ports.append(self.client_address[1])
                body = json.dumps({"port": self.client_address[1], "path": self.path}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                if self.path == "/close-after":
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), KeepAliveHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        http = JsonHttp(f"http://127.0.0.1:{srv.server_port}", timeout=1.0)
        self.addCleanup(http.close)

        r1 = http.call("GET", "/first")
        r2 = http.call("GET", "/close-after")
        r3 = http.call("GET", "/third")
        self.assertEqual(r1.status, 200)
        self.assertEqual(r2.status, 200)
        self.assertEqual(r3.status, 200)
        self.assertEqual(len(client_ports), 3)
        self.assertEqual(client_ports[0], client_ports[1], "Keep-Alive must reuse client TCP socket")
        self.assertNotEqual(client_ports[1], client_ports[2], "Must open a fresh socket after Connection: close")


if __name__ == "__main__":
    unittest.main()
