import pytest

from genesis_core import workspace_view as wv


@pytest.fixture
def root(tmp_path):
    ws = tmp_path / "ws"
    (ws / "notes").mkdir(parents=True)
    (ws / "a.py").write_text("print(1)\n", encoding="utf-8")
    (ws / "notes" / "n.txt").write_text("hi\n", encoding="utf-8")
    return ws


def test_tree_lists_dirs_first_with_relative_paths(root):
    data = wv.tree(root, "")
    assert [e["name"] for e in data["entries"]] == ["notes", "a.py"]
    assert wv.tree(root, "notes")["entries"][0]["path"] == "notes/n.txt"


def test_paths_cannot_escape_the_workspace(root, tmp_path):
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    for bad in ("../secret.txt", "/../secret.txt", "notes/../../secret.txt"):
        with pytest.raises(wv.WorkspaceError) as err:
            wv.read_file(root, bad)
        assert err.value.status == 403
    (root / "leak").symlink_to(tmp_path, target_is_directory=True)
    assert all(e["name"] != "leak" for e in wv.tree(root, "")["entries"])
    with pytest.raises(wv.WorkspaceError):
        wv.read_file(root, "leak/secret.txt")


def test_read_file_limits_and_binary(root):
    assert wv.read_file(root, "a.py")["content"] == "print(1)\n"
    (root / "b.bin").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(wv.WorkspaceError) as err:
        wv.read_file(root, "b.bin")
    assert err.value.status == 415
    (root / "big.txt").write_text("x" * (wv.MAX_FILE_BYTES + 1), encoding="utf-8")
    with pytest.raises(wv.WorkspaceError) as err:
        wv.read_file(root, "big.txt")
    assert err.value.status == 413
    with pytest.raises(wv.WorkspaceError) as err:
        wv.read_file(root, "missing.txt")
    assert err.value.status == 404


def test_diff_for_new_and_modified_files(root):
    new = wv.diff(root, "fresh.txt", "a\nb\n")
    assert new["is_new"] and [l["kind"] for l in new["lines"]].count("add") == 2
    mod = wv.diff(root, "a.py", "print(2)\n")
    kinds = [l["kind"] for l in mod["lines"]]
    assert "del" in kinds and "add" in kinds and not mod["is_new"]
    assert wv.diff(root, "a.py", "print(1)\n")["unchanged"] is True
    with pytest.raises(wv.WorkspaceError):
        wv.diff(root, "../x", "y")
