"""Team.bin records grew from 1,600 to 1,736 bytes in build 27110419 (issue #4)."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import team_bin  # noqa: E402

# Slot offsets read off the real files: the 1,600 layout from docs/dt200-dt870-format.md, the
# 1,736 one from build 27110419's Team.bin (Republic of Ireland: "Irland" at 256, "IRL" at 956).
OLD_EN, OLD_ABBR, OLD_SV = 396, 886, 256
NEW_EN, NEW_ABBR, NEW_SV, NEW_DE = 396, 956, 256, 886


def record(size: int, team_id: int, en: bytes = b"", abbr: bytes = b"", abbr_off: int = 0) -> bytes:
    rec = bytearray(size)
    rec[0:4] = (12683898 + team_id).to_bytes(4, "little")   # the u32 before the id: not ours to touch
    struct.pack_into("<I", rec, 12, team_id)
    rec[396:396 + len(en)] = en
    if abbr:
        rec[abbr_off:abbr_off + len(abbr)] = abbr
    return bytes(rec)


def table(size: int, *recs: bytes) -> bytes:
    assert all(len(r) == size for r in recs)
    return b"".join(recs)


def test_a_1736_byte_table_reads_with_the_new_layout():
    data = table(1736, record(1736, 1), record(1736, 2), record(1736, 3))
    assert team_bin.layout_of(data).record_size == 1736


def test_a_1600_byte_table_reads_with_the_old_layout():
    data = table(1600, record(1600, 1), record(1600, 2))
    assert team_bin.layout_of(data).record_size == 1600


def test_a_table_of_neither_size_is_refused():
    with pytest.raises(team_bin.LayoutError):
        team_bin.layout_of(bytes(1700 * 3))


@pytest.mark.parametrize("size, abbr_off", [(1600, OLD_ABBR), (1736, NEW_ABBR)])
def test_teams_read_by_id_with_english_name_and_abbreviation(size, abbr_off):
    data = table(size, record(size, 101, b"Arsenal", b"ARS", abbr_off), record(size, 102, b"Aston Villa"))
    teams = team_bin.teams(data)
    assert [t.team_id for t in teams] == [101, 102]
    assert teams[0].name == "Arsenal" and teams[0].abbr == "ARS"
    assert teams[1].name == "Aston Villa" and teams[1].abbr == ""
    assert teams[1].offset == size


def test_a_rename_fills_every_language_slot_and_leaves_the_rest_alone():
    before = table(1736, record(1736, 101, b"Arsenal", b"ARS", NEW_ABBR), record(1736, 160, b"Manchester B"))
    data = bytearray(before)
    assert team_bin.rename(data, 160, "Manchester United") is True
    o = 1736
    for off in (116, NEW_SV, NEW_EN, 606, NEW_DE, 966, 1176, 1666):     # first, middle, the new two, last
        assert data[o + off:o + off + 70] == b"Manchester United".ljust(70, b"\0")
    assert data[:o] == before[:o]                                        # the other club untouched
    assert data[o:o + 116] == before[o:o + 116]                          # header untouched
    assert data[o + NEW_ABBR:o + NEW_ABBR + 10] == before[o + NEW_ABBR:o + NEW_ABBR + 10]
    assert team_bin.teams(bytes(data))[1].name == "Manchester United"


def test_a_rename_can_set_the_abbreviation():
    data = bytearray(table(1736, record(1736, 160, b"Manchester B", b"MCB", NEW_ABBR)))
    team_bin.rename(data, 160, "Manchester United", abbr="MUN")
    assert team_bin.teams(bytes(data))[0].abbr == "MUN"


def test_a_rename_in_the_old_layout_keeps_its_zero_tail():
    data = bytearray(table(1600, record(1600, 160, b"Manchester B")))
    team_bin.rename(data, 160, "Manchester United")
    assert data[1526:1596] == b"Manchester United".ljust(70, b"\0")    # en-2, the last slot
    assert data[1596:1600] == bytes(4)


def test_an_unknown_team_is_reported_not_written():
    before = table(1736, record(1736, 101, b"Arsenal"))
    data = bytearray(before)
    assert team_bin.rename(data, 999, "Nobody") is False
    assert bytes(data) == before


def test_a_name_too_long_for_a_slot_is_refused_not_truncated():
    data = bytearray(table(1736, record(1736, 101, b"Arsenal")))
    with pytest.raises(ValueError):
        team_bin.rename(data, 101, "x" * 70)
    with pytest.raises(ValueError):
        team_bin.rename(data, 101, "Arsenal", abbr="x" * 10)


@pytest.mark.parametrize("size", [1600, 1736])
def test_a_clean_table_round_trips_byte_exact(size):
    data = table(size, record(size, 101, b"Arsenal", b"ARS", OLD_ABBR if size == 1600 else NEW_ABBR),
                 record(size, 102, "Atlético".encode()))
    assert team_bin.prove_round_trip(data).record_size == size


def test_stale_bytes_behind_a_terminator_fail_the_proof():
    rec = bytearray(record(1736, 101, b"Arsenal"))
    rec[NEW_EN + 40] = 0x41                    # a tail an old 48-byte write would have left
    with pytest.raises(team_bin.RoundTripError):
        team_bin.prove_round_trip(bytes(rec))


def test_a_dirty_tail_in_the_old_layout_fails_the_proof():
    rec = bytearray(record(1600, 101, b"Arsenal"))
    rec[1599] = 1
    with pytest.raises(team_bin.RoundTripError):
        team_bin.prove_round_trip(bytes(rec))


GAME_TEAM_BIN = REPO / "build/tree_base/common/etc/pesdb/Team.bin"


@pytest.mark.skipif(not GAME_TEAM_BIN.exists(), reason="needs the game's Team.bin extracted to build/tree_base")
def test_the_games_team_bin_reads_and_round_trips():
    from vendor.sider import wesys
    data = wesys.unpack_wesys_payload(GAME_TEAM_BIN.read_bytes())
    lay = team_bin.prove_round_trip(data)
    by_id = {t.team_id: t for t in team_bin.teams(data)}
    if lay.record_size == 1736:                # build 27110419
        assert len(by_id) == 984
    assert by_id[101].name.startswith("Arsenal") and by_id[101].abbr == "ARS"   # dt200_rename may have run


def test_fit_cuts_a_long_name_to_the_slot_on_a_character_boundary():
    assert team_bin.fit("Arsenal") == "Arsenal"
    cut = team_bin.fit("é" * 40)                 # 80 bytes of two-byte characters
    assert cut == "é" * 34                       # 68 bytes: a 35th would need 70
    data = bytearray(table(1736, record(1736, 101, b"Arsenal")))
    assert team_bin.rename(data, 101, team_bin.fit("x" * 200))


def test_every_language_slot_reads_back_by_language():
    data = bytearray(table(1736, record(1736, 160, b"Manchester B")))
    team_bin.rename(data, 160, "Manchester United")
    names = team_bin.slot_names(bytes(data), team_bin.teams(bytes(data))[0])
    assert len(names) == 23 and names["en"] == names["hi"] == names["en-2"] == "Manchester United"
