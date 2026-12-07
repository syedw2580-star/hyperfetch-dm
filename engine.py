"""Powerhouse multi-segment HTTP/HTTPS download engine with dynamic work-stealing,
token-bucket speed limiting, queue scheduling, custom headers, and checksum verification.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.parse
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

import httpx

from hls import download_and_mux_hls, is_hls_url

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CHUNK_SIZE = 64 * 1024  # 64 KB
MIN_SEGMENT_SIZE = 128 * 1024  # 128 KB minimum initial/stolen segment
MIN_STEAL_SIZE = 256 * 1024  # 256 KB minimum remaining to split/steal
MAX_RETRIES = 4


@dataclass
class ProbeResult:
    """Metadata discovered by probing a download URL."""

    final_url: str
    filename: str
    total_size: int
    supports_range: bool
    etag: str = ""
    content_type: str = ""


@dataclass
class SegmentState:
    """Tracks byte-range progress for a single connection."""

    index: int
    start: int
    end: int  # inclusive; -1 for unknown-length single stream
    downloaded: int = 0
    status: str = "pending"  # pending | downloading | done | error

    @property
    def total(self) -> int:
        if self.end < self.start:
            return 0
        return self.end - self.start + 1

    @property
    def remaining(self) -> int:
        if self.end < self.start:
            return 0
        return max(0, self.total - self.downloaded)


@dataclass
class DownloadTask:
    """Represents a download job and its runtime state."""

    id: str
    url: str
    filename: str
    save_dir: str
    total_size: int = 0
    supports_range: bool = False
    num_connections: int = 8
    status: str = "queued"  # queued | downloading | paused | completed | error
    error_msg: str = ""
    etag: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    sha256: str = ""
    is_hls: bool = False
    created_at: float = field(default_factory=time.time)
    completed_at: float = 0.0
    segments: list[SegmentState] = field(default_factory=list)
    # Runtime-only fields
    speed_bps: float = 0.0
    active_connections: int = 0
    steal_count: int = 0

    @property
    def dest_path(self) -> Path:
        return Path(self.save_dir) / self.filename

    @property
    def part_path(self) -> Path:
        return Path(self.save_dir) / f"{self.filename}.hfpart"

    @property
    def downloaded_bytes(self) -> int:
        return sum(s.downloaded for s in self.segments)

    @property
    def progress_pct(self) -> float:
        if self.total_size <= 0:
            return 100.0 if self.status == "completed" else 0.0
        return min(100.0, (self.downloaded_bytes / self.total_size) * 100.0)

    @property
    def eta_seconds(self) -> Optional[float]:
        if self.total_size <= 0 or self.speed_bps <= 0:
            return None
        rem = max(0, self.total_size - self.downloaded_bytes)
        return rem / self.speed_bps

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("speed_bps", None)
        data.pop("active_connections", None)
        data.pop("steal_count", None)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> DownloadTask:
        segs = [SegmentState(**s) for s in data.get("segments", [])]
        filtered = {
            k: v
            for k, v in data.items()
            if k not in ("segments", "speed_bps", "active_connections", "steal_count")
        }
        task = cls(**filtered, segments=segs)
        if task.status == "downloading":
            task.status = "paused"
        return task


class TokenBucketLimiter:
    """Thread-safe token bucket bandwidth limiter (0 = unlimited)."""

    def __init__(self, bytes_per_sec: int = 0) -> None:
        self._rate = max(0, int(bytes_per_sec))
        self._tokens = float(self._rate)
        self._last = time.monotonic()
        self._lock = threading.Lock()

    @property
    def rate(self) -> int:
        return self._rate

    def set_rate(self, bytes_per_sec: int) -> None:
        with self._lock:
            self._rate = max(0, int(bytes_per_sec))
            self._tokens = float(self._rate)
            self._last = time.monotonic()

    def consume(self, num_bytes: int, stop_event: Optional[threading.Event] = None) -> None:
        if self._rate <= 0 or num_bytes <= 0:
            return
        while True:
            if stop_event and stop_event.is_set():
                return
            with self._lock:
                rate = self._rate
                if rate <= 0:
                    return
                now = time.monotonic()
                elapsed = now - self._last
                self._last = now
                self._tokens = min(float(rate), self._tokens + elapsed * rate)
                if self._tokens >= num_bytes:
                    self._tokens -= num_bytes
                    return
                needed = (num_bytes - self._tokens) / rate
            time.sleep(min(0.1, max(0.005, needed)))


def _sanitize_filename(name: str) -> str:
    name = os.path.basename(name.strip().strip('"').strip("'"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    return name or "download.bin"


def _filename_from_cd(cd: str) -> Optional[str]:
    if not cd:
        return None
    m = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')?([^;\r\n]+)", cd)
    if m:
        return _sanitize_filename(urllib.parse.unquote(m.group(1)))
    m = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', cd)
    if m:
        return _sanitize_filename(urllib.parse.unquote(m.group(1)))
    return None


def _filename_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path.rstrip("/"))
    base = os.path.basename(path)
    return _sanitize_filename(base) if base else "download.bin"


def _unique_filename(save_dir: Path, filename: str) -> str:
    candidate = save_dir / filename
    if not candidate.exists():
        return filename
    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while True:
        new_name = f"{stem} ({idx}){suffix}"
        if not (save_dir / new_name).exists():
            return new_name
        idx += 1


def expand_batch_pattern(text: str) -> list[str]:
    """Expand multi-line URLs and IDM-style numeric ranges like file[01-10].zip."""
    urls: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith(("http://", "https://")):
            continue
        m = re.search(r"\[(\d+)-(\d+)\]", line)
        if not m:
            urls.append(line)
            continue
        start_str, end_str = m.group(1), m.group(2)
        start_i, end_i = int(start_str), int(end_str)
        width = len(start_str) if start_str.startswith("0") else 0
        step = 1 if end_i >= start_i else -1
        count = 0
        for i in range(start_i, end_i + step, step):
            if count >= 500:
                break
            token = f"{i:0{width}d}" if width else str(i)
            urls.append(line[: m.start()] + token + line[m.end() :])
            count += 1
    return urls


def compute_file_hashes(path: Path) -> tuple[str, str]:
    """Compute (md5_hex, sha256_hex) of a file in streaming chunks."""
    md5 = hashlib.md5()
    sha = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            md5.update(chunk)
            sha.update(chunk)
    return md5.hexdigest(), sha.hexdigest()


def probe_url(
    url: str,
    custom_headers: Optional[dict[str, str]] = None,
    timeout: float = 15.0,
) -> ProbeResult:
    """Probe a URL to determine size, filename, and Range request support."""
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "*/*",
    }
    if custom_headers:
        headers.update(custom_headers)

    with httpx.Client(follow_redirects=True, timeout=timeout, headers=headers) as client:
        total_size = 0
        supports_range = False
        etag = ""
        content_type = ""
        cd = ""
        final_url = url

        for attempt in range(2):
            try:
                resp = client.head(url)
                final_url = str(resp.url)
                if resp.status_code in (429, 503):
                    ra = resp.headers.get("retry-after", "")
                    wait = min(5.0, float(ra)) if ra.isdigit() else 1.5 * (attempt + 1)
                    time.sleep(wait)
                    continue
                if resp.status_code < 400:
                    cl = resp.headers.get("content-length")
                    if cl and cl.isdigit():
                        total_size = int(cl)
                    ar = resp.headers.get("accept-ranges", "").lower()
                    supports_range = "bytes" in ar
                    etag = resp.headers.get("etag", "")
                    content_type = resp.headers.get("content-type", "")
                    cd = resp.headers.get("content-disposition", "")
                break
            except httpx.HTTPError:
                break

        if total_size == 0 or not supports_range:
            for attempt in range(2):
                try:
                    with client.stream("GET", final_url, headers={"Range": "bytes=0-0"}) as r:
                        final_url = str(r.url)
                        if r.status_code in (429, 503):
                            ra = r.headers.get("retry-after", "")
                            wait = min(5.0, float(ra)) if ra.isdigit() else 1.5 * (attempt + 1)
                            time.sleep(wait)
                            continue
                        if not cd:
                            cd = r.headers.get("content-disposition", "")
                        if not etag:
                            etag = r.headers.get("etag", "")
                        if not content_type:
                            content_type = r.headers.get("content-type", "")
                        if r.status_code == 206:
                            supports_range = True
                            cr = r.headers.get("content-range", "")
                            m = re.search(r"/(\d+)$", cr)
                            if m:
                                total_size = int(m.group(1))
                        elif r.status_code == 200:
                            cl = r.headers.get("content-length")
                            if cl and cl.isdigit():
                                total_size = int(cl)
                    break
                except httpx.HTTPError:
                    break

    filename = _filename_from_cd(cd) or _filename_from_url(final_url)
    return ProbeResult(
        final_url=final_url,
        filename=filename,
        total_size=total_size,
        supports_range=supports_range and total_size > 0,
        etag=etag,
        content_type=content_type,
    )


def build_segments(total_size: int, supports_range: bool, num_connections: int) -> list[SegmentState]:
    """Split a download into optimal byte-range segments."""
    if not supports_range or total_size <= 0:
        end = total_size - 1 if total_size > 0 else -1
        return [SegmentState(index=0, start=0, end=end)]

    max_segs = max(1, min(num_connections, total_size // MIN_SEGMENT_SIZE or 1))
    seg_size = total_size // max_segs
    segments: list[SegmentState] = []
    offset = 0
    for i in range(max_segs):
        end = total_size - 1 if i == max_segs - 1 else offset + seg_size - 1
        segments.append(SegmentState(index=i, start=offset, end=end))
        offset = end + 1
    return segments


class DownloadEngine:
    """Manages concurrent multi-segment downloads, work-stealing, queue, and speed limits."""

    def __init__(
        self,
        state_file: Optional[Path] = None,
        on_update: Optional[Callable[[DownloadTask], None]] = None,
        max_active_downloads: int = 3,
        speed_limit_bps: int = 0,
    ) -> None:
        if state_file is None:
            base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "HyperFetchDM"
            base.mkdir(parents=True, exist_ok=True)
            state_file = base / "downloads.json"
        self.state_file = Path(state_file)
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.on_update = on_update
        self.max_active_downloads = max(1, max_active_downloads)
        self.limiter = TokenBucketLimiter(speed_limit_bps)

        self._tasks: dict[str, DownloadTask] = {}
        self._pause_events: dict[str, threading.Event] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_clients: dict[str, httpx.Client] = {}
        self._lock = threading.RLock()
        self._load_state()

    def set_speed_limit(self, bytes_per_sec: int) -> None:
        self.limiter.set_rate(bytes_per_sec)

    def set_max_active(self, max_active: int) -> None:
        self.max_active_downloads = max(1, int(max_active))
        self._schedule_queue()

    def _notify(self, task: DownloadTask) -> None:
        if self.on_update:
            try:
                self.on_update(task)
            except Exception:
                pass

    def _load_state(self) -> None:
        if not self.state_file.exists():
            return
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            for item in raw:
                task = DownloadTask.from_dict(item)
                self._tasks[task.id] = task
        except Exception:
            pass

    def save_state(self) -> None:
        with self._lock:
            payload = [t.to_dict() for t in self._tasks.values()]
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def list_tasks(self) -> list[DownloadTask]:
        with self._lock:
            return list(self._tasks.values())

    def get_task(self, task_id: str) -> Optional[DownloadTask]:
        with self._lock:
            return self._tasks.get(task_id)

    def _active_count(self) -> int:
        with self._lock:
            return sum(1 for t in self._tasks.values() if t.status == "downloading")

    def _schedule_queue(self) -> None:
        to_start: list[str] = []
        with self._lock:
            active = self._active_count()
            if active >= self.max_active_downloads:
                return
            queued = sorted(
                (t for t in self._tasks.values() if t.status == "queued"),
                key=lambda t: t.created_at,
            )
            for t in queued[: self.max_active_downloads - active]:
                to_start.append(t.id)
        for tid in to_start:
            self.start_download(tid)

    def add_download(
        self,
        url: str,
        save_dir: str | Path,
        filename: Optional[str] = None,
        num_connections: int = 8,
        probe: Optional[ProbeResult] = None,
        custom_headers: Optional[dict[str, str]] = None,
        auto_start: bool = True,
    ) -> DownloadTask:
        save_path = Path(save_dir)
        save_path.mkdir(parents=True, exist_ok=True)

        if probe is None:
            probe = probe_url(url, custom_headers=custom_headers)

        chosen_name = _unique_filename(save_path, _sanitize_filename(filename or probe.filename))
        hls_mode = is_hls_url(probe.final_url, probe.content_type)
        if hls_mode and not chosen_name.lower().endswith((".mp4", ".mkv", ".ts")):
            chosen_name = _unique_filename(save_path, Path(chosen_name).stem + ".mp4")
        conns = max(1, min(16, num_connections))
        segments = (
            [SegmentState(index=0, start=0, end=-1)]
            if hls_mode
            else build_segments(probe.total_size, probe.supports_range, conns)
        )

        task = DownloadTask(
            id=uuid.uuid4().hex[:12],
            url=probe.final_url,
            filename=chosen_name,
            save_dir=str(save_path),
            total_size=probe.total_size,
            supports_range=probe.supports_range,
            num_connections=conns if hls_mode else len(segments),
            status="queued" if auto_start else "paused",
            etag=probe.etag,
            headers=dict(custom_headers or {}),
            is_hls=hls_mode,
            segments=segments,
        )
        with self._lock:
            self._tasks[task.id] = task
        self.save_state()
        self._notify(task)

        if auto_start:
            self._schedule_queue()
        return task

    def start_download(self, task_id: str, force: bool = False) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or task.status in ("downloading", "completed"):
                return
            if not force and self._active_count() >= self.max_active_downloads:
                task.status = "queued"
                self.save_state()
                self._notify(task)
                return
            pause_ev = threading.Event()
            cancel_ev = threading.Event()
            self._pause_events[task_id] = pause_ev
            self._cancel_events[task_id] = cancel_ev
            task.status = "downloading"
            task.error_msg = ""

        self.save_state()
        self._notify(task)

        t = threading.Thread(
            target=self._run_task,
            args=(task, pause_ev, cancel_ev),
            daemon=True,
        )
        t.start()

    def pause_download(self, task_id: str) -> None:
        client_to_close: Optional[httpx.Client] = None
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return
            if task.status == "queued":
                task.status = "paused"
                self.save_state()
                self._notify(task)
                return
            ev = self._pause_events.get(task_id)
            if ev:
                ev.set()
            if task.status == "downloading":
                task.status = "paused"
                task.speed_bps = 0.0
                task.active_connections = 0
            client_to_close = self._active_clients.pop(task_id, None)
        if client_to_close is not None:
            try:
                client_to_close.close()
            except Exception:
                pass
        self.save_state()
        self._notify(task)

    def pause_all(self) -> None:
        for tid in list(self._tasks.keys()):
            self.pause_download(tid)

    def remove_download(self, task_id: str, delete_files: bool = False) -> None:
        ev = self._cancel_events.get(task_id)
        if ev:
            ev.set()
        client_to_close = self._active_clients.pop(task_id, None)
        if client_to_close is not None:
            try:
                client_to_close.close()
            except Exception:
                pass
        with self._lock:
            task = self._tasks.pop(task_id, None)
        if task and delete_files:
            if task.part_path.exists():
                try:
                    task.part_path.unlink()
                except OSError:
                    pass
        self.save_state()
        self._schedule_queue()

    def _run_task(
        self,
        task: DownloadTask,
        pause_ev: threading.Event,
        cancel_ev: threading.Event,
    ) -> None:
        if task.is_hls:
            self._run_hls_task(task, pause_ev, cancel_ev)
            return
        file_lock = threading.Lock()
        seg_lock = threading.Lock()
        speed_window: deque[tuple[float, int]] = deque()
        speed_lock = threading.Lock()
        last_ui_notify = 0.0
        last_meta_save = 0.0
        errors: list[str] = []

        part = task.part_path
        mode = "r+b" if part.exists() else "wb"
        with open(part, mode) as f:
            if task.total_size > 0 and mode == "wb":
                f.truncate(task.total_size)

        def record_bytes(n: int) -> None:
            nonlocal last_ui_notify, last_meta_save
            now = time.monotonic()
            with speed_lock:
                speed_window.append((now, n))
                cutoff = now - 2.0
                while speed_window and speed_window[0][0] < cutoff:
                    speed_window.popleft()
                total_w = sum(b for _, b in speed_window)
                elapsed = max(0.2, now - speed_window[0][0]) if speed_window else 1.0
                task.speed_bps = total_w / elapsed

            if now - last_ui_notify >= 0.15:
                last_ui_notify = now
                self._notify(task)
            if now - last_meta_save >= 2.0:
                last_meta_save = now
                self.save_state()

        def acquire_next_segment() -> Optional[SegmentState]:
            """Pick a pending segment or dynamically steal half of the largest active one."""
            with seg_lock:
                for s in task.segments:
                    if s.status == "pending" and (s.total == 0 or s.downloaded < s.total):
                        s.status = "downloading"
                        return s

                if not task.supports_range or task.total_size <= 0:
                    return None

                # Dynamic work-stealing: find segment with largest remaining byte range
                best: Optional[SegmentState] = None
                best_rem = MIN_STEAL_SIZE
                for s in task.segments:
                    if s.status == "downloading" and s.remaining >= best_rem:
                        best = s
                        best_rem = s.remaining

                if best is None:
                    return None

                cur_pos = best.start + best.downloaded
                mid = cur_pos + (best.end - cur_pos) // 2
                if mid <= cur_pos or best.end - mid < MIN_SEGMENT_SIZE:
                    return None

                stolen = SegmentState(
                    index=len(task.segments),
                    start=mid + 1,
                    end=best.end,
                    downloaded=0,
                    status="downloading",
                )
                best.end = mid
                task.segments.append(stolen)
                task.steal_count += 1
                return stolen

        def worker_loop(shared_client: httpx.Client, worker_idx: int = 0) -> None:
            if worker_idx > 0:
                if pause_ev.wait(0.05 * worker_idx) or cancel_ev.is_set():
                    return
            while not pause_ev.is_set() and not cancel_ev.is_set():
                seg = acquire_next_segment()
                if seg is None:
                    return

                with self._lock:
                    task.active_connections += 1
                try:
                    for attempt in range(MAX_RETRIES):
                        if pause_ev.is_set() or cancel_ev.is_set():
                            with seg_lock:
                                seg.status = "pending"
                            return
                        try:
                            with seg_lock:
                                cur_start = seg.start + seg.downloaded
                                seg_end = seg.end
                            if task.supports_range and seg_end >= 0 and cur_start > seg_end:
                                with seg_lock:
                                    seg.status = "done"
                                break

                            headers = {"User-Agent": DEFAULT_USER_AGENT}
                            headers.update(task.headers)
                            if task.supports_range and seg_end >= cur_start:
                                headers["Range"] = f"bytes={cur_start}-{seg_end}"

                            with shared_client.stream("GET", task.url, headers=headers) as resp:
                                    if resp.status_code >= 400:
                                        raise httpx.HTTPStatusError(
                                            f"HTTP {resp.status_code}",
                                            request=resp.request,
                                            response=resp,
                                        )
                                    # Guard 1: Verify ETag hasn't changed since initial probe
                                    resp_etag = resp.headers.get("etag", "")
                                    if task.etag and resp_etag and resp_etag != task.etag:
                                        raise ValueError(
                                            f"Remote file changed (ETag mismatch: {task.etag} != {resp_etag})"
                                        )
                                    # Guard 2: Never write a 200 OK body at a non-zero offset
                                    if task.supports_range and resp.status_code == 200:
                                        if seg.index > 0 or cur_start > 0:
                                            raise ValueError(
                                                "Server ignored Range header (returned 200 instead of 206)"
                                            )
                                    if resp.status_code == 200 and cur_start > 0 and seg.index == 0:
                                        with seg_lock:
                                            seg.downloaded = 0
                                        cur_start = 0

                                    write_pos = cur_start
                                    for chunk in resp.iter_bytes(CHUNK_SIZE):
                                        if pause_ev.is_set() or cancel_ev.is_set():
                                            with seg_lock:
                                                seg.status = "pending"
                                            return
                                        if not chunk:
                                            continue

                                        # Respect dynamic end if another worker stole our tail!
                                        with seg_lock:
                                            if task.supports_range and seg.end >= 0:
                                                allowed = (seg.end + 1) - write_pos
                                                if allowed <= 0:
                                                    break
                                                if len(chunk) > allowed:
                                                    chunk = chunk[:allowed]

                                        self.limiter.consume(len(chunk), pause_ev)
                                        if pause_ev.is_set() or cancel_ev.is_set():
                                            with seg_lock:
                                                seg.status = "pending"
                                            return

                                        with file_lock:
                                            with open(part, "r+b") as pf:
                                                pf.seek(write_pos)
                                                pf.write(chunk)
                                        n = len(chunk)
                                        write_pos += n
                                        with seg_lock:
                                            seg.downloaded += n
                                            if not task.supports_range and task.total_size == 0:
                                                task.total_size = max(task.total_size, seg.downloaded)
                                        record_bytes(n)

                                        with seg_lock:
                                            if task.supports_range and seg.end >= 0 and write_pos > seg.end:
                                                break

                            with seg_lock:
                                seg.status = "done"
                            break
                        except Exception as exc:
                            status_code = getattr(getattr(exc, "response", None), "status_code", 0)
                            if status_code in (429, 503):
                                # If rate-limited and other workers are active, yield this segment back to pending
                                with self._lock:
                                    others_active = task.active_connections > 1
                                if attempt >= 1 and task.supports_range and others_active:
                                    with seg_lock:
                                        seg.status = "pending"
                                    return
                                ra = exc.response.headers.get("retry-after", "")
                                wait = min(8.0, float(ra)) if ra.isdigit() else 1.5 * (attempt + 1)
                                if attempt < MAX_RETRIES - 1:
                                    time.sleep(wait)
                                    continue
                            if attempt == MAX_RETRIES - 1:
                                with seg_lock:
                                    seg.status = "error"
                                errors.append(str(exc))
                                return
                            time.sleep(0.5 * (attempt + 1))
                finally:
                    with self._lock:
                        task.active_connections = max(0, task.active_connections - 1)

        num_workers = max(1, task.num_connections if task.supports_range else 1)
        limits = httpx.Limits(max_connections=num_workers + 4, max_keepalive_connections=num_workers + 2)
        with httpx.Client(follow_redirects=True, timeout=30.0, limits=limits) as shared_client:
            with self._lock:
                self._active_clients[task.id] = shared_client
            try:
                with ThreadPoolExecutor(max_workers=num_workers) as pool:
                    futs = [pool.submit(worker_loop, shared_client, idx) for idx in range(num_workers)]
                    for fut in futs:
                        fut.result()
            finally:
                with self._lock:
                    if self._active_clients.get(task.id) is shared_client:
                        self._active_clients.pop(task.id, None)

        if cancel_ev.is_set():
            self._schedule_queue()
            return
        if pause_ev.is_set():
            # Only finalize paused state if no newer Resume has replaced this pause_ev
            with self._lock:
                if self._pause_events.get(task.id) is pause_ev:
                    task.speed_bps = 0.0
                    task.active_connections = 0
                    task.status = "paused"
                    self.save_state()
                    self._notify(task)
            self._schedule_queue()
            return

        task.speed_bps = 0.0
        task.active_connections = 0
        if errors or any(s.status == "error" for s in task.segments):
            task.status = "error"
            task.error_msg = errors[0] if errors else "Segment download failed"
            self.save_state()
            self._notify(task)
            self._schedule_queue()
            return

        # Guard 3: Verify exact total downloaded size before finalizing
        if task.total_size > 0:
            actual_part_size = part.stat().st_size
            total_dl = sum(s.downloaded for s in task.segments)
            if total_dl != task.total_size or actual_part_size != task.total_size:
                task.status = "error"
                task.error_msg = (
                    f"Integrity check failed: expected {task.total_size} bytes, "
                    f"got {total_dl} downloaded / {actual_part_size} on disk"
                )
                self.save_state()
                self._notify(task)
                self._schedule_queue()
                return

        final_dest = task.dest_path
        if final_dest.exists():
            task.filename = _unique_filename(Path(task.save_dir), task.filename)
            final_dest = task.dest_path
        os.replace(part, final_dest)
        if task.total_size <= 0:
            task.total_size = final_dest.stat().st_size
        _, sha = compute_file_hashes(final_dest)
        task.sha256 = sha
        task.status = "completed"
        task.completed_at = time.time()
        self.save_state()
        self._notify(task)
        self._schedule_queue()

    def _run_hls_task(
        self,
        task: DownloadTask,
        pause_ev: threading.Event,
        cancel_ev: threading.Event,
    ) -> None:
        last_notify = 0.0

        def on_hls_progress(done_segs: int, total_segs: int, dl_bytes: int, bps: float) -> None:
            nonlocal last_notify
            task.speed_bps = bps
            task.active_connections = min(task.num_connections, max(1, total_segs - done_segs))
            task.total_size = max(1, total_segs)
            task.segments = [
                SegmentState(index=0, start=0, end=total_segs - 1, downloaded=done_segs, status="downloading")
            ]
            # Store actual bytes in error_msg? No, keep progress_pct accurate via segment count
            now = time.monotonic()
            if now - last_notify >= 0.15:
                last_notify = now
                self._notify(task)

        try:
            out_path = download_and_mux_hls(
                url=task.url,
                output_path=task.dest_path,
                num_connections=task.num_connections,
                headers=task.headers,
                limiter=self.limiter,
                pause_ev=pause_ev,
                cancel_ev=cancel_ev,
                on_progress=on_hls_progress,
            )
            task.speed_bps = 0.0
            task.active_connections = 0
            task.filename = out_path.name
            task.total_size = out_path.stat().st_size
            task.segments = [SegmentState(index=0, start=0, end=max(0, task.total_size - 1), downloaded=task.total_size, status="done")]
            _, sha = compute_file_hashes(out_path)
            task.sha256 = sha
            task.status = "completed"
            task.completed_at = time.time()
        except InterruptedError:
            task.speed_bps = 0.0
            task.active_connections = 0
            if cancel_ev.is_set():
                self._schedule_queue()
                return
            task.status = "paused"
        except Exception as exc:
            task.speed_bps = 0.0
            task.active_connections = 0
            task.status = "error"
            task.error_msg = str(exc)

        self.save_state()
        self._notify(task)
        self._schedule_queue()
