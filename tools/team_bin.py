"""Team.bin record layouts: the 1,600-byte record up to build 25359256, 1,736 from 27110419.

Project code beside the vendored Sider `pesdb.py`, whose `TEAM_RECORD_SIZE = 1600` cannot read
the new file, and whose upstream has had no commits since 2026-09 (issue #4,
tools/vendor/sider/VENDOR.md). Every Team.bin reader and writer goes through here.

Both layouts share the 116-byte bit-packed header (docs/dt200-dt870-format.md, "Team.bin —
bit-packed"): team_id is 17 bits at bit 96, read as a u32 at byte 12. Behind it sits an array
of 70-byte UTF-8 NUL-padded name slots, split by a 10-byte abbreviation. The 1,736-byte record
adds two language slots, at 606 and 1176, which moves the abbreviation from 886 to 956. It also
drops the old 4-byte zero tail: 1,600 - 4 + 2 x 70 = 1,736.

The game does not label the slots; the language names are read off the national teams'
translations. Only `en` is relied on (every reader takes the English name), and a rename
writes the same name into every slot, as Konami does for licensed clubs.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

HEADER = 116
SLOT = 70          # bytes per name slot; 69 usable, the last is the terminator
ABBR = 10          # bytes of abbreviation; 9 usable
TEAM_ID_OFF = 12


class LayoutError(ValueError):
    """The payload is not a Team.bin we know how to read."""


@dataclass(frozen=True)
class Layout:
    record_size: int
    slots: tuple[tuple[str, int], ...]   # (language, byte offset) in record order
    abbr_off: int
    tail: tuple[int, int] | None          # (offset, width) of a region that must stay zero

    def slot(self, lang: str) -> int:
        return dict(self.slots)[lang]


def _slots(langs: str, start: int) -> list[tuple[str, int]]:
    return [(lang, start + SLOT * k) for k, lang in enumerate(langs.split())]


# Up to build 25359256 (decoded 2026-09-19; tools/data/pesdb_schema.json).
V1600 = Layout(
    record_size=1600,
    slots=tuple(_slots("ja es sv el en tr fr th ko pt de", HEADER)
                + _slots("es-419 pt-BR zh-Hans nl zh-Hant it id ru ar en-2", 896)),
    abbr_off=886,
    tail=(1596, 4),
)

# Build 27110419 on (2026-12-05). Read off the national teams' translations: Republic of
# Ireland is "Ireland" at 606 (ms) and Hindi script at 1176; Dutch moved behind Russian.
V1736 = Layout(
    record_size=1736,
    slots=tuple(_slots("ja es sv el en tr fr ms th ko pt de", HEADER)
                + _slots("es-419 pt-BR zh-Hans hi zh-Hant it id ru nl ar en-2", 966)),
    abbr_off=956,
    tail=None,
)

LAYOUTS = (V1600, V1736)

for _l in LAYOUTS:
    _end = _l.slots[-1][1] + SLOT + (_l.tail[1] if _l.tail else 0)
    assert _end == _l.record_size, _l.record_size
    assert _l.abbr_off + ABBR == next(o for _, o in _l.slots if o > _l.abbr_off)


def _ids_ascend(data: bytes, size: int) -> bool:
    ids = [struct.unpack_from("<I", data, off + TEAM_ID_OFF)[0] for off in range(0, len(data), size)]
    return all(a < b for a, b in zip(ids, ids[1:])) and all(i < 1 << 17 for i in ids)


def layout_of(data: bytes) -> Layout:
    """The layout this Team.bin payload is written in, by record size.

    A length divisible by both sizes is settled by the team ids, which ascend strictly in
    every real file; a payload neither size explains is refused, never guessed at.
    """
    fits = [l for l in LAYOUTS if data and len(data) % l.record_size == 0 and _ids_ascend(data, l.record_size)]
    if len(fits) != 1:
        sizes = " or ".join(f"{l.record_size:,}" for l in LAYOUTS)
        why = "matches both" if fits else f"is not a run of {sizes}-byte records"
        raise LayoutError(f"Team.bin payload of {len(data):,} bytes {why}; layout drifted, refusing.")
    return fits[0]


@dataclass(frozen=True)
class Team:
    team_id: int
    offset: int    # of the record in the payload
    name: str      # English slot
    abbr: str


def _text(data: bytes, off: int, width: int) -> str:
    return bytes(data[off:off + width]).split(b"\0")[0].decode("utf-8", "replace")


def teams(data: bytes) -> list[Team]:
    """Every record of a Team.bin payload, in file order."""
    lay = layout_of(data)
    en = lay.slot("en")
    return [Team(team_id=struct.unpack_from("<I", data, off + TEAM_ID_OFF)[0], offset=off,
                 name=_text(data, off + en, SLOT), abbr=_text(data, off + lay.abbr_off, ABBR))
            for off in range(0, len(data), lay.record_size)]


def slot_names(data: bytes, team: Team) -> dict[str, str]:
    """Every language slot of one team's record, by language: the read-back after a rename."""
    return {lang: _text(data, team.offset + s, SLOT) for lang, s in layout_of(data).slots}


