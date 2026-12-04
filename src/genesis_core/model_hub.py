"""Native model management: pick, download and list GGUF models without Ollama.

GENESIS downloads open-weight GGUF files straight from Hugging Face into
``$GENESIS_HOME/models`` using only the standard library. Downloads are
resumable, size-checked and refuse to start when disk space is short.
Running the model is handled by :mod:`genesis_core.native_runtime`.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

GB = 1024 ** 3
ALLOWED_HOSTS = {"huggingface.co", "hf.co"}
TRANSIENT_HTTP_CODES = {408, 429, 500, 502, 503, 504}


class HubError(RuntimeError):
    """Raised when a model cannot be selected or downloaded."""


class DownloadPaused(HubError):
    """Raised when an active download is paused by the user."""


class DownloadCancelled(HubError):
    """Raised when an active download is cancelled by the user."""


class DownloadControl:
    """Thread-safe pause/cancel controller for resumable model downloads."""

    def __init__(self) -> None:
        self._pause = threading.Event()
        self._cancel = threading.Event()

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def is_paused(self) -> bool:
        return self._pause.is_set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise DownloadCancelled("Download cancelled; partial progress was saved.")
        if self._pause.is_set():
            raise DownloadPaused("Download paused; partial progress was saved.")


@dataclass(frozen=True)
class CatalogModel:
    key: str
    title: str
    repo: str
    filename: str
    size_gb: float
    min_ram_gb: float
    note: str = ""
    sha256: str | None = None

    @property
    def url(self) -> str:
        return hf_url(self.repo, self.filename)


# Small, widely used instruct models in Q4_K_M quantisation (single-file GGUF).
CATALOG: tuple[CatalogModel, ...] = (
    CatalogModel("qwen2.5-0.5b", "Qwen2.5 0.5B Instruct", "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
                 "qwen2.5-0.5b-instruct-q4_k_m.gguf", 0.4, 1.5, "tiny · any phone"),
    CatalogModel("qwen2.5-1.5b", "Qwen2.5 1.5B Instruct", "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
                 "qwen2.5-1.5b-instruct-q4_k_m.gguf", 1.1, 3.0, "light · good for phones"),
    CatalogModel("qwen2.5-3b", "Qwen2.5 3B Instruct", "Qwen/Qwen2.5-3B-Instruct-GGUF",
                 "qwen2.5-3b-instruct-q4_k_m.gguf", 2.1, 5.0, "balanced"),
    CatalogModel("llama3.2-3b", "Llama 3.2 3B Instruct", "bartowski/Llama-3.2-3B-Instruct-GGUF",
                 "Llama-3.2-3B-Instruct-Q4_K_M.gguf", 2.0, 5.0, "balanced"),
    CatalogModel("qwen2.5-7b", "Qwen2.5 7B Instruct", "bartowski/Qwen2.5-7B-Instruct-GGUF",
                 "Qwen2.5-7B-Instruct-Q4_K_M.gguf", 4.7, 9.0, "strong · needs ~8 GB RAM"),
    CatalogModel("lfm2.5-1.2b", "LFM2.5 1.2B Instruct", "LiquidAI/LFM2.5-1.2B-Instruct-GGUF",
                 "LFM2.5-1.2B-Instruct-Q4_K_M.gguf", 0.7, 2.5, "recent · small and fast"),
)


def hf_url(repo: str, filename: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/main/{filename}"


def models_dir(home: Path | None = None) -> Path:
    home = home or Path(os.environ.get("GENESIS_HOME", Path.home() / ".genesis"))
    return home / "models"


def recommend(memory_total_bytes: int | None) -> CatalogModel:
    """Largest catalogue model whose RAM requirement fits; smallest when unknown."""
    if not memory_total_bytes:
        return CATALOG[0]
    ram_gb = memory_total_bytes / GB
    fitting = [m for m in CATALOG if m.min_ram_gb <= ram_gb]
    return max(fitting, key=lambda m: m.size_gb) if fitting else CATALOG[0]


def resolve_spec(spec: str) -> CatalogModel:
    """Resolve a catalogue number/key or ``hf:owner/repo/file.gguf`` to a model."""
    spec = spec.strip()
    if spec.isdigit() and 1 <= int(spec) <= len(CATALOG):
        return CATALOG[int(spec) - 1]
    for model in CATALOG:
        if spec.lower() == model.key:
            return model
    if spec.lower().startswith("hf:"):
        parts = spec[3:].split("/")
        if len(parts) >= 3 and parts[-1].lower().endswith(".gguf"):
            repo = "/".join(parts[:2])
            filename = "/".join(parts[2:])
            if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and ".." not in filename:
                return CatalogModel(spec[3:], filename, repo, filename, 0.0, 0.0, "custom")
    raise HubError("Unknown model. Use a number or key from the list, or hf:owner/repo/file.gguf.")


def installed_models(directory: Path | None = None) -> list[Path]:
    directory = directory or models_dir()
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.glob("*.gguf") if p.is_file())


def _check_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise HubError("Models can only be downloaded over HTTPS from huggingface.co.")


def format_size(value: float) -> str:
    return f"{value / GB:.2f} GB" if value >= GB else f"{value / 1024 ** 2:.0f} MB"


def compute_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute the hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class GGUFInfo:
    """Parsed GGUF binary header and selected metadata."""

    version: int
    tensor_count: int
    kv_count: int
    file_size: int
    architecture: str | None = None
    name: str | None = None
    context_length: int | None = None
    file_type: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "tensor_count": self.tensor_count,
            "kv_count": self.kv_count,
            "file_size": self.file_size,
            "architecture": self.architecture,
            "name": self.name,
            "context_length": self.context_length,
            "file_type": self.file_type,
            "metadata": dict(self.metadata),
        }


_GGUF_FIXED_SIZES: dict[int, tuple[str, int]] = {
    0: ("<B", 1),
    1: ("<b", 1),
    2: ("<H", 2),
    3: ("<h", 2),
    4: ("<I", 4),
    5: ("<i", 4),
    6: ("<f", 4),
    7: ("<?", 1),
    10: ("<Q", 8),
    11: ("<q", 8),
    12: ("<d", 8),
}


def _read_gguf_len(handle: Any, version: int) -> int:
    fmt, size = ("<I", 4) if version == 1 else ("<Q", 8)
    raw = handle.read(size)
    if len(raw) != size:
        raise HubError("Truncated GGUF header.")
    return int(struct.unpack(fmt, raw)[0])


def _read_gguf_str(handle: Any, version: int, max_len: int = 65536) -> str | None:
    length = _read_gguf_len(handle, version)
    if length > max_len:
        handle.seek(length, os.SEEK_CUR)
        return None
    raw = handle.read(length)
    if len(raw) != length:
        raise HubError("Truncated GGUF string.")
    return raw.decode("utf-8", errors="replace")


def inspect_gguf(path: Path, max_kv: int = 256) -> GGUFInfo:
    """Inspect a GGUF file header and extract core model metadata."""
    path = Path(path)
    if not path.is_file():
        raise HubError(f"Model file not found: {path}")
    file_size = path.stat().st_size
    if file_size < 16:
        raise HubError("File is too small to be a valid GGUF model.")

    with open(path, "rb") as handle:
        magic = handle.read(4)
        if magic != b"GGUF":
            raise HubError("File is not a GGUF model.")
        raw_ver = handle.read(4)
        if len(raw_ver) != 4:
            raise HubError("Truncated GGUF version.")
        version = int(struct.unpack("<I", raw_ver)[0])
        if version not in {1, 2, 3}:
            raise HubError(f"Unsupported GGUF version: {version}")
        if version == 1:
            raw_counts = handle.read(8)
            if len(raw_counts) != 8:
                raise HubError("Truncated GGUF v1 header.")
            tensor_count, kv_count = struct.unpack("<II", raw_counts)
        else:
            raw_counts = handle.read(16)
            if len(raw_counts) != 16:
                raise HubError("Truncated GGUF header.")
            tensor_count, kv_count = struct.unpack("<QQ", raw_counts)

        metadata: dict[str, Any] = {}
        try:
            for _ in range(min(kv_count, max_kv)):
                key = _read_gguf_str(handle, version)
                raw_type = handle.read(4)
                if len(raw_type) != 4:
                    break
                vtype = int(struct.unpack("<I", raw_type)[0])
                if vtype == 8:  # string
                    val = _read_gguf_str(handle, version)
                    if key is not None and val is not None:
                        metadata[key] = val
                elif vtype in _GGUF_FIXED_SIZES:
                    fmt, size = _GGUF_FIXED_SIZES[vtype]
                    raw_val = handle.read(size)
                    if len(raw_val) != size:
                        break
                    if key is not None:
                        metadata[key] = struct.unpack(fmt, raw_val)[0]
                elif vtype == 9:  # array
                    raw_elem = handle.read(4)
                    if len(raw_elem) != 4:
                        break
                    elem_type = int(struct.unpack("<I", raw_elem)[0])
                    count = _read_gguf_len(handle, version)
                    if elem_type in _GGUF_FIXED_SIZES:
                        _, elem_size = _GGUF_FIXED_SIZES[elem_type]
                        handle.seek(elem_size * count, os.SEEK_CUR)
                    elif elem_type == 8 and count <= 4096:
                        for _ in range(count):
                            _read_gguf_str(handle, version)
                    else:
                        break
                else:
                    break
        except (HubError, OSError, struct.error):
            # Best-effort metadata extraction; header was already validated.
            pass

    arch = metadata.get("general.architecture")
    arch_str = str(arch) if isinstance(arch, str) and arch else None
    name = metadata.get("general.name")
    name_str = str(name) if isinstance(name, str) and name else None
    ctx = metadata.get(f"{arch_str}.context_length") if arch_str else None
    ctx_int = int(ctx) if isinstance(ctx, int) else None
    ftype = metadata.get("general.file_type")
    ftype_int = int(ftype) if isinstance(ftype, int) else None

    return GGUFInfo(
        version=version,
        tensor_count=int(tensor_count),
        kv_count=int(kv_count),
        file_size=file_size,
        architecture=arch_str,
        name=name_str,
        context_length=ctx_int,
        file_type=ftype_int,
        metadata=metadata,
    )


@dataclass(frozen=True)
class PreparedModelReport:
    """Result of verifying and preparing a downloaded local GGUF model."""

    path: Path
    filename: str
    file_size: int
    sha256: str | None
    gguf_valid: bool
    gguf: GGUFInfo | None
    engine_available: bool
    engine_path: str | None
    ready: bool
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "filename": self.filename,
            "file_size": self.file_size,
            "sha256": self.sha256,
            "gguf_valid": self.gguf_valid,
            "gguf": self.gguf.to_dict() if self.gguf else None,
            "engine_available": self.engine_available,
            "engine_path": self.engine_path,
            "ready": self.ready,
            "warnings": list(self.warnings),
        }


def prepare_model(
    path: Path,
    expected_sha256: str | None = None,
    compute_hash: bool = True,
    check_engine: bool = True,
    strict_gguf: bool = True,
) -> PreparedModelReport:
    """Verify integrity (GGUF + optional SHA-256) and runtime readiness of a model."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise HubError(f"Model file missing or empty: {path}")

    warnings: list[str] = []
    gguf_info: GGUFInfo | None = None
    gguf_valid = False
    try:
        gguf_info = inspect_gguf(path)
        gguf_valid = True
    except HubError as exc:
        if strict_gguf:
            raise
        with open(path, "rb") as handle:
            if handle.read(4) != b"GGUF":
                raise
        warnings.append(str(exc))

    actual_sha256: str | None = None
    if compute_hash or expected_sha256:
        actual_sha256 = compute_sha256(path)
        if expected_sha256 and actual_sha256.lower() != expected_sha256.strip().lower():
            raise HubError(
                f"SHA-256 mismatch for {path.name}: expected {expected_sha256.lower()}, got {actual_sha256.lower()}."
            )

    engine_path: str | None = None
    engine_available = False
    if check_engine:
        from genesis_core.native_runtime import find_engine

        engine_path = find_engine()
        engine_available = engine_path is not None
        if not engine_available:
            warnings.append("llama-server engine not found yet; run setup or install llama.cpp to run inference.")

    return PreparedModelReport(
        path=path,
        filename=path.name,
        file_size=path.stat().st_size,
        sha256=actual_sha256,
        gguf_valid=gguf_valid,
        gguf=gguf_info,
        engine_available=engine_available,
        engine_path=engine_path,
        ready=gguf_valid or bool(warnings),
        warnings=tuple(warnings),
    )


