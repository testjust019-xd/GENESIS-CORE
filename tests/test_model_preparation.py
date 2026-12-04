import hashlib
import io
import struct
import threading
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from genesis_core import cli, model_hub as hub
from genesis_core.model_manager import ModelDownloadManager, ModelManagerError
from genesis_core.web_models import DownloadRequest, VerifyRequest, build_router


def _pack_gguf_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def build_synthetic_gguf(
    arch: str = "llama",
    name: str = "TinyTest",
    context_length: int = 4096,
    file_type: int = 15,
    padding: int = 256,
) -> bytes:
    kvs = [
        (_pack_gguf_str("general.architecture"), struct.pack("<I", 8), _pack_gguf_str(arch)),
        (_pack_gguf_str("general.name"), struct.pack("<I", 8), _pack_gguf_str(name)),
        (_pack_gguf_str(f"{arch}.context_length"), struct.pack("<I", 4), struct.pack("<I", context_length)),
        (_pack_gguf_str("general.file_type"), struct.pack("<I", 4), struct.pack("<I", file_type)),
    ]
    header = b"GGUF" + struct.pack("<IQQ", 3, 12, len(kvs))
    body = b"".join(k + t + v for k, t, v in kvs)
    return header + body + (b"\x00" * padding)


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200, length: int | None = None):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_inspect_gguf_parses_metadata(tmp_path):
    gguf_bytes = build_synthetic_gguf(arch="qwen2", name="Qwen2.5-Test", context_length=8192, file_type=15)
    model_path = tmp_path / "qwen.gguf"
    model_path.write_bytes(gguf_bytes)

    info = hub.inspect_gguf(model_path)
    assert info.version == 3
    assert info.tensor_count == 12
    assert info.kv_count == 4
    assert info.architecture == "qwen2"
    assert info.name == "Qwen2.5-Test"
    assert info.context_length == 8192
    assert info.file_type == 15


def test_inspect_gguf_rejects_invalid_files(tmp_path):
    bad = tmp_path / "bad.gguf"
    bad.write_bytes(b"NOT_GGUF_DATA_123456")
    with pytest.raises(hub.HubError, match="not a GGUF"):
        hub.inspect_gguf(bad)

    short = tmp_path / "short.gguf"
    short.write_bytes(b"GGUF")
    with pytest.raises(hub.HubError, match="too small"):
        hub.inspect_gguf(short)


def test_prepare_model_verifies_sha256_and_engine(tmp_path, monkeypatch):
    gguf_bytes = build_synthetic_gguf()
    model_path = tmp_path / "test.gguf"
    model_path.write_bytes(gguf_bytes)
    expected = hashlib.sha256(gguf_bytes).hexdigest()

    monkeypatch.setattr("genesis_core.native_runtime.find_engine", lambda: "/usr/bin/llama-server")
    report = hub.prepare_model(model_path, expected_sha256=expected)
    assert report.ready is True
    assert report.gguf_valid is True
    assert report.sha256 == expected
    assert report.engine_available is True
    assert report.warnings == ()

    with pytest.raises(hub.HubError, match="SHA-256 mismatch"):
        hub.prepare_model(model_path, expected_sha256="0" * 64)


