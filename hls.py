"""HLS (.m3u8) playlist parser and parallel segment downloader + FFmpeg remuxer."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import httpx

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass
class HlsVariant:
    url: str
    bandwidth: int
    resolution: str = ""


@dataclass
class HlsPlaylist:
    is_master: bool
    variants: list[HlsVariant]
    segments: list[str]
    init_segment: Optional[str] = None
    is_encrypted_drm: bool = False


def is_hls_url(url: str, content_type: str = "") -> bool:
    path = urllib.parse.urlparse(url).path.lower()
    ct = content_type.lower()
    return (
        path.endswith(".m3u8")
        or ".m3u8" in path
        or "mpegurl" in ct
    )


def find_ffmpeg() -> Optional[str]:
    exe_dir_ffmpeg = Path(sys.executable).resolve().parent / "ffmpeg.exe"
    if exe_dir_ffmpeg.exists():
        return str(exe_dir_ffmpeg)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp_ffmpeg = Path(meipass) / "ffmpeg.exe"
        if mp_ffmpeg.exists():
            return str(mp_ffmpeg)
    found = shutil.which("ffmpeg")
    if found:
        return found
    scoop_path = Path.home() / "scoop" / "shims" / "ffmpeg.exe"
    if scoop_path.exists():
        return str(scoop_path)
    return None


def parse_m3u8(text: str, base_url: str) -> HlsPlaylist:
    """Parse a master or media M3U8 playlist."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    variants: list[HlsVariant] = []
    segments: list[str] = []
    init_seg: Optional[str] = None
    is_master = False
    is_drm = False

    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#EXT-X-STREAM-INF:"):
            is_master = True
            bw_m = re.search(r"BANDWIDTH=(\d+)", ln)
            res_m = re.search(r"RESOLUTION=(\d+x\d+)", ln)
            bw = int(bw_m.group(1)) if bw_m else 0
            res = res_m.group(1) if res_m else ""
            if i + 1 < len(lines) and not lines[i + 1].startswith("#"):
                variants.append(
                    HlsVariant(
                        url=urllib.parse.urljoin(base_url, lines[i + 1]),
                        bandwidth=bw,
                        resolution=res,
                    )
                )
                i += 2
                continue
        elif ln.startswith("#EXT-X-KEY:"):
            if "SAMPLE-AES" in ln or "skd://" in ln:
                is_drm = True
        elif ln.startswith("#EXT-X-MAP:"):
            uri_m = re.search(r'URI="([^"]+)"', ln)
            if uri_m:
                init_seg = urllib.parse.urljoin(base_url, uri_m.group(1))
        elif not ln.startswith("#"):
            segments.append(urllib.parse.urljoin(base_url, ln))
        i += 1

    variants.sort(key=lambda v: v.bandwidth, reverse=True)
    return HlsPlaylist(
        is_master=is_master,
        variants=variants,
        segments=segments,
        init_segment=init_seg,
        is_encrypted_drm=is_drm,
    )


def fetch_hls_segments(
    url: str,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 15.0,
) -> tuple[list[str], Optional[str], str]:
    """Resolve an M3U8 URL (following master -> best variant) to (segments, init_seg, final_url)."""
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    with httpx.Client(follow_redirects=True, timeout=timeout, headers=req_headers) as client:
        r = client.get(url)
        r.raise_for_status()
        final_url = str(r.url)
        pl = parse_m3u8(r.text, final_url)

        if pl.is_master and pl.variants:
            best = pl.variants[0]
            r2 = client.get(best.url)
            r2.raise_for_status()
            final_url = str(r2.url)
            pl = parse_m3u8(r2.text, final_url)

        if pl.is_encrypted_drm:
            raise ValueError("DRM-encrypted HLS stream (SAMPLE-AES) is not supported.")
        if not pl.segments:
            raise ValueError("No media segments found in M3U8 playlist.")
        return pl.segments, pl.init_segment, final_url


