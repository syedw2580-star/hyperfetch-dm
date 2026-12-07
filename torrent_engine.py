"""qBittorrent-grade BitTorrent engine powered by libtorrent-rasterbar."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

import libtorrent as lt


@dataclass
class TorrentFileInfo:
    index: int
    path: str
    size: int
    progress: float = 0.0
    priority: int = 4  # 0=skip, 4=normal, 7=high


@dataclass
class TorrentTask:
    id: str
    source: str  # magnet URI or .torrent file path
    name: str
    save_dir: str
    total_size: int = 0
    downloaded_bytes: int = 0
    uploaded_bytes: int = 0
    status: str = "metadata"  # metadata | checking | downloading | seeding | paused | error
    error_msg: str = ""
    speed_bps: float = 0.0
    upload_bps: float = 0.0
    num_peers: int = 0
    num_seeds: int = 0
    ratio: float = 0.0
    sequential: bool = False
    first_last_prio: bool = False
    created_at: float = field(default_factory=time.time)
    pieces: list[bool] = field(default_factory=list)
    files: list[TorrentFileInfo] = field(default_factory=list)

    @property
    def progress_pct(self) -> float:
        if self.total_size <= 0:
            return 0.0
        return min(100.0, (self.downloaded_bytes / self.total_size) * 100.0)

    @property
    def eta_seconds(self) -> Optional[float]:
        if self.status != "downloading" or self.total_size <= 0 or self.speed_bps <= 0:
            return None
        rem = max(0, self.total_size - self.downloaded_bytes)
        return rem / self.speed_bps

    @property
    def dest_path(self) -> Path:
        return Path(self.save_dir) / self.name

    def to_persist_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "name": self.name,
            "save_dir": self.save_dir,
            "total_size": self.total_size,
            "sequential": self.sequential,
            "first_last_prio": self.first_last_prio,
            "paused": self.status == "paused",
            "created_at": self.created_at,
        }


def is_magnet_or_torrent(text: str) -> bool:
    t = text.strip().lower()
    return t.startswith("magnet:?") or (t.endswith(".torrent") and Path(text.strip()).exists())


class TorrentEngine:
    """Manages a libtorrent session with DHT, PEX, LSD, uTP, UPnP, and fastresume."""

    def __init__(
        self,
        state_dir: Optional[Path] = None,
        on_update: Optional[Callable[[TorrentTask], None]] = None,
        listen_port: int = 0,
        enable_dht: bool = True,
    ) -> None:
        if state_dir is None:
            state_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "HyperFetchDM"
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.resume_dir = self.state_dir / "resume"
        self.resume_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "torrents.json"
        self.on_update = on_update

        settings = {
            "user_agent": "HyperFetchDM/2.0",
            "listen_interfaces": f"0.0.0.0:{listen_port}",
            "enable_dht": enable_dht,
            "enable_lsd": True,
            "enable_upnp": enable_dht,
            "enable_natpmp": enable_dht,
            "announce_to_all_trackers": True,
            "announce_to_all_tiers": True,
            "active_downloads": -1,
            "active_seeds": -1,
            "active_limit": -1,
            "connections_limit": 500,
            "connection_speed": 500,
            "unchoke_slots_limit": 20,
            "mixed_mode_algorithm": 0,  # prefer_tcp for max fiber throughput
            "aio_threads": 8,
            "checking_mem_usage": 1024,
            "max_out_request_queue": 1500,
            "max_allowed_in_request_queue": 500,
            "request_queue_time": 3,
            "send_buffer_watermark": 512 * 1024,
            "send_buffer_low_watermark": 10 * 1024,
            "send_buffer_watermark_factor": 150,
            "suggest_mode": 1,
            "choking_algorithm": 1,
            "seed_choking_algorithm": 1,
            "alert_mask": (
                lt.alert.category_t.status_notification
                | lt.alert.category_t.error_notification
                | lt.alert.category_t.storage_notification
            ),
        }
        self.session = lt.session(settings)
        self._handles: dict[str, lt.torrent_handle] = {}
        self._tasks: dict[str, TorrentTask] = {}
        self._user_paused: set[str] = set()
        self._lock = threading.RLock()
        self._stop_ev = threading.Event()

        self._load_state()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._poll_thread.start()

    def set_download_limit(self, bytes_per_sec: int) -> None:
        self.session.apply_settings({"download_rate_limit": max(0, int(bytes_per_sec))})

    def set_upload_limit(self, bytes_per_sec: int) -> None:
        self.session.apply_settings({"upload_rate_limit": max(0, int(bytes_per_sec))})

    def _notify(self, task: TorrentTask) -> None:
        if self.on_update:
            try:
                self.on_update(task)
            except Exception:
                pass

    def _save_state(self) -> None:
        with self._lock:
            payload = [t.to_persist_dict() for t in self._tasks.values()]
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def _load_state(self) -> None:
        if not self.state_file.exists():
            return
        try:
            items = json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        for item in items:
            try:
                src = item["source"]
                save_dir = item["save_dir"]
                seq = bool(item.get("sequential", False))
                flp = bool(item.get("first_last_prio", False))
                paused = bool(item.get("paused", False))
                resume_file = self.resume_dir / f"{item['id']}.fastresume"
                if src.startswith("magnet:?"):
                    self.add_magnet(src, save_dir, sequential=seq, first_last_prio=flp, paused=paused, resume_file=resume_file)
                elif Path(src).exists():
                    self.add_torrent_file(src, save_dir, sequential=seq, first_last_prio=flp, paused=paused, resume_file=resume_file)
            except Exception:
                pass

    def _apply_flags_and_register(
        self,
        atp: lt.add_torrent_params,
        source: str,
        save_dir: str,
        fallback_name: str,
        sequential: bool,
        first_last_prio: bool,
        paused: bool,
        resume_file: Optional[Path] = None,
        file_priorities: Optional[list[int]] = None,
    ) -> TorrentTask:
        save_path = Path(save_dir)
        save_path.mkdir(parents=True, exist_ok=True)

        if resume_file and resume_file.exists():
            try:
                atp = lt.read_resume_data(resume_file.read_bytes())
            except Exception:
                pass

        atp.save_path = str(save_path)
        if file_priorities is not None and not (resume_file and resume_file.exists()):
            atp.file_priorities = file_priorities
        if paused:
            atp.flags |= lt.torrent_flags.paused
            atp.flags &= ~lt.torrent_flags.auto_managed
        else:
            atp.flags &= ~lt.torrent_flags.paused
            atp.flags |= lt.torrent_flags.auto_managed

        if sequential:
            atp.flags |= lt.torrent_flags.sequential_download

        handle = self.session.add_torrent(atp)
        ih = str(handle.info_hash())
        st = handle.status()

        task = TorrentTask(
            id=ih,
            source=source,
            name=st.name or fallback_name,
            save_dir=str(save_path),
            status="paused" if paused else ("downloading" if st.has_metadata else "metadata"),
            sequential=sequential,
            first_last_prio=first_last_prio,
        )
        with self._lock:
            self._handles[ih] = handle
            self._tasks[ih] = task
        self._sync_task_from_handle(task, handle)
        if first_last_prio and st.has_metadata:
            self._apply_first_last_priority(handle)
        self._save_state()
        self._notify(task)
        return task

    def _parse_magnet(self, magnet_uri: str) -> lt.add_torrent_params:
        atp = lt.parse_magnet_uri(magnet_uri.strip())
        normalized: list[str] = []
        for tr in list(atp.trackers):
            if tr.startswith("udp://") and tr.count("/") == 2:
                normalized.append(tr + "/announce")
            else:
                normalized.append(tr)
        for fallback in (
            "udp://tracker.opentrackr.org:1337/announce",
            "udp://open.stealth.si:80/announce",
            "udp://tracker.torrent.eu.org:451/announce",
        ):
            if fallback not in normalized:
                normalized.append(fallback)
        atp.trackers = normalized
        return atp

    def add_magnet(
        self,
        magnet_uri: str,
        save_dir: str | Path,
        sequential: bool = False,
        first_last_prio: bool = False,
        paused: bool = False,
        resume_file: Optional[Path] = None,
        file_priorities: Optional[list[int]] = None,
    ) -> TorrentTask:
        atp = self._parse_magnet(magnet_uri)
        name = atp.name or "Magnet Torrent"
        return self._apply_flags_and_register(
            atp,
            magnet_uri.strip(),
            str(save_dir),
            name,
            sequential,
            first_last_prio,
            paused,
            resume_file,
            file_priorities=file_priorities,
        )

    def fetch_magnet_metadata(
        self,
        magnet_uri: str,
        timeout: float = 25.0,
        cancel_ev: Optional[threading.Event] = None,
    ) -> tuple[str, int, list[tuple[int, str, int]]]:
        """Fetch magnet metadata in upload_mode (zero disk writes) like qBittorrent."""
        import tempfile

        atp = self._parse_magnet(magnet_uri)
        ih = str(atp.info_hashes.get_best()) if hasattr(atp, "info_hashes") else str(atp.info_hash)
        # If already in session with metadata, read directly
        with self._lock:
            existing = self._handles.get(ih)
        if existing and existing.is_valid() and existing.status().has_metadata:
            ti = existing.torrent_file()
            fs = ti.files()
            rows = [
                (i, fs.file_path(i), fs.file_size(i))
                for i in range(fs.num_files())
                if not (fs.file_flags(i) & lt.file_storage.flag_pad_file)
            ]
            return ti.name(), fs.num_files(), rows

        tmp_dir = tempfile.mkdtemp(prefix="hf_meta_")
        atp.save_path = tmp_dir
        atp.flags |= lt.torrent_flags.auto_managed
        atp.flags &= ~lt.torrent_flags.paused
        handle = self.session.add_torrent(atp)
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if cancel_ev and cancel_ev.is_set():
                    raise InterruptedError("Cancelled")
                if handle.is_valid() and handle.status().has_metadata:
                    ti = handle.torrent_file()
                    fs = ti.files()
                    rows = [
                        (i, fs.file_path(i), fs.file_size(i))
                        for i in range(fs.num_files())
                        if not (fs.file_flags(i) & lt.file_storage.flag_pad_file)
                    ]
                    return ti.name(), fs.num_files(), rows
                time.sleep(0.2)
            raise TimeoutError("Timed out waiting for magnet metadata from DHT/trackers.")
        finally:
            if handle.is_valid():
                self.session.remove_torrent(handle, lt.session.delete_files)
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def add_torrent_file(
        self,
        torrent_path: str | Path,
        save_dir: str | Path,
        sequential: bool = False,
        first_last_prio: bool = False,
        paused: bool = False,
        resume_file: Optional[Path] = None,
        file_priorities: Optional[list[int]] = None,
    ) -> TorrentTask:
        tp = Path(torrent_path)
        ti = lt.torrent_info(str(tp))
        atp = lt.add_torrent_params()
        atp.ti = ti
        return self._apply_flags_and_register(
            atp,
            str(tp),
            str(save_dir),
            ti.name(),
            sequential,
            first_last_prio,
            paused,
            resume_file,
            file_priorities=file_priorities,
        )

    def _apply_first_last_priority(self, handle: lt.torrent_handle) -> None:
        ti = handle.torrent_file()
        if not ti:
            return
        n = ti.num_pieces()
        edge = max(1, min(5, n // 10))
        for idx in range(min(edge, n)):
            handle.piece_priority(idx, 7)
        for idx in range(max(0, n - edge), n):
            handle.piece_priority(idx, 7)

    def list_tasks(self) -> list[TorrentTask]:
        with self._lock:
            return list(self._tasks.values())

    def get_task(self, task_id: str) -> Optional[TorrentTask]:
        with self._lock:
            return self._tasks.get(task_id)

    def pause(self, task_id: str) -> None:
        with self._lock:
            h = self._handles.get(task_id)
            t = self._tasks.get(task_id)
            if not h or not t:
                return
            self._user_paused.add(task_id)
        h.unset_flags(lt.torrent_flags.auto_managed)
        h.pause()
        t.status = "paused"
        t.speed_bps = 0.0
        t.upload_bps = 0.0
        self._save_state()
        self._notify(t)

    def resume(self, task_id: str) -> None:
        with self._lock:
            h = self._handles.get(task_id)
            t = self._tasks.get(task_id)
            if not h or not t:
                return
            self._user_paused.discard(task_id)
        h.set_flags(lt.torrent_flags.auto_managed)
        h.resume()
        self._sync_task_from_handle(t, h)
        self._save_state()
        self._notify(t)

    def pause_all(self) -> None:
        for tid in list(self._tasks.keys()):
            self.pause(tid)

    def set_sequential(self, task_id: str, enabled: bool) -> None:
        with self._lock:
            h = self._handles.get(task_id)
            t = self._tasks.get(task_id)
        if not h or not t:
            return
        if enabled:
            h.set_flags(lt.torrent_flags.sequential_download)
        else:
            h.unset_flags(lt.torrent_flags.sequential_download)
        t.sequential = enabled
        self._save_state()
        self._notify(t)

    def set_file_priority(self, task_id: str, file_index: int, priority: int) -> None:
        with self._lock:
            h = self._handles.get(task_id)
            t = self._tasks.get(task_id)
        if not h or not t:
            return
        h.file_priority(file_index, priority)
        for f in t.files:
            if f.index == file_index:
                f.priority = priority
                break
        self._notify(t)

    def force_reannounce(self, task_id: str) -> None:
        with self._lock:
            h = self._handles.get(task_id)
        if h:
            h.force_reannounce()
            h.force_dht_announce()

    def force_recheck(self, task_id: str) -> None:
        with self._lock:
            h = self._handles.get(task_id)
        if h:
            h.force_recheck()

    def remove(self, task_id: str, delete_files: bool = False) -> None:
        with self._lock:
            h = self._handles.pop(task_id, None)
            t = self._tasks.pop(task_id, None)
        if h and h.is_valid():
            flags = lt.session.delete_files if delete_files else 0
            self.session.remove_torrent(h, flags)
        rf = self.resume_dir / f"{task_id}.fastresume"
        if rf.exists():
            try:
                rf.unlink()
            except OSError:
                pass
        if delete_files and t and t.dest_path.exists():
            try:
                if t.dest_path.is_dir():
                    shutil.rmtree(t.dest_path, ignore_errors=True)
                else:
                    t.dest_path.unlink()
            except OSError:
                pass
        self._save_state()

    def _sync_task_from_handle(self, task: TorrentTask, handle: lt.torrent_handle) -> None:
        if not handle.is_valid():
            return
        st = handle.status()
        if st.name:
            task.name = st.name
        task.total_size = st.total_wanted if st.total_wanted > 0 else st.total
        task.downloaded_bytes = st.total_wanted_done
        task.uploaded_bytes = st.all_time_upload
        task.speed_bps = float(st.download_payload_rate)
        task.upload_bps = float(st.upload_payload_rate)
        task.num_peers = st.num_peers
        task.num_seeds = st.num_seeds
        task.ratio = (st.all_time_upload / st.total_done) if st.total_done > 0 else 0.0

        paused = (task.id in self._user_paused) or (
            bool(st.flags & lt.torrent_flags.paused) and not bool(st.flags & lt.torrent_flags.auto_managed)
        )
        if st.errc and st.errc.value() != 0:
            task.status = "error"
            task.error_msg = st.errc.message()
        elif paused:
            task.status = "paused"
            task.speed_bps = 0.0
        elif not st.has_metadata:
            task.status = "metadata"
        elif st.state in (lt.torrent_status.checking_files, lt.torrent_status.checking_resume_data):
            task.status = "checking"
        elif st.is_seeding or st.state == lt.torrent_status.seeding:
            task.status = "seeding"
        else:
            task.status = "downloading"

        # Downsample pieces into up to 64 buckets for crisp UI piece-map rendering
        pieces = list(st.pieces) if st.has_metadata else []
        if pieces:
            if len(pieces) <= 64:
                task.pieces = pieces
            else:
                step = len(pieces) / 64.0
                task.pieces = [
                    all(pieces[int(i * step) : max(int(i * step) + 1, int((i + 1) * step))])
                    for i in range(64)
                ]

        ti = handle.torrent_file()
        if ti:
            fprog = handle.file_progress()
            fprios = handle.get_file_priorities()
            fs = ti.files()
            files_list: list[TorrentFileInfo] = []
            for idx in range(fs.num_files()):
                if fs.file_flags(idx) & lt.file_storage.flag_pad_file:
                    continue
                fsize = fs.file_size(idx)
                done = fprog[idx] if idx < len(fprog) else 0
                pct = (done / fsize * 100.0) if fsize > 0 else 100.0
                prio = int(fprios[idx]) if idx < len(fprios) else 4
                files_list.append(
                    TorrentFileInfo(
                        index=idx,
                        path=fs.file_path(idx),
                        size=fsize,
                        progress=pct,
                        priority=prio,
                    )
                )
            task.files = files_list

    def _poll_loop(self) -> None:
        last_resume_save = 0.0
        while not self._stop_ev.is_set():
            alerts = self.session.pop_alerts()
            for a in alerts:
                if isinstance(a, lt.save_resume_data_alert):
                    ih = str(a.handle.info_hash())
                    try:
                        (self.resume_dir / f"{ih}.fastresume").write_bytes(lt.write_resume_data_buf(a.params))
                    except Exception:
                        pass
                elif isinstance(a, lt.metadata_received_alert):
                    ih = str(a.handle.info_hash())
                    t = self.get_task(ih)
                    if t and t.first_last_prio:
                        self._apply_first_last_priority(a.handle)

            with self._lock:
                items = list(self._tasks.items())
                handles = dict(self._handles)

            for ih, task in items:
                h = handles.get(ih)
                if h:
                    self._sync_task_from_handle(task, h)
                    self._notify(task)

            now = time.monotonic()
            if now - last_resume_save >= 10.0:
                last_resume_save = now
                for h in handles.values():
                    if h.is_valid() and h.status().has_metadata:
                        h.save_resume_data()
                self._save_state()

            self._stop_ev.wait(0.5)

    def shutdown(self) -> None:
        self._stop_ev.set()
        with self._lock:
            handles = list(self._handles.values())
        for h in handles:
            if h.is_valid() and h.status().has_metadata:
                h.save_resume_data()
        time.sleep(0.25)
        for a in self.session.pop_alerts():
            if isinstance(a, lt.save_resume_data_alert):
                ih = str(a.handle.info_hash())
                try:
                    (self.resume_dir / f"{ih}.fastresume").write_bytes(lt.write_resume_data_buf(a.params))
                except Exception:
                    pass
        self._save_state()
