"""CompetitionUnit.bin record layouts: 2,472 bytes up to build 25359256, 2,704 from 27110419.

Every CompetitionUnit reader and writer goes through here (issue #5), as Team.bin's go through
tools/team_bin.py. Both layouts share the 56-byte header (docs/dt200-dt870-format.md,
"Competitions are a tree"): parent competition at u16 +2 (0xFFFF = root), division below at
+4, division above at +6, competition id at +10. Behind it sits an array of 115-byte UTF-8
NUL-padded name slots, one per language, then zero padding:

    2,472 = 56 + 21 x 115 + 1        2,704 = 56 + 23 x 115 + 3

Build 27110419 added Hindi (slot 10) and Malay (slot 17), which moved English from slot 15 to
16 and the second English from 19 to 21. The game does not label the slots; the languages are
read off record 0, "Club International Cup". The two Spanish slots are told apart only by
wording ("Eliminatoria", "Copa de las Américas" in slot 2; "Copa de Europa" in slot 12), so
`es-419` / `es` is a best reading. Only `en` is relied on, and a rename writes the same name
into every slot, as Konami does for licensed competitions. The language order is NOT Team.bin's.

Header bytes 34-52 are unexplained; they are carried byte for byte, never interpreted.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

HEADER = 56
SLOT = 115          # bytes per name slot; 114 usable, the last is the terminator
PARENT_OFF, BELOW_OFF, ABOVE_OFF, ID_OFF = 2, 4, 6, 10
ROOT = 0xFFFF       # the parent of a root competition


class LayoutError(ValueError):
    """The payload is not a CompetitionUnit.bin we know how to read."""


class RoundTripError(ValueError):
    """Re-serialising the unmodified payload did not reproduce it byte for byte."""


@dataclass(frozen=True)
class Layout:
    record_size: int
    slots: tuple[tuple[str, int], ...]   # (language, byte offset) in record order
    pad: tuple[int, int]                 # (offset, width) of the zero padding behind the names

    def slot(self, lang: str) -> int:
        return dict(self.slots)[lang]


def _layout(langs: str, record_size: int) -> Layout:
    slots = tuple((lang, HEADER + SLOT * k) for k, lang in enumerate(langs.split()))
    end = HEADER + SLOT * len(slots)
    return Layout(record_size, slots, (end, record_size - end))


# Up to build 25359256 (decoded 2026-08-23).
V2472 = _layout("ko ja es-419 tr el ar id fr th pt it es de zh-Hans zh-Hant en pt-BR nl sv en-2 ru", 2472)
# Build 27110419 on (2026-12-05): + hi at slot 10, + ms at slot 17.
V2704 = _layout("ko ja es-419 tr el ar id fr th pt hi it es de zh-Hans zh-Hant en ms pt-BR nl sv en-2 ru", 2704)

LAYOUTS = (V2472, V2704)

assert [len(l.slots) for l in LAYOUTS] == [21, 23] and [l.pad[1] for l in LAYOUTS] == [1, 3]
assert V2472.slot("en") == HEADER + 15 * SLOT and V2704.slot("en") == HEADER + 16 * SLOT
assert V2472.slot("en-2") == HEADER + 19 * SLOT and V2704.slot("en-2") == HEADER + 21 * SLOT


def _ids(data: bytes, size: int) -> list[int]:
    return [struct.unpack_from("<H", data, off + ID_OFF)[0] for off in range(0, len(data), size)]


def _ids_sane(data: bytes, size: int) -> bool:
    """Competition ids are unique and neither 0 nor 0xFFFF. They do not ascend (1, 2, 723, 101…)."""
    ids = _ids(data, size)
    return len(set(ids)) == len(ids) and all(0 < i < ROOT for i in ids)


def layout_of(data: bytes) -> Layout:
    """The layout this CompetitionUnit payload is written in.

    The record size must divide the payload and the ids at +10 must read sanely. A payload
    neither layout explains, or both do, is refused, never guessed at.
    """
    fits = [l for l in LAYOUTS if data and len(data) % l.record_size == 0 and _ids_sane(data, l.record_size)]
    if len(fits) != 1:
        sizes = " or ".join(f"{l.record_size:,}" for l in LAYOUTS)
        why = "matches both layouts" if fits else f"is not a run of {sizes}-byte records with sane ids"
        raise LayoutError(f"CompetitionUnit.bin payload of {len(data):,} bytes {why}; layout drifted, refusing.")
    return fits[0]


@dataclass(frozen=True)
class Competition:
    comp_id: int
    offset: int            # of the record in the payload
    name: str              # English slot
    parent: int | None     # +2; None at a root (0xFFFF)
    below: int | None      # +4, the relegation link; None when 0
    above: int | None      # +6, the promotion link; None when 0


def _text(data: bytes, off: int) -> str:
    return bytes(data[off:off + SLOT]).split(b"\0")[0].decode("utf-8", "replace")


def competitions(data: bytes) -> list[Competition]:
    """Every record of a CompetitionUnit payload, in file order."""
    lay = layout_of(data)
    en = lay.slot("en")
    out = []
    for off in range(0, len(data), lay.record_size):
        parent, below, above = struct.unpack_from("<HHH", data, off + PARENT_OFF)
        out.append(Competition(comp_id=struct.unpack_from("<H", data, off + ID_OFF)[0], offset=off,
                               name=_text(data, off + en), parent=None if parent == ROOT else parent,
                               below=below or None, above=above or None))
    return out


def slot_names(data: bytes, comp: Competition) -> dict[str, str]:
    """Every language slot of one competition's record, by language: the read-back after a rename."""
    return {lang: _text(data, comp.offset + s) for lang, s in layout_of(data).slots}