def test_download_retries_transient_errors_and_verifies_sha256(tmp_path):
    gguf_bytes = build_synthetic_gguf()
    expected = hashlib.sha256(gguf_bytes).hexdigest()
    model = hub.CATALOG[0]
    calls = {"n": 0}
    sleeps = []

    def flaky_opener(req, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise URLError("temporary dns blip")
        if calls["n"] == 2:
            raise HTTPError(req.full_url, 503, "busy", {}, None)
        return FakeResponse(gguf_bytes)

    events = []
    path = hub.download(
        model,
        directory=tmp_path,
        opener=flaky_opener,
        expected_sha256=expected,
        max_retries=3,
        backoff_base=0.1,
        sleep_fn=sleeps.append,
        on_event=events.append,
    )
    assert path.read_bytes() == gguf_bytes
    assert calls["n"] == 3
    assert sleeps == [0.1, 0.2]
    assert any(e["phase"] == "verifying" for e in events)
    assert events[-1]["phase"] == "ready"


def test_download_pause_preserves_partial_and_resumes(tmp_path):
    gguf_bytes = build_synthetic_gguf(padding=2048)
    model = hub.CATALOG[0]
    control = hub.DownloadControl()

    class PauseAfterFirstRead(io.BytesIO):
        def __init__(self, data: bytes):
            super().__init__(data)
            self.status = 200
            self.headers = {"Content-Length": str(len(data))}
            self._reads = 0

        def read(self, size: int = -1) -> bytes:
            self._reads += 1
            chunk = super().read(512)
            if self._reads >= 1:
                control.pause()
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

    with pytest.raises(hub.DownloadPaused):
        hub.download(model, directory=tmp_path, opener=lambda r, timeout: PauseAfterFirstRead(gguf_bytes), control=control)

    part = tmp_path / (Path(model.filename).name + ".part")
    assert part.exists() and part.stat().st_size == 512

    control.resume()
    seen_ranges = []

    def resume_opener(req, timeout):
        seen_ranges.append(req.headers.get("Range"))
        return FakeResponse(gguf_bytes[512:], status=206)

    final = hub.download(model, directory=tmp_path, opener=resume_opener, control=control)
    assert seen_ranges == ["bytes=512-"]
    assert final.read_bytes() == gguf_bytes


def test_model_download_manager_lifecycle_and_persistence(tmp_path, monkeypatch):
    gguf_bytes = build_synthetic_gguf(arch="llama", context_length=4096)
    db_path = tmp_path / "genesis.db"
    models_dir = tmp_path / "models"
    monkeypatch.setattr("genesis_core.native_runtime.find_engine", lambda: None)

    mgr = ModelDownloadManager(database_path=db_path, models_directory=models_dir)
    job = mgr.start_download(
        "qwen2.5-0.5b",
        opener=lambda req, timeout: FakeResponse(gguf_bytes),
        strict_gguf=True,
        run_async=False,
    )
    assert job["status"] == "ready"
    assert job["progress_pct"] == 100.0
    assert job["actual_sha256"] == hashlib.sha256(gguf_bytes).hexdigest()
    assert job["metadata"]["gguf"]["architecture"] == "llama"
    assert job["metadata"]["gguf"]["context_length"] == 4096

    # Persisted across manager instances
    mgr2 = ModelDownloadManager(database_path=db_path, models_directory=models_dir)
    loaded = mgr2.get_job(job["id"])
    assert loaded is not None and loaded["status"] == "ready"

    verified = mgr2.verify_installed(job["filename"], expected_sha256=job["actual_sha256"])
    assert verified["gguf_valid"] is True

    assert mgr2.delete_job(job["id"], remove_files=True) is True
    assert mgr2.get_job(job["id"]) is None
    assert not (models_dir / job["filename"]).exists()


def test_model_download_manager_pause_and_resume_async(tmp_path, monkeypatch):
    gguf_bytes = build_synthetic_gguf(padding=4096)
    db_path = tmp_path / "genesis.db"
    models_dir = tmp_path / "models"
    monkeypatch.setattr("genesis_core.native_runtime.find_engine", lambda: "/usr/bin/llama-server")

    first_chunk_written = threading.Event()

    class SlowResponse:
        def __init__(self, data: bytes):
            self._buf = io.BytesIO(data)
            self.status = 200
            self.headers = {"Content-Length": str(len(data))}

        def read(self, size: int = -1) -> bytes:
            chunk = self._buf.read(256)
            if chunk:
                first_chunk_written.set()
                threading.Event().wait(0.02)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._buf.close()

    mgr = ModelDownloadManager(database_path=db_path, models_directory=models_dir)
    job = mgr.start_download("qwen2.5-0.5b", opener=lambda req, timeout: SlowResponse(gguf_bytes), run_async=True)
    assert first_chunk_written.wait(timeout=2.0)
    mgr.pause(job["id"])
    paused = mgr.wait(job["id"], timeout=3.0)
    assert paused is not None and paused["status"] == "paused"

    resumed = mgr.resume(
        job["id"],
        strict_gguf=True,
        opener=lambda req, timeout: FakeResponse(
            gguf_bytes[int(req.headers["Range"].split("=")[1].rstrip("-")):], status=206
        ),
        run_async=False,
    )
    assert resumed["status"] == "ready"
    assert (models_dir / resumed["filename"]).read_bytes() == gguf_bytes


def test_web_models_api_and_cli(tmp_path, monkeypatch, capsys):
    fastapi = pytest.importorskip("fastapi")
    gguf_bytes = build_synthetic_gguf()
    db_path = tmp_path / "genesis.db"
    models_dir = tmp_path / "models"
    model_path = models_dir / "custom.gguf"
    models_dir.mkdir(parents=True, exist_ok=True)
    model_path.write_bytes(gguf_bytes)
    monkeypatch.setattr("genesis_core.native_runtime.find_engine", lambda: "/usr/bin/llama-server")

    mgr = ModelDownloadManager(database_path=db_path, models_directory=models_dir)
    router = build_router(mgr)
    routes = {(next(iter(r.methods)), r.path): r.endpoint for r in router.routes}

    data = routes[("GET", "/api/models/catalog")]()
    assert len(data["catalog"]) == len(hub.CATALOG)
    assert data["installed"][0]["filename"] == "custom.gguf"

    with pytest.raises(fastapi.HTTPException) as bad_dl:
        routes[("POST", "/api/models/download")](DownloadRequest(spec="not-a-model"))
    assert bad_dl.value.status_code == 422

    with pytest.raises(fastapi.HTTPException) as missing:
        routes[("GET", "/api/models/jobs/{job_id}")](job_id="doesnotexist")
    assert missing.value.status_code == 404

    verified = routes[("POST", "/api/models/verify")](VerifyRequest(filename="custom.gguf"))
    assert verified["report"]["gguf_valid"] is True

    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    assert cli.main(["model", "verify", str(model_path)]) == 0
    out = capsys.readouterr().out
    assert "Verified custom.gguf" in out
    assert cli.main(["model", "jobs"]) == 0
