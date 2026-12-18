"""List the trading note files of a local folder, read-only.

The parsers only see NoteFile objects, so another source, such as Google Drive
(sources/drive.py), can replace read_folder without changing them.
"""

import os
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

# Files that operating systems and sync clients create next to the real ones.
NOISE_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
NOISE_SUFFIX = ":zone.identifier"


class NotesError(Exception):
    """The notes could not be checked. Messages never contain names or values."""


@dataclass(frozen=True)
class NoteFile:
    name: str  # Path inside the notes folder. Only the local detailed report shows it.
    read: Callable[[], bytes]
    readable: bool = True  # False for files with no content to read, like Drive shortcuts.


def is_noise(name):
    return name.lower() in NOISE_NAMES or name.lower().endswith(NOISE_SUFFIX)


@contextmanager
def prefetched(files, skip=lambda name: False, workers=8):
    """Start reading the files in parallel, for slow sources like Drive.

    Yields the files in the same order. Each read waits for its own download and
    raises its own error. Skipped files are not read.
    """
    pool = ThreadPoolExecutor(workers)
    try:
        yield [
            replace(file, read=pool.submit(file.read).result)
            if file.readable and not skip(file.name) else file
            for file in files
        ]
    finally:
        pool.shutdown(cancel_futures=True)  # After an error, don't download the rest.


def read_folder(folder):
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise NotesError("LUIZA_NOTES_DIR is not a folder.")

    def unreadable(error):
        # An unreadable subfolder must not look like missing notes.
        raise NotesError("A subfolder of the notes folder could not be read.") from None

    files = []
    for directory, subfolders, names in os.walk(root, onerror=unreadable):
        if any(Path(directory, name).is_symlink() for name in subfolders):
            raise NotesError("The notes folder contains a linked subfolder, which is not followed.")
        for name in names:
            if is_noise(name):
                continue
            path = Path(directory, name)
            relative = unicodedata.normalize("NFC", path.relative_to(root).as_posix())
            files.append(NoteFile(relative, path.read_bytes))
    return sorted(files, key=lambda file: file.name)
