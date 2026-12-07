import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bridge import BridgeServer  # noqa: E402
from engine import DownloadEngine  # noqa: E402
from hls import find_ffmpeg, is_hls_url, parse_m3u8  # noqa: E402


class TestPowerUpdates(unittest.TestCase):
    def test_extension_manifest_valid(self):
        manifest_path = Path(__file__).resolve().parent.parent / "extension" / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["manifest_version"], 3)
        self.assertIn("downloads", data["permissions"])
        self.assertIn("webRequest", data["permissions"])

    def test_bridge_server_health_and_download(self):
        received: list[dict] = []
        srv = BridgeServer(on_download=received.append, port=0)
        port = srv.start()
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=5.0)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])

            bad = httpx.post(
                f"http://127.0.0.1:{port}/download",
                json={"url": "ftp://invalid.local/file.zip"},
                timeout=5.0,
            )
            self.assertEqual(bad.status_code, 400)

            ok = httpx.post(
                f"http://127.0.0.1:{port}/download",
                json={"url": "https://example.com/video.mp4", "referer": "https://example.com"},
                timeout=5.0,
            )
            self.assertEqual(ok.status_code, 202)
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["url"], "https://example.com/video.mp4")
        finally:
            srv.stop()

    def test_m3u8_master_and_media_parser(self):
        master = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
low/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2400000,RESOLUTION=1920x1080
high/index.m3u8
"""
        pl = parse_m3u8(master, "https://cdn.example.com/vod/master.m3u8")
        self.assertTrue(pl.is_master)
        self.assertEqual(pl.variants[0].resolution, "1920x1080")
        self.assertEqual(pl.variants[0].url, "https://cdn.example.com/vod/high/index.m3u8")
        self.assertTrue(is_hls_url("https://cdn.example.com/vod/master.m3u8"))

    def test_hls_end_to_end_download_and_ffmpeg_mux(self):
        ffmpeg_bin = find_ffmpeg()
        self.assertIsNotNone(ffmpeg_bin, "ffmpeg.exe must be installed")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Generate a tiny valid 1-second MPEG-TS clip with ffmpeg
            ts_file = tmp_path / "sample.ts"
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=160x120:d=0.5",
                    "-c:v",
                    "mpeg2video",
                    "-f",
                    "mpegts",
                    str(ts_file),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="ignore"))
            ts_bytes = ts_file.read_bytes()

            playlist_txt = (
                "#EXTM3U\n"
                "#EXT-X-VERSION:3\n"
                "#EXT-X-TARGETDURATION:1\n"
                "#EXTINF:0.5,\n"
                "seg0.ts\n"
                "#EXTINF:0.5,\n"
                "seg1.ts\n"
                "#EXT-X-ENDLIST\n"
            ).encode("utf-8")

            class HlsHandler(BaseHTTPRequestHandler):
                def log_message(self, fmt, *args):
                    pass

                def do_HEAD(self):  # noqa: N802
                    self.send_response(200)
                    if self.path.endswith(".m3u8"):
                        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                        self.send_header("Content-Length", str(len(playlist_txt)))
                    else:
                        self.send_header("Content-Length", str(len(ts_bytes)))
                    self.end_headers()

                def do_GET(self):  # noqa: N802
                    self.send_response(200)
                    if self.path.endswith(".m3u8"):
                        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                        self.send_header("Content-Length", str(len(playlist_txt)))
                        self.end_headers()
                        self.wfile.write(playlist_txt)
                    else:
                        self.send_header("Content-Length", str(len(ts_bytes)))
                        self.end_headers()
                        self.wfile.write(ts_bytes)

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), HlsHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                out_dir = tmp_path / "out"
                engine = DownloadEngine(state_file=tmp_path / "state.json")
                task = engine.add_download(
                    f"http://127.0.0.1:{port}/video.m3u8",
                    save_dir=out_dir,
                    num_connections=2,
                )
                self.assertTrue(task.is_hls)

                deadline = time.monotonic() + 20.0
                while time.monotonic() < deadline and task.status not in ("completed", "error"):
                    time.sleep(0.05)

                self.assertEqual(task.status, "completed", task.error_msg)
                self.assertTrue(task.dest_path.exists())
                self.assertTrue(task.dest_path.name.endswith(".mp4"))
                self.assertGreater(task.dest_path.stat().st_size, 1000)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
