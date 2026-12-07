import hashlib
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import (  # noqa: E402
    DownloadEngine,
    compute_file_hashes,
    expand_batch_pattern,
    probe_url,
)


class RangeTestServer:
    """In-process HTTP server supporting Range, non-Range, slow, and asymmetric endpoints."""

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.range_requests: list[str] = []
        self.active_conns = 0
        self.lock = threading.Lock()
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_HEAD(self):  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Length", str(len(server_ref.payload)))
                if self.path != "/norange.bin":
                    self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Disposition", 'attachment; filename="test_payload.bin"')
                self.end_headers()

            def do_GET(self):  # noqa: N802
                rng = self.headers.get("Range")
                try:
                    if self.path != "/norange.bin" and rng:
                        m = re.match(r"bytes=(\d+)-(\d*)", rng)
                        if not m:
                            self.send_error(416)
                            return
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else len(server_ref.payload) - 1
                        end = min(end, len(server_ref.payload) - 1)
                        if self.path == "/ratelimit.bin" and end > 100:
                            with server_ref.lock:
                                if server_ref.active_conns >= 2:
                                    self.send_response(429)
                                    self.send_header("Retry-After", "1")
                                    self.end_headers()
                                    return
                                server_ref.active_conns += 1
                        try:
                            with server_ref.lock:
                                server_ref.range_requests.append(rng)
                            chunk = server_ref.payload[start : end + 1]
                            self.send_response(206)
                            self.send_header("Accept-Ranges", "bytes")
                            self.send_header("Content-Range", f"bytes {start}-{end}/{len(server_ref.payload)}")
                            self.send_header("Content-Length", str(len(chunk)))
                            self.end_headers()

                            slow_asym = self.path == "/asym.bin" and start == 0 and end > 100
                            if self.path in ("/slow.bin", "/ratelimit.bin") or slow_asym:
                                pos = 0
                                while pos < len(chunk):
                                    if slow_asym:
                                        time.sleep(0.08)
                                    step = min(32768, len(chunk) - pos)
                                    self.wfile.write(chunk[pos : pos + step])
                                    self.wfile.flush()
                                    pos += step
                                    if not slow_asym:
                                        time.sleep(0.02)
                            else:
                                self.wfile.write(chunk)
                        finally:
                            if self.path == "/ratelimit.bin" and end > 100:
                                with server_ref.lock:
                                    server_ref.active_conns = max(0, server_ref.active_conns - 1)
                    else:
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(server_ref.payload)))
                        self.end_headers()
                        self.wfile.write(server_ref.payload)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    pass

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass

        self.httpd = QuietServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()


class TestPowerhouseEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = os.urandom(2_500_000)
        cls.expected_sha = hashlib.sha256(cls.payload).hexdigest()

    def _wait_for(self, engine: DownloadEngine, task_id: str, target_statuses: tuple[str, ...], timeout: float = 20.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            t = engine.get_task(task_id)
            if t and t.status in target_statuses:
                return t
            time.sleep(0.05)
        self.fail(f"Task {task_id} did not reach {target_statuses} within {timeout}s")

    def test_multi_segment_parallel_download_and_sha256(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            url = f"http://127.0.0.1:{srv.port}/range.bin"
            probe = probe_url(url)
            self.assertTrue(probe.supports_range)
            self.assertEqual(probe.total_size, len(self.payload))

            engine = DownloadEngine(state_file=Path(tmp) / "state.json")
            task = engine.add_download(url, save_dir=tmp, num_connections=4, probe=probe)
            done = self._wait_for(engine, task.id, ("completed", "error"))
            self.assertEqual(done.status, "completed", done.error_msg)
            self.assertEqual(done.sha256, self.expected_sha)
            self.assertGreaterEqual(len(srv.range_requests), 4)

    def test_dynamic_work_stealing(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            url = f"http://127.0.0.1:{srv.port}/asym.bin"
            engine = DownloadEngine(state_file=Path(tmp) / "state.json")
            task = engine.add_download(url, save_dir=tmp, num_connections=4)
            done = self._wait_for(engine, task.id, ("completed", "error"), timeout=25.0)
            self.assertEqual(done.status, "completed", done.error_msg)
            self.assertGreaterEqual(done.steal_count, 1)
            self.assertEqual(done.sha256, self.expected_sha)

    def test_queue_concurrency_limit(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            engine = DownloadEngine(state_file=Path(tmp) / "state.json", max_active_downloads=1)
            t1 = engine.add_download(f"http://127.0.0.1:{srv.port}/slow.bin", save_dir=tmp, filename="a.bin", num_connections=2)
            t2 = engine.add_download(f"http://127.0.0.1:{srv.port}/range.bin", save_dir=tmp, filename="b.bin", num_connections=2)
            self.assertEqual(t2.status, "queued")

            d1 = self._wait_for(engine, t1.id, ("completed", "error"), timeout=25.0)
            d2 = self._wait_for(engine, t2.id, ("completed", "error"), timeout=25.0)
            self.assertEqual(d1.status, "completed")
            self.assertEqual(d2.status, "completed")
            self.assertEqual(d1.sha256, self.expected_sha)
            self.assertEqual(d2.sha256, self.expected_sha)

    def test_speed_limiter(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            # Cap at 1.5 MB/s on a 2.5 MB file -> should take >= 0.8s
            engine = DownloadEngine(state_file=Path(tmp) / "state.json", speed_limit_bps=1_500_000)
            t0 = time.monotonic()
            task = engine.add_download(f"http://127.0.0.1:{srv.port}/range.bin", save_dir=tmp, num_connections=4)
            done = self._wait_for(engine, task.id, ("completed", "error"), timeout=20.0)
            elapsed = time.monotonic() - t0
            self.assertEqual(done.status, "completed", done.error_msg)
            self.assertGreaterEqual(elapsed, 0.5)
            self.assertEqual(done.sha256, self.expected_sha)

    def test_single_stream_fallback_when_no_range(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            url = f"http://127.0.0.1:{srv.port}/norange.bin"
            engine = DownloadEngine(state_file=Path(tmp) / "state.json")
            task = engine.add_download(url, save_dir=tmp, num_connections=8)
            self.assertFalse(task.supports_range)
            done = self._wait_for(engine, task.id, ("completed", "error"))
            self.assertEqual(done.status, "completed", done.error_msg)
            _, sha = compute_file_hashes(done.dest_path)
            self.assertEqual(sha, self.expected_sha)

    def test_pause_and_resume_integrity(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            url = f"http://127.0.0.1:{srv.port}/slow.bin"
            engine = DownloadEngine(state_file=Path(tmp) / "state.json")
            task = engine.add_download(url, save_dir=tmp, num_connections=4)

            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline and task.downloaded_bytes < 100_000:
                time.sleep(0.05)
            engine.pause_download(task.id)
            paused = self._wait_for(engine, task.id, ("paused", "completed"))
            if paused.status == "paused":
                self.assertTrue(paused.part_path.exists())
                engine.start_download(task.id)

            done = self._wait_for(engine, task.id, ("completed", "error"), timeout=25.0)
            self.assertEqual(done.status, "completed", done.error_msg)
            self.assertEqual(done.sha256, self.expected_sha)

    def test_batch_pattern_expansion(self):
        urls = expand_batch_pattern("https://example.com/part[01-05].rar\nhttps://example.com/readme.txt")
        self.assertEqual(
            urls,
            [
                "https://example.com/part01.rar",
                "https://example.com/part02.rar",
                "https://example.com/part03.rar",
                "https://example.com/part04.rar",
                "https://example.com/part05.rar",
                "https://example.com/readme.txt",
            ],
        )


    def test_rate_limit_429_graceful_degradation(self):
        with RangeTestServer(self.payload) as srv, tempfile.TemporaryDirectory() as tmp:
            url = f"http://127.0.0.1:{srv.port}/ratelimit.bin"
            engine = DownloadEngine(state_file=Path(tmp) / "state.json")
            task = engine.add_download(url, save_dir=tmp, num_connections=4)
            done = self._wait_for(engine, task.id, ("completed", "error"), timeout=25.0)
            self.assertEqual(done.status, "completed", done.error_msg)
            self.assertEqual(done.sha256, self.expected_sha)


if __name__ == "__main__":
    unittest.main()
