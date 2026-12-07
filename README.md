# HyperFetch DM

A modern, high-speed Windows desktop download manager combining **IDM-style multi-segment HTTP/HLS acceleration** with **qBittorrent-grade BitTorrent** powered by `PyQt6`, `httpx`, `libtorrent`, and `FFmpeg`.

## Features

- **Multi-Segment HTTP/HTTPS Engine (`engine.py`)**
  - Up to **16 parallel connections** per file using HTTP `Range` requests.
  - **Dynamic Work-Stealing:** Idle workers split remaining byte ranges of slower active segments in half to keep all connections saturated.
  - **Pause & Resume:** Direct offset writes to `.hfpart` files with JSON state checkpointing, `ETag` mismatch guards, `206` verification, and final byte-size checks.
  - **Rate-Limit Resilience:** `Retry-After` backoff and graceful connection yielding on `HTTP 429` / `503`.
  - **Token-Bucket Speed Limiter & Queue:** Real-time bandwidth cap and configurable concurrent download limit.
  - **Batch URL Importer:** Supports multi-line URLs and numeric range patterns like `https://example.com/part[01-10].rar`.
  - **Checksum Verifier:** Auto-computes `SHA-256` on completion plus an interactive `MD5` / `SHA-256` comparison dialog.

- **HLS (`.m3u8`) Video Grabber (`hls.py`)**
  - Parses master and media `.m3u8` playlists, downloads `.ts`/fMP4 segments in parallel, and remuxes to `.mp4` using `ffmpeg -c copy` (zero re-encoding).

- **BitTorrent & Magnet Engine (`torrent_engine.py`)**
  - Powered by `libtorrent-rasterbar` with DHT, PEX, LSD, uTP/TCP, UPnP/NAT-PMP, and `.fastresume` persistence.
  - **qBittorrent-Style File Picker:** Fetches magnet metadata and `.torrent` file lists with checkboxes before downloading.
  - **Streaming & Control:** Sequential download, first/last piece priority, selective file priorities, live piece map visualizer, force reannounce/recheck.

- **Chrome / Edge Extension (`extension/` + `bridge.py`)**
  - Manifest V3 extension communicating over a localhost `127.0.0.1:45777` bridge to intercept browser downloads and sniff `.m3u8`/`.mp4`/`.mkv`/`.webm` streams.

- **Time-of-Day Scheduler (`gui.py`)**
  - Schedule queue start/pause times and post-completion actions (Exit, Sleep, or Shutdown).

## Project Structure

```text
hyperfetch-dm/
├── main.py              # Application entry point
├── gui.py               # PyQt6 desktop interface, dialogs, tray, and segment/piece visualizer
├── engine.py            # Multi-segment HTTP/HTTPS engine, work-stealing, limiter, and queue
├── hls.py               # M3U8 playlist parser and parallel FFmpeg remuxer
├── torrent_engine.py    # libtorrent session manager, magnet metadata fetcher, fastresume
├── bridge.py            # Localhost HTTP bridge for browser extension
├── make_icon.py         # Multi-resolution .ico generator
├── installer.iss        # Inno Setup Windows installer script
├── assets/              # Application icon (hyperfetch.ico)
├── extension/           # Chrome / Edge Manifest V3 extension
└── tests/               # Unit and integration tests
```

## Quick Start (From Source)

```powershell
pip install -r requirements.txt
python main.py
```

*(Note: `ffmpeg.exe` in `PATH` or next to the executable is required for `.m3u8` HLS muxing.)*

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## Building the Windows Executable & Installer

```powershell
pyinstaller --noconfirm --clean --windowed --name "HyperFetch DM" --icon "assets\hyperfetch.ico" --add-data "assets;assets" --add-data "extension;extension" --hidden-import libtorrent main.py
iscc installer.iss
```

## Browser Extension Setup

1. Open `chrome://extensions` or `edge://extensions`.
2. Enable **Developer mode**.
3. Click **Load unpacked** and select the `extension/` folder.

## License

MIT License — see [LICENSE](LICENSE).