def _emit_event(on_event: Callable[[dict[str, Any]], None] | None, **payload: Any) -> None:
    if on_event is not None:
        on_event(payload)


def download(model: CatalogModel, directory: Path | None = None,
             progress: Callable[[int, int], None] | None = None,
             opener: Callable[..., object] = urlopen, timeout: float = 30.0,
             control: DownloadControl | None = None,
             expected_sha256: str | None = None,
             max_retries: int = 3,
             backoff_base: float = 0.5,
             sleep_fn: Callable[[float], None] = time.sleep,
             on_event: Callable[[dict[str, Any]], None] | None = None) -> Path:
    """Download ``model`` (resuming a partial file with retries). Returns the final path."""
    directory = directory or models_dir()
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / Path(model.filename).name
    sha_target = expected_sha256 or model.sha256
    if final.exists() and final.stat().st_size > 0:
        if sha_target and compute_sha256(final).lower() != sha_target.strip().lower():
            raise HubError(f"Installed model {final.name} failed SHA-256 verification.")
        _emit_event(on_event, phase="ready", done=final.stat().st_size, total=final.stat().st_size,
                    speed_bps=0.0, eta_seconds=0.0)
        return final
    _check_url(model.url)
    part = final.with_suffix(final.suffix + ".part")

    attempts = max(1, max_retries + 1)
    total = 0
    done = 0
    started = time.monotonic()

    for attempt in range(1, attempts + 1):
        if control:
            control.check()
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": "genesis-core"}
        if have:
            headers["Range"] = f"bytes={have}-"
        _emit_event(on_event, phase="connecting", done=have, total=total, attempt=attempt)
        try:
            response = opener(Request(model.url, headers=headers), timeout=timeout)
        except HTTPError as exc:
            if exc.code == 416 and have:  # partial already complete
                done = have
                total = have
                break
            if exc.code in {401, 403}:
                raise HubError("This model requires a Hugging Face login/licence and cannot be downloaded anonymously.") from exc
            if exc.code == 404:
                raise HubError(f"Model file not found on Hugging Face: {model.repo}/{model.filename}") from exc
            if exc.code in TRANSIENT_HTTP_CODES and attempt < attempts:
                sleep_fn(backoff_base * (2 ** (attempt - 1)))
                continue
            raise HubError(f"Download failed: HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            if attempt < attempts:
                sleep_fn(backoff_base * (2 ** (attempt - 1)))
                continue
            raise HubError(f"Cannot reach Hugging Face: {exc}") from exc

        with response:
            status = getattr(response, "status", 200)
            length = int(response.headers.get("Content-Length") or 0)
            if status == 206:
                total = have + length
            else:  # server ignored Range: start over
                have, total = 0, length
            needed = max(total - have, 0)
            free = shutil.disk_usage(directory).free
            if needed and free < needed + 256 * 1024 ** 2:
                raise HubError(f"Not enough disk space: need {format_size(needed)}, free {format_size(free)}.")
            mode = "ab" if have else "wb"
            done = have
            attempt_start = time.monotonic()
            attempt_bytes = 0
            try:
                with open(part, mode) as handle:
                    while True:
                        if control:
                            control.check()
                        chunk = response.read(1024 * 256)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        attempt_bytes += len(chunk)
                        if progress:
                            progress(done, total)
                        if on_event:
                            elapsed = max(time.monotonic() - attempt_start, 0.001)
                            speed = attempt_bytes / elapsed
                            eta = (total - done) / speed if (total > done and speed > 0) else None
                            _emit_event(on_event, phase="downloading", done=done, total=total,
                                        speed_bps=speed, eta_seconds=eta, attempt=attempt)
            except (DownloadPaused, DownloadCancelled):
                raise
            except (URLError, TimeoutError, OSError) as exc:
                if attempt < attempts:
                    sleep_fn(backoff_base * (2 ** (attempt - 1)))
                    continue
                raise HubError(f"Download interrupted ({exc}). Run the same command again to resume.") from exc

        if total and done != total:
            if attempt < attempts:
                sleep_fn(backoff_base * (2 ** (attempt - 1)))
                continue
            raise HubError("Download incomplete. Run the same command again to resume.")
        break

    _emit_event(on_event, phase="verifying", done=done, total=total, speed_bps=0.0, eta_seconds=0.0)
    with open(part, "rb") as handle:
        if handle.read(4) != b"GGUF":
            part.unlink(missing_ok=True)
            raise HubError("Downloaded file is not a GGUF model.")
    if sha_target:
        actual = compute_sha256(part)
        if actual.lower() != sha_target.strip().lower():
            part.unlink(missing_ok=True)
            raise HubError(f"SHA-256 verification failed: expected {sha_target.lower()}, got {actual.lower()}.")
    part.replace(final)
    _emit_event(on_event, phase="ready", done=final.stat().st_size, total=final.stat().st_size,
                speed_bps=done / max(time.monotonic() - started, 0.001), eta_seconds=0.0)
    return final


def progress_bar(done: int, total: int, started: float, width: int = 24) -> str:
    """One-line progress text: bar, percent, size and speed."""
    elapsed = max(time.monotonic() - started, 0.001)
    speed = done / elapsed
    if total:
        frac = min(done / total, 1.0)
        filled = int(frac * width)
        bar = "█" * filled + "░" * (width - filled)
        return f"{bar} {frac * 100:5.1f}%  {format_size(done)}/{format_size(total)}  {format_size(speed)}/s"
    return f"{format_size(done)}  {format_size(speed)}/s"
