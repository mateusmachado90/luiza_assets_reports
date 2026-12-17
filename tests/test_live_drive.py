"""Opt-in check against the real Drive folder. Skipped unless LUIZA_LIVE_TEST=1.

Reads every file in LUIZA_NOTES_DRIVE_URL. When LUIZA_NOTES_DIR also points to a
local copy, checks that both have the same contents, file by file. Output lists
only counts, never names, IDs or values, so it is safe to paste in issues.

  LUIZA_LIVE_TEST=1 uv run python -m unittest tests.test_live_drive
"""

import hashlib
import os
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from note_drive import read_drive
from note_files import read_folder


def contents(files):
    """Count each file's content checksum, and the paths that have each one."""
    digests, paths = Counter(), {}
    for file in files:
        if file.readable:
            digest = hashlib.sha256(file.read()).hexdigest()
            digests[digest] += 1
            paths.setdefault(digest, set()).add(file.name)
    return digests, paths


@unittest.skipUnless(os.environ.get("LUIZA_LIVE_TEST") == "1", "set LUIZA_LIVE_TEST=1")
class LiveDriveTest(unittest.TestCase):
    def test_drive_matches_the_local_copy(self):
        drive_files = read_drive(os.environ["LUIZA_NOTES_DRIVE_URL"])
        drive, drive_paths = contents(drive_files)
        unreadable = sum(not file.readable for file in drive_files)
        print(f"\nDrive: {len(drive_files)} files, {unreadable} shortcuts or Google files.")
        self.assertTrue(drive, "no readable files in the Drive folder")
        if not os.environ.get("LUIZA_NOTES_DIR"):
            self.skipTest("Drive read. Set LUIZA_NOTES_DIR to compare with a local copy.")

        local, local_paths = contents(read_folder(os.environ["LUIZA_NOTES_DIR"]))
        moved = sum(drive_paths[d] != local_paths[d] for d in drive.keys() & local.keys())
        print(
            f"Local: {sum(local.values())} files. Contents only in Drive: "
            f"{sum((drive - local).values())}, only in the local copy: "
            f"{sum((local - drive).values())}, same content at another path: {moved}."
        )
        self.assertEqual(drive, local, "Drive and the local copy hold different files")


if __name__ == "__main__":
    unittest.main()
