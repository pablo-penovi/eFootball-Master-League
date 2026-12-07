"""dt200 build 27110419+ names every file by a digest of its path (issue #3)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import dt200_names  # noqa: E402

# Digests read out of the game's dt200 (build 27110419) and identified by decrypted content.
PLAYER = "2cc69818f6676c0264d85501a13be54971ac165a28e7c633026df1c761a687f7"
ASSIGNMENT = "073f0e1ea7684bfc98ddc24b599502d6673881b0d1b62873b1e08ff9b386011b"
TEAM = "8f461108fb293574e04a32eb0046b5e629828ad25019dd1a2cc23eda58658e97"


def test_hashed_name_matches_the_games_digests():
    assert dt200_names.hashed_name("common/etc/pesdb/Player.bin") == PLAYER
    assert dt200_names.hashed_name("common/etc/pesdb/PlayerAssignment.bin") == ASSIGNMENT
    assert dt200_names.hashed_name("common/etc/pesdb/Team.bin") == TEAM


def test_a_hashed_archive_reads_back_as_paths():
    names = dt200_names.NameMap([PLAYER, TEAM], paths=["common/etc/pesdb/Player.bin"])
    assert names.logical(PLAYER) == "common/etc/pesdb/Player.bin"
    assert names.logical(TEAM) == TEAM            # no path known: stays a digest
    assert names.unmapped() == [TEAM]


def test_a_tree_path_finds_its_hashed_entry_without_the_path_list():
    names = dt200_names.NameMap([PLAYER, TEAM], paths=[])
    assert names.archive_name("common/etc/pesdb/Team.bin") == TEAM
    assert names.archive_name("Common\\Etc\\Pesdb\\TEAM.BIN") == TEAM
    assert names.archive_name(TEAM) == TEAM       # an unmapped file extracted under its digest
    assert names.archive_name("common/etc/pesdb/Derby.bin") is None


def test_a_plain_path_archive_passes_through():
    names = dt200_names.NameMap(["common/etc/pesdb/Team.bin"], paths=[])
    assert names.logical("common/etc/pesdb/Team.bin") == "common/etc/pesdb/Team.bin"
    assert names.archive_name("COMMON/etc/pesdb/team.bin") == "common/etc/pesdb/Team.bin"
    assert names.unmapped() == []


def test_the_stored_path_list_names_every_file_play_match_touches():
    paths = set(dt200_names.known_paths())
    for needed in ("common/etc/pesdb/Player.bin",
                   "common/etc/pesdb/PlayerAssignment.bin",
                   "common/etc/pesdb/Team.bin",
                   "common/etc/pesdb/Tactics.bin",
                   "common/etc/pesdb/TacticsFormation.bin",
                   "common/etc/pesdb/Derby.bin",
                   "common/etc/appearance/PlayerAppearance.bin",
                   "common/etc/uniform/team/173/173_DEF_1st.bin",
                   "common/etc/uniform/team/173/173_DEF_2nd.bin",
                   "common/etc/uniform/team/173/173_DEF_GK1st.bin"):
        assert needed in paths
