"""Rename dt200 teams AND competitions to their real names.

Inputs (either may be absent):
  build/dt200_renames.json       = { "<team_id>": "Real Name", ... }
                                   a value may instead be { "name": ..., "abbr": ... } when the
                                   real 2-3 letter abbreviation is known; without one the
                                   record's existing abbreviation is left alone, never guessed.
  build/dt200_comp_renames.json  = { "<competition_id>": "Real Name", ... }

Teams: every language slot of the Team.bin name array (70 bytes each, split by a 10-byte
abbreviation), through tools/team_bin.py, which knows both the 1,600-byte record (21 slots,
abbreviation @886) and build 27110419's 1,736-byte one (23 slots, abbreviation @956), plus an
alphabetical reorder of each affected CategoryTeamList league. Competitions: CompetitionUnit.bin,
through tools/competition_unit.py, which knows both the 2,472-byte record (21 language slots of
115 bytes, English in slot 15) and build 27110419's 2,704-byte one (23 slots, English in 16); the
id at u16@10 joins CategoryTeamList.category. Konami's own licensed entries repeat the identical
real name in every slot, so we do the same for both files — the two-English-slot ambiguity disappears.
Fixed-length fields: an edit can never change the payload length. Every file is gated by a
round-trip proof of the UNMODIFIED file first (repo rule). Backups taken.

Usage: python tools/dt200_rename.py            # apply to build/tree_base (round-trip proven)
       python tools/dt200_rename.py --dry       # prove + report, write nothing
"""
from __future__ import annotations

import json
import shutil
import struct
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from vendor.sider import wesys
import competition_unit
import team_bin

PESDB = ROOT / "build/tree_base/common/etc/pesdb"
BACKUP = ROOT / "build" / "backups"

# Team.bin: the layout lives in tools/team_bin.py, chosen by record size (1,600 or 1,736) and
# gated by its byte-exact record round-trip. Clubs populate ja / en / zh-Hans (947 of 981
# records in the 1,600 build) + the abbreviation; the other slots carry national teams only.

# CompetitionUnit.bin: the layout lives in tools/competition_unit.py, chosen by record size
# (2,472 or 2,704) and sane ids, and gated by its byte-exact record round-trip.


def load(fn):
    raw = (PESDB / fn).read_bytes()
    return raw, bytearray(wesys.unpack_wesys_payload(raw)), raw[1] & 0x0F


def prove(fn, raw, payload, nibble):
    """Two bars (repo rule): byte-EXACT if any zlib level reproduces the file, else SEMANTIC
    (decrypt(encrypt(payload))==payload) for a third-party repack. Refuse only if neither."""
    for lvl in range(10):
        if wesys.pack_wesys_container(bytes(payload), key_nibble=nibble, compression_level=lvl) == raw:
            print(f"  {fn}: round-trip EXACT (level {lvl})")
            return lvl
    packed = wesys.pack_wesys_container(bytes(payload), key_nibble=nibble, compression_level=1)
    if wesys.unpack_wesys_payload(packed) == bytes(payload):
        print(f"  {fn}: round-trip SEMANTIC (level 1; not byte-identical to Konami's stream)")
        return 1
    raise SystemExit(f"round-trip proof FAILED for {fn} — refusing to write.")


def write_out(fn, payload, nibble, lvl):
    BACKUP.mkdir(parents=True, exist_ok=True)
    dst = PESDB / fn
    shutil.copy2(dst, BACKUP / f"{fn}.{datetime.now():%Y%m%d-%H%M%S}")
    packed = wesys.pack_wesys_container(bytes(payload), key_nibble=nibble, compression_level=lvl)
    if wesys.unpack_wesys_payload(packed) != bytes(payload):
        raise SystemExit("repack does not decode to our edit — nothing written.")
    dst.write_bytes(packed)
    print(f"  written {fn} ({len(packed):,} bytes)")


def load_team_renames(path):
    """{"<id>": "Real Name"} — or {"<id>": {"name": ..., "abbr": ...}} to set the abbreviation."""
    out = {}
    for k, v in json.loads(path.read_text(encoding="utf-8")).items():
        name, abbr = (v.get("name"), v.get("abbr")) if isinstance(v, dict) else (v, None)
        if not name:
            raise SystemExit(f"team {k}: no name in the renames file")
        out[int(k)] = (name, abbr)
    return out


def rename_competitions(dry):
    """The CompetitionUnit.bin pass: real league names into every language slot."""
    src = ROOT / "build" / "dt200_comp_renames.json"
    if not src.exists():
        return
    comp = {int(k): v for k, v in json.loads(src.read_text(encoding="utf-8")).items()}
    print(f"{len(comp)} competition renames requested")

    raw, pay, nib = load("CompetitionUnit.bin")
    lvl = prove("CompetitionUnit.bin", raw, pay, nib)
    try:
        lay = competition_unit.prove_round_trip(bytes(pay))
    except ValueError as exc:      # LayoutError or RoundTripError
        raise SystemExit(str(exc))
    print(f"  CompetitionUnit.bin: {lay.record_size:,}-byte records round-trip EXACT ({len(lay.slots)} language slots)")
    original_len = len(pay)
    before = {c.comp_id: c for c in competition_unit.competitions(bytes(pay))}

    applied = 0
    for cid, real in sorted(comp.items()):
        if cid not in before:
            print(f"  ! competition id {cid} not in file — skipped")
            continue
        try:
            applied += competition_unit.rename(pay, cid, real)
        except ValueError as exc:
            raise SystemExit(f"competition {cid}: {exc}; refusing.")
        print(f"  {cid}: '{before[cid].name}' -> '{real}'")

    if len(pay) != original_len:
        raise SystemExit("payload length changed — impossible for fixed fields, refusing.")
    # read-back: every language slot of every touched record must decode to exactly the intended name
    after = {c.comp_id: c for c in competition_unit.competitions(bytes(pay))}
    for cid, real in comp.items():
        if cid not in after:
            continue
        for lang, got in competition_unit.slot_names(bytes(pay), after[cid]).items():
            if got != real:
                raise SystemExit(f"read-back mismatch id {cid} slot {lang}: '{got}'")
    print(f"applied {applied} competition names (all {len(lay.slots)} language slots each, read-back verified)")
    if not dry:
        write_out("CompetitionUnit.bin", pay, nib, lvl)


