"""dt200's hashed file names: path <-> archive name.

From build 27110419 (Steam update, 2026-12-05) dt200_console_all.cpk stores every file under a
64-character hex name instead of its path. The name is the SHA-256 of the path, UPPERCASED, with
forward slashes and no leading slash:

    sha256(b"COMMON/ETC/PESDB/PLAYER.BIN") = 2cc69818f6676c02...

(Found 2026-12-07 against the three pesdb tables identified by content; issue #3.)

Hashing is one-way, so reading a hashed archive back into a tree of paths needs the list of
paths it holds: tools/data/dt200_paths.txt, discovered by tools/dt200_path_map.py. Writing
needs no list: a tree path is hashed and looked up. An archive that still uses plain paths (any
build before 27110419) passes through every function here unchanged.
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

PATHS_FILE = Path(__file__).resolve().parent / "data" / "dt200_paths.txt"

_DIGEST = re.compile(r"[0-9a-f]{64}")


def _clean(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


def hashed_name(path: str) -> str:
    """The archive name the game gives `path` (any case, either slash direction)."""
    return hashlib.sha256(_clean(path).upper().encode("utf-8")).hexdigest()


def is_digest(name: str) -> bool:
    return bool(_DIGEST.fullmatch(name))


@lru_cache(maxsize=1)
def known_paths() -> tuple[str, ...]:
    """Every path recorded in tools/data/dt200_paths.txt (blank lines and # comments skipped)."""
    if not PATHS_FILE.exists():
        return ()
    lines = PATHS_FILE.read_text(encoding="utf-8").splitlines()
    return tuple(ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#"))


class NameMap:
    """Resolves between an archive's stored names and the logical paths the tools use."""

    def __init__(self, archive_names: Iterable[str], paths: Iterable[str] | None = None):
        self._names = list(archive_names)
        present = set(self._names)
        candidates = known_paths() if paths is None else paths
        self._path_of = {h: p for p in candidates if (h := hashed_name(p)) in present}
        self._by_norm = {n.lower(): n for n in self._names}

    def logical(self, archive_name: str) -> str:
        """The path for an archive name. A digest nobody has mapped yet stays as the digest."""
        return self._path_of.get(archive_name, archive_name)

    def archive_name(self, path: str) -> str | None:
        """The archive's stored name for a logical path, a plain path or a digest; None if absent."""
        clean = _clean(path)
        direct = self._by_norm.get(clean.lower())
        if direct is not None:
            return direct
        return self._by_norm.get(hashed_name(clean))

    def unmapped(self) -> list[str]:
        """Digest names with no known path."""
        return [n for n in self._names if is_digest(n) and n not in self._path_of]
