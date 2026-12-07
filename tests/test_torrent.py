import hashlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import libtorrent as lt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from torrent_engine import TorrentEngine  # noqa: E402


class TestTorrentEngine(unittest.TestCase):
    def test_local_torrent_seed_and_download_with_pause_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed_data_dir = root / "seed_data" / "bundle"
            seed_data_dir.mkdir(parents=True)
            f1 = seed_data_dir / "part1.bin"
            f2 = seed_data_dir / "part2.bin"
            d1 = os.urandom(300_000)
            d2 = os.urandom(200_000)
            f1.write_bytes(d1)
            f2.write_bytes(d2)
            sha1 = hashlib.sha256(d1).hexdigest()
            sha2 = hashlib.sha256(d2).hexdigest()

            # Create .torrent using libtorrent
            fs = lt.file_storage()
            lt.add_files(fs, str(seed_data_dir))
            ct = lt.create_torrent(fs, piece_size=32768)
            lt.set_piece_hashes(ct, str(seed_data_dir.parent))
            torrent_path = root / "bundle.torrent"
            torrent_path.write_bytes(lt.bencode(ct.generate()))

            seeder = TorrentEngine(state_dir=root / "seeder_state", listen_port=49111, enable_dht=False)
            leecher = TorrentEngine(state_dir=root / "leecher_state", listen_port=49112, enable_dht=False)
            try:
                seed_task = seeder.add_torrent_file(torrent_path, seed_data_dir.parent)
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline and seed_task.status != "seeding":
                    time.sleep(0.1)
                self.assertEqual(seed_task.status, "seeding")

                dl_dir = root / "downloads"
                leech_task = leecher.add_torrent_file(torrent_path, dl_dir, sequential=True, first_last_prio=True)
                self.assertTrue(leech_task.sequential)
                self.assertEqual(len(leech_task.files), 2)

                # Pause & resume check
                leecher.pause(leech_task.id)
                self.assertEqual(leech_task.status, "paused")
                leecher.resume(leech_task.id)

                # Connect directly to local seeder on loopback
                leech_handle = leecher._handles[leech_task.id]
                leech_handle.connect_peer(("127.0.0.1", 49111))

                deadline = time.monotonic() + 20.0
                while time.monotonic() < deadline and leech_task.status != "seeding":
                    time.sleep(0.1)

                self.assertEqual(leech_task.status, "seeding")
                self.assertEqual(hashlib.sha256((dl_dir / "bundle" / "part1.bin").read_bytes()).hexdigest(), sha1)
                self.assertEqual(hashlib.sha256((dl_dir / "bundle" / "part2.bin").read_bytes()).hexdigest(), sha2)

                # Verify file priority API
                leecher.set_file_priority(leech_task.id, 0, 0)
                self.assertEqual(leech_task.files[0].priority, 0)

                # Verify selective download at add time (skip file 0, download file 1)
                mag = lt.make_magnet_uri(lt.torrent_info(str(torrent_path)))
                name, raw_cnt, rows = seeder.fetch_magnet_metadata(mag, timeout=5.0)
                self.assertEqual(name, "bundle")
                self.assertEqual(len(rows), 2)

                prios = [4] * raw_cnt
                prios[rows[0][0]] = 0  # skip part1.bin
                dl_dir2 = root / "selective_dl"
                sel_task = leecher.add_torrent_file(torrent_path, dl_dir2, file_priorities=prios)
                self.assertEqual(sel_task.files[0].priority, 0)
                self.assertEqual(sel_task.files[1].priority, 4)
            finally:
                seeder.shutdown()
                leecher.shutdown()


if __name__ == "__main__":
    unittest.main()