def main():
    dry = "--dry" in sys.argv
    rename_competitions(dry)
    team_src = ROOT / "build" / "dt200_renames.json"
    if not team_src.exists():
        print("no team renames file — competition pass only.")
        return 0
    renames = load_team_renames(team_src)
    print(f"{len(renames)} renames requested")

    traw, tpay, tnib = load("Team.bin")
    craw, cpay, cnib = load("CategoryTeamList.bin")
    # PROVE both unmodified files rebuild byte-for-byte BEFORE any edit
    print("round-trip proof (unmodified files rebuild before we edit):")
    tlvl = prove("Team.bin", traw, tpay, tnib)
    clvl = prove("CategoryTeamList.bin", craw, cpay, cnib)

    try:
        lay = team_bin.prove_round_trip(bytes(tpay))
    except ValueError as exc:      # LayoutError or RoundTripError
        raise SystemExit(str(exc))
    print(f"  Team.bin: {lay.record_size:,}-byte records round-trip EXACT ({len(lay.slots)} language slots)")
    team_len = len(tpay)

    # locate each team's record offset + read its (new-or-old) name for sorting
    before = {t.team_id: t for t in team_bin.teams(bytes(tpay))}

    def name_of(tid):
        if tid in renames:
            return renames[tid][0]
        return before[tid].name if tid in before else ""

    # 1) apply names into Team.bin — every language slot, 70 bytes each, NUL-padded
    applied = 0
    for tid, (real, abbr) in renames.items():
        try:
            applied += team_bin.rename(tpay, tid, real, abbr)
        except ValueError as exc:
            raise SystemExit(f"team {tid}: {exc}; refusing.")

    if len(tpay) != team_len:
        raise SystemExit("Team.bin payload length changed — impossible for fixed fields, refusing.")
    # read-back: every touched slot must decode to exactly the intended name
    kept_abbr = []
    after = {t.team_id: t for t in team_bin.teams(bytes(tpay))}
    for tid, (real, abbr) in renames.items():
        if tid not in after:
            continue
        for lang, got in team_bin.slot_names(bytes(tpay), after[tid]).items():
            if got != real:
                raise SystemExit(f"read-back mismatch team {tid} slot {lang}: '{got}'")
        have = after[tid].abbr
        if abbr is not None:
            if have != abbr:
                raise SystemExit(f"read-back mismatch team {tid} abbreviation: '{have}'")
        elif not real.upper().startswith(have.upper()):
            kept_abbr.append((tid, have, real))
    print(f"applied {applied} names into Team.bin (all {len(lay.slots)} language slots each, read-back verified)")
    if kept_abbr:
        print(f"  {len(kept_abbr)} keep an abbreviation that no longer prefixes the new name — left alone, "
              f'never guessed; set one with {{"name": ..., "abbr": ...}} in the renames file:')
        for tid, have, real in sorted(kept_abbr)[:8]:
            print(f"    {tid}: '{have}' vs '{real}'")

    # 2) reorder each affected CategoryTeamList category alphabetically by new name
    entries = []                                   # (team, cat, order) in file order
    cats = defaultdict(list)
    for i in range(len(cpay) // 12):
        t, c, idx = struct.unpack_from("<III", cpay, i * 12)
        entries.append([t, c, idx, i])
        cats[c].append(i)
    # Only reorder real domestic-league categories (<=40 teams). The giant meta-categories
    # (117/583/700 = "all teams" lists) contain the renamed teams too but must NOT be scrambled.
    affected = {e[1] for e in entries if e[0] in renames and 8 <= len(cats[e[1]]) <= 40}
    reordered = 0
    for c in affected:
        rows = [entries[i] for i in cats[c]]
        team_slots = sorted(r[0] for r in rows)          # keep the same team set
        idx_slots = [r[2] for r in sorted(rows, key=lambda r: r[3])]  # keep the index sequence
        file_pos = [r[3] for r in sorted(rows, key=lambda r: r[3])]
        new_team_order = sorted(team_slots, key=lambda t: name_of(t).lower())
        for pos, tid, idx in zip(file_pos, new_team_order, idx_slots):
            struct.pack_into("<III", cpay, pos * 12, tid, c, idx)
            reordered += 1
    print(f"reordered {len(affected)} leagues ({reordered} team slots)")

    if dry:
        print("--dry: proofs passed, nothing written.")
        return 0
    write_out("Team.bin", tpay, tnib, tlvl)
    write_out("CategoryTeamList.bin", cpay, cnib, clvl)
    print("done — rebuild the CPK with tools/ml_deploy.py to push into the game.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