def _field(text: str, width: int, what: str) -> bytes:
    enc = text.encode("utf-8")
    if len(enc) > width - 1:
        raise ValueError(f"{what} {text!r} encodes to {len(enc)} bytes, over the {width - 1}-byte limit")
    return enc.ljust(width, b"\0")


def rename(data: bytearray, team_id: int, name: str, abbr: str | None = None) -> bool:
    """Write `name` into every language slot of one team's record, in place.

    Each slot is padded with NULs over its full width, so no stale tail survives behind the
    terminator. The abbreviation is changed only when one is given. A name over 69 bytes is
    refused, never cut mid-UTF-8. Returns False, writing nothing, if no record has the id.
    """
    lay = layout_of(data)
    enc = _field(name, SLOT, "team name")
    ab = None if abbr is None else _field(abbr, ABBR, "abbreviation")
    for t in teams(data):
        if t.team_id == team_id:
            for _, s in lay.slots:
                data[t.offset + s:t.offset + s + SLOT] = enc
            if ab is not None:
                data[t.offset + lay.abbr_off:t.offset + lay.abbr_off + ABBR] = ab
            return True
    return False


class RoundTripError(ValueError):
    """Re-serialising the unmodified payload did not reproduce it byte for byte."""


def _rebuild(data: bytes, off: int, lay: Layout) -> bytes:
    """One record re-encoded from what we parse out of it: header bytes verbatim, every text
    field as decoded text padded with NULs, the tail as zeros."""
    rec = bytearray(lay.record_size)
    rec[:HEADER] = data[off:off + HEADER]
    for _, s in lay.slots:
        rec[s:s + SLOT] = _text(data, off + s, SLOT).encode("utf-8").ljust(SLOT, b"\0")
    rec[lay.abbr_off:lay.abbr_off + ABBR] = _text(data, off + lay.abbr_off, ABBR).encode("utf-8").ljust(ABBR, b"\0")
    return bytes(rec)


def prove_round_trip(data: bytes) -> Layout:
    """The write gate: rebuild every record of the UNMODIFIED payload from our reading of it and
    compare byte for byte. A difference means the layout holds something we do not model, so
    nothing may be written through it. Returns the proven layout.
    """
    lay = layout_of(data)
    for off in range(0, len(data), lay.record_size):
        rebuilt = _rebuild(data, off, lay)
        if rebuilt != data[off:off + lay.record_size]:
            at = next(i for i, (a, b) in enumerate(zip(rebuilt, data[off:])) if a != b)
            raise RoundTripError(f"Team.bin record at 0x{off:06X} does not round-trip ({lay.record_size:,}-byte "
                                 f"layout, first difference at byte {at}); refusing to write.")
    return lay


def fit(name: str) -> str:
    """`name` cut to what one slot holds (69 bytes of UTF-8), never mid-character. For callers
    that would rather show a shortened name than refuse a match build."""
    return name.encode("utf-8")[:SLOT - 1].decode("utf-8", "ignore")
