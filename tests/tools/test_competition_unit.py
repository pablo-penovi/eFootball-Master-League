"""CompetitionUnit.bin records grew from 2,472 to 2,704 bytes in build 27110419 (issue #5)."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import competition_unit as cu  # noqa: E402

# Offsets read off the real files: 56-byte header, then 115-byte name slots. English is slot 15
# (+1781) in the 2,472 layout and slot 16 (+1896) in the 2,704 one, the second English slot 19
# (+2241) and 21 (+2471).
NAMES, SLOT = 56, 115
OLD_EN, OLD_EN2 = NAMES + 15 * SLOT, NAMES + 19 * SLOT
NEW_EN, NEW_EN2 = NAMES + 16 * SLOT, NAMES + 21 * SLOT


def record(size: int, cid: int, en: bytes = b"", *, parent: int = 0xFFFF, below: int = 0, above: int = 0,
           en_off: int | None = None) -> bytes:
    rec = bytearray(size)
    struct.pack_into("<HHHH", rec, 0, 0x0102, parent, below, above)
    struct.pack_into("<H", rec, 10, cid)
    rec[15] = 3
    rec[34:53] = bytes(range(1, 20))                 # the unexplained bytes: kept, never read
    off = en_off if en_off is not None else (OLD_EN if size == 2472 else NEW_EN)
    rec[off:off + len(en)] = en
    rec[NAMES:NAMES + 6] = "클럽".encode()           # slot 0 (ko) carries text too
    return bytes(rec)


def test_a_2704_byte_table_reads_with_the_new_layout():
    data = record(2704, 113) + record(2704, 337)
    assert cu.layout_of(data).record_size == 2704


def test_a_2472_byte_table_reads_with_the_old_layout():
    data = record(2472, 113) + record(2472, 337)
    assert cu.layout_of(data).record_size == 2472


def test_a_table_of_neither_size_is_refused_naming_both():
    with pytest.raises(cu.LayoutError, match=r"2,472.*2,704"):
        cu.layout_of(bytes(2600 * 3))


def test_a_table_whose_ids_do_not_read_sanely_is_refused():
    data = record(2704, 113) + record(2704, 113)      # a duplicate id: the stride is wrong
    with pytest.raises(cu.LayoutError):
        cu.layout_of(data)


@pytest.mark.parametrize("size", [2472, 2704])
def test_competitions_read_id_tree_links_and_english_name(size):
    data = (record(size, 113, b"English League", below=337)
            + record(size, 337, b"English 2nd Division", above=113)
            + record(size, 167, b"International Cup", parent=165))
    by_id = {c.comp_id: c for c in cu.competitions(data)}
    assert list(by_id) == [113, 337, 167]
    assert by_id[113].name == "English League" and by_id[113].below == 337 and by_id[113].parent is None
    assert by_id[337].above == 113 and by_id[337].below is None
    assert by_id[167].parent == 165
    assert by_id[337].offset == size


def test_the_old_layout_reads_english_from_slot_15_not_16():
    data = record(2472, 113, b"English League", en_off=OLD_EN) + record(2472, 116, b"Wrong", en_off=NEW_EN)
    names = [c.name for c in cu.competitions(data)]
    assert names == ["English League", ""]


def test_the_new_layout_puts_hindi_at_slot_10_and_malay_at_slot_17():
    rec = bytearray(record(2704, 1, b"Club International Cup"))
    rec[NAMES + 10 * SLOT:NAMES + 10 * SLOT + 3] = "क".encode()
    rec[NAMES + 17 * SLOT:NAMES + 17 * SLOT + 5] = b"Piala"
    names = cu.slot_names(bytes(rec), cu.competitions(bytes(rec))[0])
    assert names["hi"] == "क" and names["ms"] == "Piala"


def test_every_language_slot_reads_back_by_language():
    data = record(2704, 1, b"Club International Cup")
    names = cu.slot_names(data, cu.competitions(data)[0])
    assert len(names) == 23 and names["en"] == "Club International Cup"
    assert names["ko"] == "클럽"
    assert names["hi"] == names["ms"] == names["en-2"] == ""


@pytest.mark.parametrize("size", [2472, 2704])
def test_a_clean_table_round_trips_byte_exact(size):
    data = record(size, 113, b"English League", below=337) + record(size, 337, "Liga española".encode())
    assert cu.prove_round_trip(data).record_size == size


@pytest.mark.parametrize("size, at", [(2472, 2471), (2704, 2701), (2704, 2703)])
def test_a_dirty_padding_byte_fails_the_proof(size, at):
    rec = bytearray(record(size, 113, b"English League"))
    rec[at] = 1
    with pytest.raises(cu.RoundTripError):
        cu.prove_round_trip(record(size, 101) + bytes(rec))


def test_stale_bytes_behind_a_terminator_fail_the_proof():
    rec = bytearray(record(2704, 113, b"English League"))
    rec[NEW_EN + 60] = 0x41                       # a tail a shorter write would have left
    with pytest.raises(cu.RoundTripError):
        cu.prove_round_trip(bytes(rec))


@pytest.mark.parametrize("size", [2472, 2704])
def test_a_rename_fills_every_language_slot_and_leaves_the_rest_alone(size):
    before = record(size, 113, b"English League", below=337) + record(size, 337, b"English 2nd Division", above=113)
    data = bytearray(before)
    assert cu.rename(data, 337, "EFL Championship") is True
    o = size
    names = cu.slot_names(bytes(data), cu.competitions(bytes(data))[1])
    assert len(names) == (21 if size == 2472 else 23)
    assert set(names.values()) == {"EFL Championship"}
    assert data[:o] == before[:o]                                        # the other competition untouched
    assert data[o:o + NAMES] == before[o:o + NAMES]                      # header untouched
    pad = size - (2471 if size == 2472 else 2701)                        # 1 byte, then 3
    assert data[o + size - pad:o + size] == before[o + size - pad:o + size] == bytes(pad)
    assert cu.prove_round_trip(bytes(data)).record_size == size


def test_an_unknown_competition_is_reported_not_written():
    before = record(2704, 113, b"English League")
    data = bytearray(before)
    assert cu.rename(data, 999, "Nobody") is False
    assert bytes(data) == before


def test_a_name_too_long_for_a_slot_is_refused_not_truncated():
    before = record(2704, 113, b"English League")
    data = bytearray(before)
    assert cu.rename(data, 113, "x" * 114) is True                       # 114 bytes: the limit
    with pytest.raises(ValueError):
        cu.rename(data, 113, "é" * 58)                                   # 116 bytes


GAME_CU = REPO / "build/tree_base/common/etc/pesdb/CompetitionUnit.bin"
BUILD_27110419_IDS = [
    1, 2, 723, 101, 102, 111, 113, 116, 119, 122, 125, 128, 149, 152, 164, 165, 166, 167, 168, 169, 170,
    171, 172, 173, 174, 175, 192, 200, 201, 208, 210, 440, 211, 213, 214, 215, 216, 217, 218, 219, 220,
    221, 222, 223, 758, 266, 269, 287, 337, 340, 343, 346, 473, 476, 518, 549, 566, 576, 585, 588, 603,
    694, 700, 701, 702, 703, 704, 713, 715, 716, 717, 718, 719, 720, 721, 722, 725, 726, 727, 759, 760, 777]
PYRAMID = [(113, 337), (116, 346), (119, 340), (122, 343), (149, 588), (266, 269)]


@pytest.mark.skipif(not GAME_CU.exists(), reason="needs the game's CompetitionUnit.bin extracted to build/tree_base")
def test_the_games_competition_unit_reads_and_round_trips():
    from vendor.sider import wesys
    data = wesys.unpack_wesys_payload(GAME_CU.read_bytes())
    lay = cu.prove_round_trip(data)
    comps = cu.competitions(data)
    by_id = {c.comp_id: c for c in comps}
    if lay.record_size != 2704:
        pytest.skip("not build 27110419")
    assert len(data) == 82 * 2704 and [c.comp_id for c in comps] == BUILD_27110419_IDS
    for top, second in PYRAMID:
        assert by_id[top].below == second and by_id[second].above == top
    assert by_id[102].parent == by_id[111].parent == 101
    assert all(by_id[c].parent == 165 for c in range(167, 174))
    if by_id[113].name != "English League":          # dt200_rename may have run
        return
    names = cu.slot_names(data, by_id[1])
    assert names["en"] == names["en-2"] == "Club International Cup"
    assert names["ms"] == "Piala Antarabangsa Kelab" and names["ja"] == "クラブインターナショナルカップ"


class _Archive:
    label = "fixture"

    def __init__(self, cu_payload: bytes):
        self.cu = cu_payload

    def table(self, name: str) -> bytes | None:
        return self.cu if name == "CompetitionUnit.bin" else None


@pytest.mark.parametrize("size", [2472, 2704])
def test_the_game_world_reads_names_and_the_pyramid_through_the_layout(size):
    import game_world
    data = record(size, 113, b"English League", below=337) + record(size, 337, b"English 2nd Division", above=113)
    comps, _members = game_world.decode_competitions(_Archive(data))
    assert comps[113] == {"id": 113, "name": "English League", "lower": 337, "parent": 0}
    assert comps[337] == {"id": 337, "name": "English 2nd Division", "lower": 0, "parent": 113}


def test_the_game_world_refuses_a_competition_table_it_cannot_read():
    import game_world
    with pytest.raises(cu.LayoutError):
        game_world.decode_competitions(_Archive(bytes(2600 * 3)))
