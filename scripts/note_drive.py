"""List and download the trading notes from a Google Drive folder, read-only.

The tool logs in as the same service account that reads the sheet, with the
drive.readonly scope, so it sees only what is shared with it. See README.md.

Returns the same NoteFile objects as note_files.read_folder, so the parsers and
the matching don't depend on where the notes are. Error messages never contain
file names, IDs or URLs, so they are safe to paste in this public repo.
"""

import hashlib
import re
import time
import unicodedata
from pathlib import PurePosixPath

import google.auth
import requests
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

from note_files import NoteFile, NotesError, is_noise

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
API = "https://www.googleapis.com/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
GOOGLE_TYPES = "application/vnd.google-apps."  # Shortcuts, Docs, Sheets and other native files.
ID = re.compile(r"[\w-]{10,}")
LIST_FIELDS = "nextPageToken,incompleteSearch,files(id,name,mimeType,size,md5Checksum)"
# Shared drives need these flags. They change nothing for folders in My Drive.
ALL_DRIVES = {"supportsAllDrives": "true"}
RETRY_DELAYS = (2, 8)  # Seconds before each retry after a rate limit or server error.
RATE_LIMITS = {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED"}
API_DISABLED = {"accessNotConfigured", "SERVICE_DISABLED"}


def parse_folder_url(folder_url):
    """Return the folder ID from a Drive folder link, or from the bare ID."""
    text = folder_url.strip()
    found = re.search(r"/folders/([\w-]{10,})", text) or re.search(r"[?&]id=([\w-]{10,})", text)
    if found:
        return found[1]
    if ID.fullmatch(text):
        return text
    raise NotesError("LUIZA_NOTES_DRIVE_URL is not a Google Drive folder link.")


def read_drive(folder_url, session=None):
    """Return a NoteFile for every file in the folder tree. Downloads happen on read."""
    root = parse_folder_url(folder_url)
    session = session or authorized_session()
    folder = get(session, f"{API}/{root}", {"fields": "mimeType,trashed", **ALL_DRIVES}).json()
    if folder.get("mimeType") != FOLDER:
        raise NotesError("LUIZA_NOTES_DRIVE_URL is a file, not a folder. Copy the folder's URL.")
    if folder.get("trashed"):
        raise NotesError("The notes folder is in the Drive trash.")

    entries, pending, visited = [], [(root, PurePosixPath())], {root}
    while pending:
        folder_id, path = pending.pop()
        for item in list_folder(session, folder_id):
            name = unicodedata.normalize("NFC", item["name"])
            if item["mimeType"] == FOLDER:
                if item["id"] not in visited:  # A folder can be in two places.
                    visited.add(item["id"])
                    pending.append((item["id"], path / name))
            elif not is_noise(name):
                entries.append((item, (path / name).as_posix()))

    # Drive allows two files with the same name in one folder. Keep both, apart by ID.
    paths = [path for _, path in entries]
    files = []
    for item, path in entries:
        if paths.count(path) > 1:
            pure = PurePosixPath(path)
            path = str(pure.with_name(f"{pure.stem} [{item['id']}]{pure.suffix}"))
        if item["mimeType"].startswith(GOOGLE_TYPES):
            files.append(NoteFile(path, lambda: b"", readable=False))
        else:
            files.append(NoteFile(path, downloader(session, item)))
    return sorted(files, key=lambda file: file.name)


def list_folder(session, folder_id):
    if not ID.fullmatch(folder_id):  # IDs go inside the query, so they must be plain.
        raise NotesError("Google Drive returned an unexpected folder ID.")
    params = {
        "q": f"'{folder_id}' in parents and trashed = false",
        "fields": LIST_FIELDS,
        "pageSize": 1000,
        "includeItemsFromAllDrives": "true",
        **ALL_DRIVES,
    }
    items = []
    while True:
        page = get(session, API, params).json()
        if page.get("incompleteSearch"):
            raise NotesError("Google Drive returned an incomplete folder listing. Run again.")
        items += page.get("files", [])
        if not page.get("nextPageToken"):
            return items
        params = {**params, "pageToken": page["nextPageToken"]}


def downloader(session, item):
    def read():
        data = get(session, f"{API}/{item['id']}", {"alt": "media", **ALL_DRIVES}).content
        size, md5 = item.get("size"), item.get("md5Checksum")
        if (size is not None and len(data) != int(size)) or (
            md5 is not None and hashlib.md5(data).hexdigest() != md5
        ):
            raise NotesError("A file downloaded from Google Drive is incomplete. Run again.")
        return data

    return read


def authorized_session():
    try:
        credentials, _ = google.auth.default(scopes=SCOPES)
    except DefaultCredentialsError:
        raise NotesError(
            "No Google credentials found. Set GOOGLE_APPLICATION_CREDENTIALS to the path "
            "of the service account key file. See README.md."
        ) from None
    return AuthorizedSession(credentials)


def get(session, url, params):
    """Send a GET, retrying rate limits and server errors, and map failures to NotesError."""
    for delay in (*RETRY_DELAYS, None):
        # "from None" keeps the original errors, which may carry the URL, out of tracebacks.
        try:
            response = session.get(url, params=params, timeout=60)
        except GoogleAuthError as error:
            raise NotesError(
                f"Could not log in with the service account key ({type(error).__name__}). "
                "Check that the key file is valid and its key was not deleted."
            ) from None
        except requests.RequestException as error:
            if delay is None:
                raise NotesError(f"Could not reach Google Drive ({type(error).__name__}).") from None
            time.sleep(delay)
            continue
        reasons = error_reasons(response)
        transient = response.status_code in (429, 500, 502, 503, 504) or (
            response.status_code == 403 and reasons & RATE_LIMITS
        )
        if transient and delay is not None:
            time.sleep(delay)
            continue
        break
    if response.status_code == 200:
        return response
    if reasons & API_DISABLED:
        raise NotesError(
            "The Google Drive API is not enabled in the service account's Cloud project. "
            "Enable it, wait a minute and run again. See README.md."
        )
    if response.status_code in (403, 404):
        # Drive answers 404 for files that exist but aren't shared with the account.
        raise NotesError(
            "The notes folder, or a file in it, was not found or can't be opened. Share the "
            "folder with the service account's email as a viewer, and check LUIZA_NOTES_DRIVE_URL."
        )
    raise NotesError(f"The Drive API returned HTTP {response.status_code}.")


def error_reasons(response):
    if response.status_code == 200:
        return set()
    try:
        error = response.json()["error"]
        reasons = {item.get("reason") for item in error.get("errors", [])}
        return reasons | {item.get("reason") for item in error.get("details", [])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return set()
