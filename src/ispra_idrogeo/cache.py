"""The persistent download folder, and what it remembers about each file.

Next to every downloaded file sits ``<file>.meta.json`` with the URL and the
``ETag`` / ``Last-Modified`` the server sent. They become the
``If-None-Match`` / ``If-Modified-Since`` of the next request, so a file
that has not changed is answered 304 and costs no download.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import zipfile
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from limen_common.paths import data_dir, env_name

from ispra_idrogeo.errors import IdrogeoError

#: The folder of this package only, the name every Limen library uses
#: (``limen_common.paths.env_name("ispra-idrogeo")``).
ENV_OWN_DIR = env_name("ispra-idrogeo")
#: The old name of :data:`ENV_OWN_DIR`, still read; it goes in a future minor release.
ENV_DATA_DIR = "IDROGEO_DATA_DIR"
#: The data root shared with Limen and the other libraries.
ENV_DATA_ROOT = "DATA_ROOT"
#: The name of this package's folder under ``DATA_ROOT`` or the user cache.
FOLDER = "ispra-idrogeo"

_CHUNK = 1 << 20


def default_directory() -> Path:
    """Where downloads go when no directory is given.

    The rule of the Limen libraries (:func:`limen_common.paths.data_dir`):
    ``ISPRA_IDROGEO_DATA_DIR`` if set, else ``$DATA_ROOT/ispra-idrogeo``, the
    root shared with Limen and the other libraries. Two differences, kept for
    compatibility: ``IDROGEO_DATA_DIR``, the old name, is still read after
    ``ISPRA_IDROGEO_DATA_DIR``; and with neither variable nor ``DATA_ROOT``
    the folder is ``ispra-idrogeo`` in the user cache (``$XDG_CACHE_HOME``, or
    ``~/.cache``), not ``./data``: the national files weigh hundreds of MB.
    """
    env = {k: v.strip() for k in (ENV_OWN_DIR, ENV_DATA_ROOT) if (v := os.environ.get(k, ""))}
    if env.get(ENV_OWN_DIR):
        return data_dir(FOLDER, environ=env).expanduser()
    if configured := os.environ.get(ENV_DATA_DIR, "").strip():
        return Path(configured).expanduser()
    if env.get(ENV_DATA_ROOT):
        return data_dir(FOLDER, environ=env).expanduser()
    cache = os.environ.get("XDG_CACHE_HOME", "").strip() or "~/.cache"
    return Path(cache).expanduser() / FOLDER


@dataclass(frozen=True, slots=True)
class Validators:
    """What the server said about the copy on disk."""

    url: str
    etag: str | None = None
    last_modified: str | None = None

    def headers(self) -> dict[str, str]:
        """The conditional-request headers for the next download."""
        out = {}
        if self.etag:
            out["If-None-Match"] = self.etag
        if self.last_modified:
            out["If-Modified-Since"] = self.last_modified
        return out


def meta_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.meta.json")


def read_validators(path: Path, url: str) -> Validators | None:
    """The validators of a file on disk, or ``None`` if it cannot be revalidated.

    A file without metadata, with unreadable metadata, or downloaded from
    another URL is downloaded again rather than trusted.
    """
    if not path.exists():
        return None
    try:
        data = json.loads(meta_path(path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("url") != url:
        return None
    return Validators(url=url, etag=data.get("etag"), last_modified=data.get("last_modified"))


def write_validators(path: Path, validators: Validators) -> None:
    write_json(meta_path(path), asdict(validators))


def read_json(path: Path, max_age: timedelta | None = None) -> Any | None:
    """A saved API answer, or ``None`` if missing, unreadable or older than ``max_age``."""
    try:
        if max_age is not None and time.time() - path.stat().st_mtime > max_age.total_seconds():
            return None
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_json(path: Path, data: Any) -> None:
    """Save ``data`` as JSON, atomically: a reader finds the old file or the new one."""
    partial = path.with_name(f"{path.name}.part")
    partial.write_text(json.dumps(data, ensure_ascii=False))
    partial.replace(path)


def extract(archive: Path, folder: Path) -> Path:
    """Unpack a ZIP into ``folder``, replacing what was there; ``folder``.

    The new content is unpacked beside the old one and swapped in only when
    complete, so a reader never finds half a shapefile. Members that would
    land outside ``folder`` raise :class:`IdrogeoError`.
    """
    partial = folder.with_name(f"{folder.name}.part")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                name = PurePosixPath(info.filename)
                if name.is_absolute() or ".." in name.parts:
                    raise IdrogeoError(f"{archive.name}: unsafe member {info.filename!r}")
                if info.is_dir():
                    continue
                target = partial.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    old = folder.with_name(f"{folder.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    if folder.exists():
        folder.rename(old)
    partial.rename(folder)
    shutil.rmtree(old, ignore_errors=True)
    return folder
