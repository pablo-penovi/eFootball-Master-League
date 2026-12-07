"""cpk_patch against a hashed dt200 (build 27110419+): trees use paths, the archive uses digests.

Needs the installed game's dt200; skipped without it."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
import cpk_patch  # noqa: E402

try:
    from steam_paths import game_cpk_dir
    GAME_DT200 = game_cpk_dir() / "dt200_console_all.cpk"
except Exception:  # no Steam install on this machine
    GAME_DT200 = None

PLAYER = "2cc69818f6676c0264d85501a13be54971ac165a28e7c633026df1c761a687f7"
ASSIGNMENT = "073f0e1ea7684bfc98ddc24b599502d6673881b0d1b62873b1e08ff9b386011b"

pytestmark = pytest.mark.skipif(
    GAME_DT200 is None or not GAME_DT200.exists()
    or cpk_patch.load(GAME_DT200).get(PLAYER) is None,
    reason="needs the game's hashed dt200 (build 27110419 or later)")


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    out = tmp_path_factory.mktemp("tree")
    cpk_patch.extract(GAME_DT200, out)
    return out


def test_extract_writes_the_pesdb_tables_at_their_paths(tree):
    archive = cpk_patch.load(GAME_DT200)
    for rel, digest in (("common/etc/pesdb/Player.bin", PLAYER),
                        ("common/etc/pesdb/PlayerAssignment.bin", ASSIGNMENT)):
        assert (tree / rel).read_bytes() == archive.read(digest)
    assert not (tree / PLAYER).exists()


def test_find_takes_a_path_or_a_bare_file_name():
    archive = cpk_patch.load(GAME_DT200)
    assert cpk_patch.find(archive, "common/etc/pesdb/Player.bin").path == PLAYER
    assert cpk_patch.find(archive, "PlayerAssignment.bin").path == ASSIGNMENT


def test_an_edit_at_a_path_patches_the_hashed_entry(tree):
    archive = cpk_patch.load(GAME_DT200)
    pa = tree / "common/etc/pesdb/PlayerAssignment.bin"
    original = pa.read_bytes()
    try:
        pa.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        changes = cpk_patch.tree_changes(archive, tree)
        assert list(changes) == [ASSIGNMENT]
        out = cpk_patch.patch_bytes(archive.data, changes)
        assert cpk_patch._cpk.Cpk(out).read(ASSIGNMENT) == pa.read_bytes()
    finally:
        pa.write_bytes(original)


def test_a_path_the_archive_lacks_is_still_refused(tree):
    stray = tree / "common/etc/pesdb/NotATable.bin"
    stray.write_bytes(b"x")
    try:
        with pytest.raises(cpk_patch.CpkPatchError, match="cannot add files"):
            cpk_patch.tree_changes(cpk_patch.load(GAME_DT200), tree)
    finally:
        stray.unlink()
