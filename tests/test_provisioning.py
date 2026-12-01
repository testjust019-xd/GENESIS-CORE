import hashlib
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from genesis_core import provisioning as prov


class FakeResponse:
    def __init__(self, data: bytes):
        self._buffer = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data))}
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        return self._buffer.read(size)


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
    return buffer.getvalue()


def release_for(archive: bytes, digest: str | None = "auto") -> dict:
    asset = {
        "name": "llama-b9999-bin-ubuntu-x64.zip",
        "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b9999/llama-b9999-bin-ubuntu-x64.zip",
    }
    if digest == "auto":
        asset["digest"] = "sha256:" + hashlib.sha256(archive).hexdigest()
    elif digest:
        asset["digest"] = digest
    return {"tag_name": "b9999", "assets": [asset]}


def opener_for(release: dict, archive: bytes):
    def opener(request, timeout=0):
        url = request.full_url
        if url.startswith("https://api.github.com"):
            return FakeResponse(json.dumps(release).encode())
        return FakeResponse(archive)
    return opener


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PREFIX", raising=False)
    monkeypatch.setattr(prov.platform, "system", lambda: "Linux")
    monkeypatch.setattr(prov.platform, "machine", lambda: "x86_64")


def test_pick_engine_asset_prefers_cpu_build_for_platform():
    assets = [
        {"name": "llama-b1-bin-ubuntu-vulkan-x64.zip"},
        {"name": "llama-b1-bin-ubuntu-x64.zip"},
        {"name": "llama-b1-bin-ubuntu-arm64.zip"},
        {"name": "llama-b1-bin-macos-arm64.zip"},
        {"name": "llama-b1-bin-win-cpu-x64.zip"},
        {"name": "cudart-llama-bin-win-cuda-12.4-x64.zip"},
    ]
    assert prov.pick_engine_asset(assets, "Linux", "x86_64")["name"] == "llama-b1-bin-ubuntu-x64.zip"
    assert prov.pick_engine_asset(assets, "Linux", "aarch64")["name"] == "llama-b1-bin-ubuntu-arm64.zip"
    assert prov.pick_engine_asset(assets, "Darwin", "arm64")["name"] == "llama-b1-bin-macos-arm64.zip"
    assert prov.pick_engine_asset(assets, "Windows", "AMD64")["name"] == "llama-b1-bin-win-cpu-x64.zip"
    assert prov.pick_engine_asset(assets, "FreeBSD", "x86_64") is None


def test_install_engine_downloads_verifies_and_extracts():
    archive = make_zip({"build/bin/llama-server": b"binary", "build/bin/libllama.so": b"lib"})
    messages = []
    path = prov.install_engine(report=messages.append, opener=opener_for(release_for(archive), archive))
    assert path.endswith("llama-server")
    assert prov.find_installed_engine() == path
    assert (prov.engines_dir() / "b9999" / "build" / "bin" / "libllama.so").exists()
    assert any("Downloading" in line for line in messages)


def test_install_engine_rejects_checksum_mismatch():
    archive = make_zip({"bin/llama-server": b"binary"})
    release = release_for(archive, digest="sha256:" + "0" * 64)
    with pytest.raises(prov.ProvisionError, match="SHA-256"):
        prov.install_engine(report=lambda _: None, opener=opener_for(release, archive))
    assert prov.find_installed_engine() is None


def test_install_engine_rejects_path_traversal():
    archive = make_zip({"../evil.txt": b"x", "bin/llama-server": b"b"})
    with pytest.raises(prov.ProvisionError, match="unsafe path"):
        prov.install_engine(report=lambda _: None, opener=opener_for(release_for(archive), archive))


def make_tar(entries, name="llama-b9999-bin-ubuntu-x64.tar.gz"):
    """Build an in-memory .tar.gz. ``entries`` maps path -> bytes (regular file)
    or path -> ("link", target) for a symlink."""
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for path, data in entries.items():
            if isinstance(data, tuple) and data and data[0] == "link":
                info = tarfile.TarInfo(path)
                info.type = tarfile.SYMTYPE
                info.linkname = data[1]
                info.mode = 0o777
                bundle.addfile(info)
            else:
                info = tarfile.TarInfo(path)
                info.size = len(data)
                info.mode = 0o755
                bundle.addfile(info, io.BytesIO(data))
    buffer.seek(0)
    return buffer.getvalue()


def test_safe_extract_preserves_versioned_shared_library_symlinks(tmp_path):
    # Reproduces the llama.cpp layout: a real .so.1.0.0 plus the .so.1 SONAME
    # symlink that the dynamic loader needs. Skipping the symlink made
    # llama-server fail with "cannot open shared object file" (exit 127).
    archive = tmp_path / "engine.tar.gz"
    archive.write_bytes(make_tar({
        "bin/llama-server": b"ELF binary",
        "bin/libllama-common.so.1.0.0": b"shared lib bytes",
        "bin/libllama-common.so.1": ("link", "libllama-common.so.1.0.0"),
    }))
    dest = tmp_path / "out"
    dest.mkdir()
    prov._safe_extract(archive, dest)
    link = dest / "bin" / "libllama-common.so.1"
    assert link.is_symlink(), "versioned .so symlink must be preserved"
    assert link.resolve().name == "libllama-common.so.1.0.0"
    assert (dest / "bin" / "llama-server").read_bytes() == b"ELF binary"


