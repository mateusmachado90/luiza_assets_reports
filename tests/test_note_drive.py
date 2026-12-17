"""Offline tests of the Google Drive notes source, with a fake API and synthetic files."""

import hashlib
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from google.auth.exceptions import DefaultCredentialsError, RefreshError

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1] / "scripts")]

import note_drive
import notes_fixtures as fake
from note_drive import API, FOLDER, parse_folder_url, read_drive
from note_files import NoteFile, NotesError, prefetched
from note_parsers import scan_files

ROOT = "synthetic-root-folder-0001"
URL = f"https://drive.google.com/drive/folders/{ROOT}?usp=sharing"
PDF = fake.make_pdf(fake.equity())


class FakeResponse:
    def __init__(self, status_code, body=None, content=b""):
        self.status_code, self.body, self.content = status_code, body, content

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


class FakeDrive:
    """A tiny Drive: folders map to children, and files to their content.

    failures maps a call number to a response or exception that replaces it.
    """

    def __init__(self, tree, page_size=2, failures=None):
        self.tree, self.page_size, self.failures, self.calls = tree, page_size, failures or {}, []
        self.items, self.parents = {}, {}
        for parent, children in tree.items():
            for item in children:
                self.items[item["id"]] = item
                self.parents.setdefault(item["id"], []).append(parent)
        self.items[ROOT] = {"id": ROOT, "mimeType": FOLDER}

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        if (failure := self.failures.get(len(self.calls))) is not None:
            if isinstance(failure, Exception):
                raise failure
            return failure
        if url == API:  # A listing.
            children = {}  # Like Drive, an item in two listed folders comes once.
            for parent in re.findall(r"'([^']+)' in parents", params["q"]):
                children.update((item["id"], item) for item in self.tree.get(parent, []))
            children = list(children.values())
            start = int(params.get("pageToken", 0))
            page = {"files": [
                {**meta(item), "parents": self.parents[item["id"]]}
                for item in children[start:start + self.page_size]
            ]}
            if start + self.page_size < len(children):
                page["nextPageToken"] = str(start + self.page_size)
            return FakeResponse(200, page)
        item = self.items.get(url.removeprefix(f"{API}/"))
        if item is None:
            return FakeResponse(404, {"error": {"errors": [{"reason": "notFound"}]}})
        if params.get("alt") == "media":
            return FakeResponse(200, content=item["content"])
        return FakeResponse(200, {"mimeType": item["mimeType"], "trashed": False})


def meta(item):
    """What the listing returns for an item: no content, and checksums for binary files."""
    result = {key: value for key, value in item.items() if key != "content"}
    if "content" in item and "md5Checksum" not in item:
        result["md5Checksum"] = hashlib.md5(item["content"]).hexdigest()
        result["size"] = str(len(item["content"]))
    return result


def file(file_id, name, content=PDF, **extra):
    return {"id": file_id, "name": name, "mimeType": "application/pdf", "content": content, **extra}


def folder(folder_id, name):
    return {"id": folder_id, "name": name, "mimeType": FOLDER}


TREE = {
    ROOT: [
        file("file-id-000001", "b.pdf"),
        folder("folder-id-0002", "2029"),
        file("file-id-000003", "desktop.ini", b"noise"),
        {"id": "short-id-0004", "name": "link.pdf", "mimeType": "application/vnd.google-apps.shortcut"},
        {"id": "gdoc-id-00005", "name": "notes", "mimeType": "application/vnd.google-apps.document"},
    ],
    "folder-id-0002": [file("file-id-000006", "a.pdf"), folder("folder-id-0007", "deep")],
    "folder-id-0007": [file("file-id-000008", "c.pdf")],
}


class FolderUrlTest(unittest.TestCase):
    def test_link_formats(self):
        for url in (URL, f"https://drive.google.com/drive/u/0/folders/{ROOT}",
                    f"https://drive.google.com/open?id={ROOT}", ROOT, f" {ROOT}\n"):  # fmt: skip
            with self.subTest(url=url):
                self.assertEqual(parse_folder_url(url), ROOT)

    def test_rejects_other_links(self):
        for url in ("https://example.com/", "", "short", f"'{ROOT}' or true"):
            with self.subTest(url=url), self.assertRaises(NotesError):
                parse_folder_url(url)


class ReadDriveTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(note_drive, "RETRY_DELAYS", (0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_lists_the_whole_tree_with_paths(self):
        files = read_drive(URL, FakeDrive(TREE))
        names = [f.name for f in files]
        self.assertEqual(names, ["2029/a.pdf", "2029/deep/c.pdf", "b.pdf", "link.pdf", "notes"])
        self.assertEqual({f.name for f in files if not f.readable}, {"link.pdf", "notes"})

    def test_follows_pagination(self):
        tree = {ROOT: [file(f"file-id-{n:06}", f"{n}.pdf") for n in range(7)]}
        session = FakeDrive(tree, page_size=3)
        self.assertEqual(len(read_drive(URL, session)), 7)
        tokens = [params.get("pageToken") for url, params in session.calls if url == API]
        self.assertEqual(tokens, [None, "3", "6"])

    def test_requests_only_what_is_needed(self):
        session = FakeDrive(TREE)
        read_drive(URL, session)
        for url, params in session.calls:
            self.assertEqual(params["supportsAllDrives"], "true")
            if url == API:
                self.assertIn("trashed = false", params["q"])
        self.assertEqual(note_drive.SCOPES, ["https://www.googleapis.com/auth/drive.readonly"])

    def test_lists_many_folders_per_call(self):
        tree = {ROOT: [folder(f"folder-id-{n:04}", f"f{n}") for n in range(40)]}
        tree.update({f"folder-id-{n:04}": [file(f"file-id-{n:06}", "a.pdf")] for n in range(40)})
        session = FakeDrive(tree, page_size=1000)
        self.assertEqual(len(read_drive(URL, session)), 40)
        self.assertEqual(sum(url == API for url, _ in session.calls), 3)  # The root, then 30 + 10.

    def test_downloads_only_on_read(self):
        session = FakeDrive(TREE)
        files = read_drive(URL, session)
        self.assertFalse(any(params.get("alt") == "media" for _, params in session.calls))
        self.assertEqual(files[0].read(), PDF)

    def test_scan_gives_the_same_result_as_a_local_folder(self):
        scan = scan_files(read_drive(URL, FakeDrive(TREE)))
        self.assertEqual((scan.pdfs, len(scan.duplicates), scan.problems), (3, 2, []))
        self.assertEqual(scan.not_read, ["link.pdf", "notes"])

    def test_same_name_in_one_folder_keeps_both(self):
        other = fake.make_pdf(fake.equity(note_id="1002"))
        tree = {ROOT: [file("file-id-000001", "x.pdf"), file("file-id-000002", "x.pdf", other)]}
        names = [f.name for f in read_drive(URL, FakeDrive(tree))]
        self.assertEqual(names, ["x [file-id-000001].pdf", "x [file-id-000002].pdf"])

    def test_a_folder_in_two_places_is_read_once(self):
        tree = {**TREE, "folder-id-0007": [file("file-id-000008", "c.pdf"), folder("folder-id-0002", "loop")]}
        self.assertEqual(len(read_drive(URL, FakeDrive(tree))), 5)

    def test_incomplete_download_fails(self):
        tree = {ROOT: [file("file-id-000001", "a.pdf", md5Checksum="0" * 32, size=str(len(PDF)))]}
        [note] = read_drive(URL, FakeDrive(tree))
        with self.assertRaisesRegex(NotesError, "incomplete"):
            note.read()

    def test_incomplete_listing_fails(self):
        failures = {2: FakeResponse(200, {"files": [], "incompleteSearch": True})}
        with self.assertRaisesRegex(NotesError, "incomplete"):
            read_drive(URL, FakeDrive(TREE, failures=failures))

    def test_a_file_link_is_rejected(self):
        tree = {ROOT: []}
        session = FakeDrive(tree)
        session.items[ROOT] = file(ROOT, "a.pdf")
        with self.assertRaisesRegex(NotesError, "not a folder"):
            read_drive(URL, session)

    def test_transient_errors_are_retried(self):
        failures = {1: FakeResponse(503), 3: FakeResponse(403, {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}})}
        self.assertEqual(len(read_drive(URL, FakeDrive(TREE, failures=failures))), 5)

    def test_failures_have_helpful_messages_without_private_details(self):
        disabled = {"error": {"errors": [{"reason": "accessNotConfigured"}], "message": ROOT}}
        forbidden = {"error": {"errors": [{"reason": "forbidden"}]}}
        cases = [
            ("not enabled", FakeResponse(403, disabled)),
            ("Share the folder", FakeResponse(404)),
            ("Share the folder", FakeResponse(403, forbidden)),
            ("HTTP 400", FakeResponse(400)),
            ("Could not log in", RefreshError(f"bad key for {URL}")),
            ("Could not reach", requests.ConnectionError(URL)),
        ]
        for message, failure in cases:
            # Every call fails, so retries can't hide the error.
            session = FakeDrive(TREE, failures=dict.fromkeys(range(1, 10), failure))
            with self.subTest(message=message), self.assertRaisesRegex(NotesError, message) as caught:
                read_drive(URL, session)
            self.assertNotIn(ROOT, str(caught.exception))

    def test_a_download_failure_fails_the_run(self):
        [note, *_] = read_drive(URL, session := FakeDrive(TREE))
        session.failures = dict.fromkeys(range(1, 99), FakeResponse(404))
        with self.assertRaises(NotesError):
            scan_files([note])

    def test_missing_credentials(self):
        with (
            patch.object(note_drive.google.auth, "default", side_effect=DefaultCredentialsError()),
            self.assertRaisesRegex(NotesError, "GOOGLE_APPLICATION_CREDENTIALS"),
        ):
            read_drive(URL)


class PrefetchTest(unittest.TestCase):
    def test_keeps_order_skips_and_errors(self):
        reads = []

        def reader(name):
            def read():
                reads.append(name)
                if name == "bad":
                    raise NotesError("incomplete")
                return name.encode()
            return read

        files = [NoteFile(name, reader(name)) for name in ("a", "skipped", "bad", "b")]
        files.append(NoteFile("shortcut", reader("shortcut"), readable=False))
        with prefetched(files, lambda name: name == "skipped") as ready:
            self.assertEqual([f.name for f in ready], ["a", "skipped", "bad", "b", "shortcut"])
            self.assertEqual((ready[0].read(), ready[3].read()), (b"a", b"b"))
            with self.assertRaisesRegex(NotesError, "incomplete"):
                ready[2].read()
        self.assertEqual(sorted(reads), ["a", "b", "bad"])


if __name__ == "__main__":
    unittest.main()