def download_and_mux_hls(
    url: str,
    output_path: Path,
    num_connections: int = 8,
    headers: Optional[dict[str, str]] = None,
    limiter=None,
    pause_ev: Optional[threading.Event] = None,
    cancel_ev: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[int, int, int, float], None]] = None,
) -> Path:
    """Download HLS segments in parallel and remux to MP4 using FFmpeg (-c copy)."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise FileNotFoundError("ffmpeg.exe not found in PATH or scoop shims.")

    segments, init_seg, _ = fetch_hls_segments(url, headers=headers)
    total_segs = len(segments)
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.suffix.lower() not in (".mp4", ".mkv", ".ts"):
        output_path = output_path.with_suffix(".mp4")

    tmp_dir = Path(tempfile.mkdtemp(prefix="hf_hls_"))
    speed_window: deque[tuple[float, int]] = deque()
    speed_lock = threading.Lock()
    done_count = 0
    total_bytes = 0

    try:
        limits = httpx.Limits(max_connections=num_connections + 4, max_keepalive_connections=num_connections + 2)
        with httpx.Client(follow_redirects=True, timeout=30.0, headers=req_headers, limits=limits) as client:
            init_file: Optional[Path] = None
            if init_seg:
                r = client.get(init_seg)
                r.raise_for_status()
                init_file = tmp_dir / "init.mp4"
                init_file.write_bytes(r.content)

            seg_paths: list[Optional[Path]] = [None] * total_segs

            def fetch_one(idx: int, seg_url: str) -> None:
                nonlocal done_count, total_bytes
                if (pause_ev and pause_ev.is_set()) or (cancel_ev and cancel_ev.is_set()):
                    return
                for attempt in range(3):
                    try:
                        r = client.get(seg_url)
                        r.raise_for_status()
                        data = r.content
                        if limiter:
                            limiter.consume(len(data), pause_ev)
                        p = tmp_dir / f"seg_{idx:05d}.ts"
                        p.write_bytes(data)
                        seg_paths[idx] = p

                        now = time.monotonic()
                        with speed_lock:
                            done_count += 1
                            total_bytes += len(data)
                            speed_window.append((now, len(data)))
                            cutoff = now - 2.0
                            while speed_window and speed_window[0][0] < cutoff:
                                speed_window.popleft()
                            w_bytes = sum(b for _, b in speed_window)
                            elapsed = max(0.2, now - speed_window[0][0]) if speed_window else 1.0
                            bps = w_bytes / elapsed
                            if on_progress:
                                on_progress(done_count, total_segs, total_bytes, bps)
                        return
                    except Exception:
                        if attempt == 2:
                            raise
                        time.sleep(0.4 * (attempt + 1))

            with ThreadPoolExecutor(max_workers=max(1, min(num_connections, total_segs))) as pool:
                futs = [pool.submit(fetch_one, idx, su) for idx, su in enumerate(segments)]
                for fut in futs:
                    fut.result()

            if (pause_ev and pause_ev.is_set()) or (cancel_ev and cancel_ev.is_set()):
                raise InterruptedError("HLS download paused or cancelled")

        # Build concat input or binary-prepend init segment for fMP4
        if init_file and init_file.exists():
            combined = tmp_dir / "combined.mp4"
            with open(combined, "wb") as out_f:
                out_f.write(init_file.read_bytes())
                for sp in seg_paths:
                    if sp and sp.exists():
                        out_f.write(sp.read_bytes())
            cmd = [ffmpeg_bin, "-y", "-i", str(combined), "-c", "copy", "-movflags", "+faststart", str(output_path)]
        else:
            concat_txt = tmp_dir / "concat.txt"
            lines = [f"file '{sp.as_posix()}'" for sp in seg_paths if sp and sp.exists()]
            concat_txt.write_text("\n".join(lines), encoding="utf-8")
            cmd = [
                ffmpeg_bin,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_txt),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output_path),
            ]

        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode(errors="ignore")[-400:]
            raise RuntimeError(f"FFmpeg mux failed: {err}")
        return output_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