def test_safe_extract_rejects_symlinks_that_escape_the_folder(tmp_path):
    archive = tmp_path / "evil.tar.gz"
    archive.write_bytes(make_tar({
        "bin/llama-server": b"b",
        "bin/escape": ("link", "../../etc/passwd"),
    }))
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(prov.ProvisionError, match="unsafe link"):
        prov._safe_extract(archive, dest)


def test_safe_extract_rejects_absolute_symlink_targets(tmp_path):
    archive = tmp_path / "evil.tar.gz"
    archive.write_bytes(make_tar({
        "bin/llama-server": b"b",
        "bin/abs": ("link", "/etc/passwd"),
    }))
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(prov.ProvisionError, match="unsafe link"):
        prov._safe_extract(archive, dest)


def test_downloads_are_limited_to_allow_listed_https_hosts():
    for url in ("http://github.com/a", "https://evil.example/a.zip"):
        with pytest.raises(prov.ProvisionError):
            prov._check_url(url)
    prov._check_url("https://github.com/ggml-org/llama.cpp/releases/x.zip")


def test_native_find_engine_uses_installed_engine(monkeypatch):
    from genesis_core import native_runtime

    archive = make_zip({"bin/llama-server": b"b"})
    path = prov.install_engine(report=lambda _: None, opener=opener_for(release_for(archive), archive))
    monkeypatch.setattr(native_runtime.shutil, "which", lambda name: None)
    assert native_runtime.find_engine(env={}) == path


def test_ensure_extra_reports_ready_installed_and_failed(monkeypatch):
    monkeypatch.setattr(prov, "extra_available", lambda extra: True)
    assert prov.ensure_extra("pro").status == "ready"

    state = {"available": False}
    monkeypatch.setattr(prov, "extra_available", lambda extra: state["available"])

    def ok(command, check):
        state["available"] = True
        assert command[1:4] == ["-m", "pip", "install"]
        return SimpleNamespace(returncode=0)

    assert prov.ensure_extra("pro", report=lambda _: None, runner=ok).status == "installed"
    state["available"] = False
    failed = prov.ensure_extra("pro", report=lambda _: None, runner=lambda c, check: SimpleNamespace(returncode=1))
    assert failed.status == "failed" and "pip install" in failed.detail
    with pytest.raises(ValueError):
        prov.ensure_extra("nope")


def test_searxng_is_skipped_without_docker(monkeypatch):
    monkeypatch.setattr(prov.shutil, "which", lambda name: None)
    step = prov.ensure_searxng()
    assert step.status == "skipped" and "Docker" in step.detail


def test_searxng_settings_enable_json_and_unique_secret():
    first, second = prov.searxng_settings_text(), prov.searxng_settings_text()
    assert "- json" in first and "limiter: false" in first
    assert first != second


def test_ollama_is_never_installed_only_started(monkeypatch):
    monkeypatch.setattr(prov, "ollama_reachable", lambda *a, **k: False)
    monkeypatch.setattr(prov.shutil, "which", lambda name: None)
    step = prov.ensure_ollama()
    assert step.status == "skipped" and "not installed" in step.detail


def test_auto_provision_can_be_disabled(monkeypatch):
    assert prov.auto_enabled({}) is True
    assert prov.auto_enabled({"GENESIS_AUTO_PROVISION": "0"}) is False
    monkeypatch.setenv("GENESIS_AUTO_PROVISION", "off")
    assert prov.startup_tasks() == []


def test_check_only_changes_nothing():
    steps = prov.provision_all(check_only=True)
    assert {s.name for s in steps} >= {"llama.cpp engine", "ollama", "searxng"}
    assert prov.find_installed_engine() is None


def test_install_engine_falls_back_to_an_older_release_with_the_linux_build():
    archive = make_zip({"build/bin/llama-server": b"binary"})
    unfinished = {"tag_name": "b10000", "assets": [{"name": "llama-b10000-bin-macos-arm64.tar.gz",
                                                    "browser_download_url": "https://github.com/x/mac.tar.gz"}]}
    complete = release_for(archive)
    inner = opener_for(complete, archive)

    def opener(request, timeout=0):
        if request.full_url.startswith("https://api.github.com"):
            return FakeResponse(json.dumps([unfinished, complete]).encode())
        return inner(request, timeout)

    path = prov.install_engine(report=lambda _: None, opener=opener)
    assert path.endswith("llama-server")
    assert (prov.engines_dir() / "b9999").exists()


def test_install_engine_error_mentions_how_many_releases_were_checked():
    only_mac = [{"tag_name": f"b{i}", "assets": [{"name": "llama-b1-bin-macos-arm64.zip"}]} for i in range(3)]

    def opener(request, timeout=0):
        return FakeResponse(json.dumps(only_mac).encode())

    with pytest.raises(prov.ProvisionError, match="3 most recent"):
        prov.install_engine(report=lambda _: None, opener=opener)
