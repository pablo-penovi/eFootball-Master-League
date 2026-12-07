#!/usr/bin/env python3
"""Rediscover which paths a hashed dt200 holds, and write tools/data/dt200_paths.txt.

dt200 names each file sha256(PATH.upper()) (see dt200_names.py). The hash cannot be reversed,
so this tool proposes paths and keeps every one whose digest the archive carries:

  - the paths already in tools/data/dt200_paths.txt (a Konami patch rarely renames a file)
  - file-name strings in eFootball.exe, plus a few table names the docs know, under the
    directories dt200 is known to use
  - the kit grammar  common/etc/uniform/team/<id>/<id>_<comp>_<kit>[_realUni].bin  over every
    team id below 1,000,000: first the ids with a 1st or GK1st kit, then every variant of those
  - the referee kits  common/etc/uniform/team/referee/referee_<comp>_<n>.bin

Run it after a Konami patch, once rebaseline.py has taken the new dt200. Files it cannot name
still extract, under their digest, and still patch; only Play Match's own files have to be named.

Usage
    python tools/dt200_path_map.py [--cpk dt200_console_all.cpk] [--exe <eFootball.exe>] [--dry]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import cpk_patch  # noqa: E402
import dt200_names  # noqa: E402

REPO = TOOLS.parent

DIRS = (
    "common/etc/pesdb/",
    "common/etc/appearance/",
    "common/etc/uniform/",
    "common/etc/uniform/team/",
    "common/etc/playercard/",
    "common/etc/",
    "common/",
)
# Tables the repo's docs name that the exe does not carry as a string.
EXTRA_NAMES = ("TeamColor.bin", "UniColor.bin", "RefereeColor.bin", "UniNameFontPermissions.bin")
COMPS = ("DEF", "ACL", "ANC", "AC")
KITS = ("1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "GK1st", "GK2nd", "GK3rd")
MAX_TEAM_ID = 1_000_000


class _Finder:
    def __init__(self, archive_names):
        self.left = {n for n in archive_names if dt200_names.is_digest(n)}
        self.found: dict[str, str] = {}

    def offer(self, path: str) -> bool:
        h = dt200_names.hashed_name(path)
        if h in self.left:
            self.left.discard(h)
            self.found[h] = path
            return True
        return False


def exe_file_names(exe: Path) -> set[str]:
    data = exe.read_bytes()
    pat = rb"[A-Za-z0-9_./-]{1,120}\.(?:bin|json|xml|txt|dat|csv|png|pem|lua|fpk|mtar)"
    return {m.decode("ascii").split("cpk_dat/")[-1] for m in re.findall(pat, data)}


def discover(archive_names, exe: Path | None) -> _Finder:
    f = _Finder(archive_names)
    for p in dt200_names.known_paths():
        f.offer(p)
    if exe is not None and exe.exists():
        for name in sorted(exe_file_names(exe)):
            f.offer(name)
            for d in DIRS:                           # one name can live in several dirs
                f.offer(d + name.rsplit("/", 1)[-1])

    for name in EXTRA_NAMES:
        for d in DIRS:
            f.offer(d + name)

    kit = "common/etc/uniform/team/{i}/{i}_{c}_{k}{r}.bin"
    teams = set()
    for i in range(MAX_TEAM_ID):
        for c in COMPS:
            for k in ("1st", "GK1st"):
                for r in ("", "_realUni"):
                    if f.offer(kit.format(i=i, c=c, k=k, r=r)):
                        teams.add(i)
    for p in f.found.values():                       # ids the seed list already named
        m = re.match(r"common/etc/uniform/team/(\d+)/", p)
        if m:
            teams.add(int(m.group(1)))
    for i in sorted(teams):
        for c in COMPS:
            for k in KITS:
                for r in ("", "_realUni"):
                    f.offer(kit.format(i=i, c=c, k=k, r=r))
    for c in COMPS:
        for n in range(10):
            f.offer(f"common/etc/uniform/team/referee/referee_{c}_{n}.bin")
    return f


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cpk", type=Path, default=REPO / "dt200_console_all.cpk")
    ap.add_argument("--exe", type=Path, default=None, help="default: the installed game's exe")
    ap.add_argument("--dry", action="store_true", help="report coverage, write nothing")
    args = ap.parse_args()

    exe = args.exe
    if exe is None:
        try:
            from steam_paths import game_exe
            exe = game_exe()
        except Exception:  # no game install: the seed list and the grammars still run
            exe = None

    names = [f.path for f in cpk_patch.load(args.cpk).files]
    hashed = sum(dt200_names.is_digest(n) for n in names)
    if not hashed:
        print(f"{args.cpk.name} stores plain paths; nothing to map.")
        return 0
    f = discover(names, exe)
    print(f"named {len(f.found)} of {hashed} hashed files; {len(f.left)} stay as digests")

    if args.dry:
        return 0
    header = ("# dt200_console_all.cpk paths, one per line. The archive stores each under\n"
              "# sha256(PATH.upper()). Regenerate: python tools/dt200_path_map.py\n")
    body = "\n".join(sorted(f.found.values(), key=str.lower)) + "\n"
    dt200_names.PATHS_FILE.write_text(header + body, encoding="utf-8")
    print(f"wrote {dt200_names.PATHS_FILE.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
