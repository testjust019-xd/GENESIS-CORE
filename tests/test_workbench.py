from pathlib import Path

from genesis_core.workbench import _safe_entries, visible_lines


def test_visible_lines_formats_roles_and_wraps_long_messages():
    lines = visible_lines([
        {"role": "user", "content": "Build a tiny app"},
        {"role": "assistant", "content": "A" * 80},
        {"role": "system", "content": "hidden context"},
    ], width=24)
    assert lines[0] == "YOU"
    assert any(line.startswith("GENESIS") for line in lines)
    assert all(len(line) <= 24 for line in lines)
    assert not any("hidden context" in line for line in lines)


def test_workspace_entries_are_sorted_directories_first_and_confined(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "z.py").write_text("pass", encoding="utf-8")
    folder = root / "src"
    folder.mkdir()
    entries = _safe_entries(root, Path("."))
    assert [item.name for item in entries] == ["src", "z.py"]

    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "escape").symlink_to(outside, target_is_directory=True)
    assert _safe_entries(root, Path("escape")) == []