def _rebuild(data: bytes, off: int, lay: Layout) -> bytes:
    """One record re-encoded from what we parse out of it: header bytes verbatim (34-52
    included, uninterpreted), every name as decoded text padded with NULs, the padding as zeros."""
    rec = bytearray(lay.record_size)
    rec[:HEADER] = data[off:off + HEADER]
    for _, s in lay.slots:
        rec[s:s + SLOT] = _text(data, off + s).encode("utf-8").ljust(SLOT, b"\0")
    return bytes(rec)


def prove_round_trip(data: bytes) -> Layout:
    """The write gate: rebuild every record of the UNMODIFIED payload from our reading of it and
    compare byte for byte. A difference means the record holds something we do not model, so
    nothing may be written through it. Returns the proven layout. This sits on top of the WESYS
    container round-trip, not instead of it.
    """
    lay = layout_of(data)
    for off in range(0, len(data), lay.record_size):
        rebuilt = _rebuild(data, off, lay)
        if rebuilt != data[off:off + lay.record_size]:
            at = next(i for i, (a, b) in enumerate(zip(rebuilt, data[off:])) if a != b)
            raise RoundTripError(f"CompetitionUnit.bin record at 0x{off:06X} does not round-trip "
                                 f"({lay.record_size:,}-byte layout, first difference at byte {at}); "
                                 f"refusing to write.")
    return lay


def rename(data: bytearray, comp_id: int, name: str) -> bool:
    """Write `name` into every language slot of one competition's record, in place.

    Each slot is padded with NULs over its full width, so no stale tail survives behind the
    terminator. A name over 114 bytes of UTF-8 is refused, never cut mid-character. Returns
    False, writing nothing, if no record has the id.
    """
    lay = layout_of(data)
    enc = name.encode("utf-8")
    if len(enc) > SLOT - 1:
        raise ValueError(f"competition name {name!r} encodes to {len(enc)} bytes, over the {SLOT - 1}-byte limit")
    enc = enc.ljust(SLOT, b"\0")
    for c in competitions(data):
        if c.comp_id == comp_id:
            for _, s in lay.slots:
                data[c.offset + s:c.offset + s + SLOT] = enc
            return True
    return False
