"""Detect, download and start the external tools GENESIS relies on.

Every step is explicit and reported: GENESIS prints what it is doing, downloads only from
allow-listed HTTPS hosts, verifies the published SHA-256 digest when one exists, and never
runs a downloaded installer script. Set ``GENESIS_AUTO_PROVISION=0`` to disable the
automatic steps (``genesis provision`` still works when you run it yourself).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePath
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

# llama.cpp publishes a release per commit and uploads builds progressively, so the newest release can
# still be missing the Linux build: look through the recent ones for the first that has our platform.
LLAMA_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"
ALLOWED_DOWNLOAD_HOSTS = {
    "api.github.com", "github.com", "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
GPU_WORDS = ("cuda", "vulkan", "rocm", "hip", "sycl", "openvino", "kompute", "opencl", "cudart")
EXTRA_PACKAGES = {
    "web": ["fastapi>=0.110", "uvicorn[standard]>=0.27"],
    "documents": ["pypdf>=5"],
    "pro": ["prompt_toolkit>=3.0"],
    "hardware": ["psutil>=5.9"],
}
EXTRA_MODULES = {"web": "fastapi", "documents": "pypdf", "pro": "prompt_toolkit", "hardware": "psutil"}
SEARXNG_PORT = 8888
SEARXNG_CONTAINER = "genesis-searxng"

Report = Callable[[str], None]


class ProvisionError(RuntimeError):
    """A tool could not be installed or started; the message says what to do next."""


@dataclass
class Step:
    name: str
    status: str  # ready | started | installed | skipped | failed
    detail: str = ""


def auto_enabled(env: dict[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("GENESIS_AUTO_PROVISION", "1").strip().lower() not in {"0", "false", "no", "off"}


def genesis_home() -> Path:
    return Path(os.environ.get("GENESIS_HOME", Path.home() / ".genesis"))


def engines_dir() -> Path:
    return genesis_home() / "engines"


def is_termux(env: dict[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return "com.termux" in env.get("PREFIX", "") and shutil.which("pkg") is not None


# --------------------------------------------------------------------------- downloads
def _check_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS:
        raise ProvisionError(f"Refusing to download from {parsed.hostname or url}: host is not allow-listed.")


def _fetch_json(url: str, opener=urlopen) -> dict:
    _check_url(url)
    request = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "genesis-core"})
    try:
        with opener(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except (URLError, OSError, ValueError, TimeoutError) as exc:
        raise ProvisionError(f"Could not reach GitHub ({exc}). Check your connection and retry.") from exc


def _download(url: str, target: Path, progress: Callable[[int, int], None] | None = None, opener=urlopen) -> str:
    """Download to ``target`` and return its SHA-256 hex digest."""
    _check_url(url)
    request = Request(url, headers={"User-Agent": "genesis-core"})
    digest = hashlib.sha256()
    try:
        with opener(request, timeout=60) as response, target.open("wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                handle.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except (URLError, OSError, TimeoutError) as exc:
        target.unlink(missing_ok=True)
        raise ProvisionError(f"Download failed ({exc}). Re-run to try again.") from exc
    return digest.hexdigest()


# --------------------------------------------------------------------------- llama.cpp engine
def pick_engine_asset(assets: list[dict], system: str | None = None, machine: str | None = None) -> dict | None:
    """Choose the CPU build of llama.cpp for this platform, or None when there is none."""
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    arm = machine in {"aarch64", "arm64"}
    if system == "linux":
        needles = ("ubuntu", "arm64" if arm else "x64")
    elif system == "darwin":
        needles = ("macos", "arm64" if arm else "x64")
    elif system == "windows":
        needles = ("win", "arm64" if arm else "x64")
    else:
        return None
    candidates = []
    for asset in assets:
        name = str(asset.get("name", "")).lower()
        if not name.endswith((".zip", ".tar.gz")) or not name.startswith("llama-"):
            continue
        if "-bin-" not in name:
            continue
        if all(word in name for word in needles) and not any(word in name for word in GPU_WORDS):
            candidates.append(asset)
    if not candidates:
        return None
    # Prefer the plain CPU build over specialised variants (avx512, etc.).
    candidates.sort(key=lambda a: (len(a["name"]), a["name"]))
    return candidates[0]


def _link_target_inside(member, destination: Path) -> bool:
    """True if a tar symlink/hardlink target stays within ``destination``.

    The link target is resolved relative to the member's own directory (the way
    the dynamic loader resolves a ``.so.N`` symlink) and checked lexically so it
    never climbs above the extraction folder. No filesystem access: this must be
    safe to evaluate before anything is written to disk.
    """
    linkname = member.linkname
    if PurePath(linkname).is_absolute():
        return False
    link_dir = PurePath(member.name).parent
    parts: list[str] = []
    for part in (link_dir / linkname).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                return False  # climbs above the extraction root
            parts.pop()
        else:
            parts.append(part)
    return True


def _safe_extract(archive: Path, destination: Path) -> None:
    destination = destination.resolve()
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                target = (destination / member.filename).resolve()
                if destination not in target.parents and target != destination:
                    raise ProvisionError("The engine archive contains an unsafe path; aborting.")
            bundle.extractall(destination)
    else:
        with tarfile.open(archive) as bundle:
            safe = []
            for member in bundle.getmembers():
                if member.issym() or member.islnk():
                    # llama.cpp ships versioned shared libraries as symlinks
                    # (e.g. libllama-common.so.1 -> libllama-common.so.1.0.0). Skipping
                    # them leaves the loader unable to resolve the SONAME, so llama-server
                    # dies with "cannot open shared object file" (exit 127). Keep links
                    # whose target stays inside the extraction folder; abort on the rest.
                    if _link_target_inside(member, destination):
                        safe.append(member)
                    else:
                        raise ProvisionError("The engine archive contains an unsafe link; aborting.")
                    continue
                target = (destination / member.name).resolve()
                if destination not in target.parents and target != destination:
                    raise ProvisionError("The engine archive contains an unsafe path; aborting.")
                safe.append(member)
            extract_kwargs = {"filter": "data"} if sys.version_info >= (3, 12) else {}
            bundle.extractall(destination, members=safe, **extract_kwargs)


def find_installed_engine(directory: Path | None = None) -> str | None:
    directory = directory or engines_dir()
    if not directory.is_dir():
        return None
    for name in ("llama-server", "llama-server.exe"):
        for found in sorted(directory.rglob(name)):
            if found.is_file():
                return str(found)
    return None


def install_engine(report: Report = print, progress: Callable[[int, int], None] | None = None,
                   opener=urlopen, runner=subprocess.run) -> str:
    """Install llama-server and return its path."""
    if is_termux():
        report("Installing llama.cpp with Termux (pkg install llama-cpp)…")
        result = runner(["pkg", "install", "-y", "llama-cpp"], check=False)
        found = shutil.which("llama-server")
        if getattr(result, "returncode", 1) != 0 or not found:
            raise ProvisionError("pkg could not install llama-cpp. Run `pkg update` then `pkg install llama-cpp`.")
        return found

    payload = _fetch_json(LLAMA_RELEASES_API, opener)
    releases = payload if isinstance(payload, list) else [payload]
    release, asset = {}, None
    for candidate in releases:
        if not isinstance(candidate, dict) or candidate.get("draft"):
            continue
        asset = pick_engine_asset(candidate.get("assets", []))
        if asset is not None:
            release = candidate
            break
    if asset is None:
        raise ProvisionError(
            f"No prebuilt llama.cpp for {platform.system()} {platform.machine()} in the {len(releases)} most recent "
            "releases. Install it yourself (https://github.com/ggml-org/llama.cpp, or `brew install llama.cpp`, "
            "or Ollama) and set GENESIS_LLAMA_SERVER, or use Ollama instead."
        )
    destination = engines_dir() / str(release.get("tag_name", "latest"))
    destination.mkdir(parents=True, exist_ok=True)
    report(f"Downloading the llama.cpp engine ({asset['name']})…")
    with tempfile.TemporaryDirectory() as scratch:
        archive = Path(scratch) / asset["name"]
        actual = _download(asset["browser_download_url"], archive, progress, opener)
        expected = str(asset.get("digest") or "").removeprefix("sha256:").lower()
        if expected:
            if actual != expected:
                raise ProvisionError("The engine download failed its SHA-256 check and was discarded.")
        else:
            report("GitHub published no checksum for this file; continuing over HTTPS only.")
        _safe_extract(archive, destination)
    engine = find_installed_engine(destination)
    if engine is None:
        shutil.rmtree(destination, ignore_errors=True)
        raise ProvisionError("The downloaded archive did not contain llama-server.")
    mode = Path(engine).stat().st_mode
    Path(engine).chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return engine


# --------------------------------------------------------------------------- Ollama
def ollama_reachable(url: str = "http://127.0.0.1:11434", timeout: float = 2.0) -> bool:
    try:
        with urlopen(f"{url}/api/tags", timeout=timeout) as response:
            return response.status == 200
    except (URLError, OSError, ValueError, TimeoutError):
        return False


def ensure_ollama(report: Report = print, wait: float = 20.0) -> Step:
    """Start ``ollama serve`` when Ollama is installed but not running. Never installs it."""
    if ollama_reachable():
        return Step("ollama", "ready", "running")
    binary = shutil.which("ollama")
    if not binary:
        return Step("ollama", "skipped", "not installed (GENESIS can use its built-in engine instead)")
    report("Starting Ollama…")
    subprocess.Popen([binary, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if ollama_reachable(timeout=1.0):
            return Step("ollama", "started", "ollama serve")
        time.sleep(0.5)
    return Step("ollama", "failed", "installed but did not answer; try `ollama serve` yourself")


# --------------------------------------------------------------------------- Python extras
def extra_available(extra: str) -> bool:
    return importlib.util.find_spec(EXTRA_MODULES[extra]) is not None


def ensure_extra(extra: str, report: Report = print, runner=subprocess.run) -> Step:
    if extra not in EXTRA_PACKAGES:
        raise ValueError(f"Unknown extra: {extra}")
    if extra_available(extra):
        return Step(f"python:{extra}", "ready")
    packages = EXTRA_PACKAGES[extra]
    report(f"Installing Python packages for '{extra}': {' '.join(packages)}")
    command = [sys.executable, "-m", "pip", "install", "--quiet", *packages]
    result = runner(command, check=False)
    if getattr(result, "returncode", 1) != 0:
        return Step(f"python:{extra}", "failed", "run: " + " ".join(command[1:]))
    importlib.invalidate_caches()
    if not extra_available(extra):
        return Step(f"python:{extra}", "failed", "installed but not importable; restart GENESIS")
    return Step(f"python:{extra}", "installed")


# --------------------------------------------------------------------------- SearXNG
def searxng_settings_text() -> str:
    return (
        "use_default_settings: true\n"
        "server:\n"
        f"  secret_key: \"{secrets.token_hex(24)}\"\n"
        "  limiter: false\n"
        "search:\n"
        "  formats:\n    - html\n    - json\n"
    )


def ensure_searxng(report: Report = print, runner=subprocess.run, wait: float = 40.0) -> Step:
    """Run a private SearXNG container (needs Docker) and point GENESIS at it."""
    url = f"http://127.0.0.1:{SEARXNG_PORT}"
    docker = shutil.which("docker")
    if not docker:
        return Step("searxng", "skipped", "needs Docker; research stays offline (local documents only)")
    listed = runner([docker, "ps", "-a", "--filter", f"name=^{SEARXNG_CONTAINER}$", "--format", "{{.Status}}"],
                    capture_output=True, text=True, check=False)
    status = (getattr(listed, "stdout", "") or "").strip()
    if status.startswith("Up"):
        outcome = "ready"
    else:
        if status:
            runner([docker, "start", SEARXNG_CONTAINER], capture_output=True, check=False)
        else:
            config_dir = genesis_home() / "searxng"
            config_dir.mkdir(parents=True, exist_ok=True)
            settings = config_dir / "settings.yml"
            if not settings.exists():
                settings.write_text(searxng_settings_text(), encoding="utf-8")
            report("Starting a private SearXNG search engine (Docker)…")
            result = runner([
                docker, "run", "-d", "--name", SEARXNG_CONTAINER, "--restart", "unless-stopped",
                "-p", f"127.0.0.1:{SEARXNG_PORT}:8080",
                "-v", f"{settings}:/etc/searxng/settings.yml:ro", "searxng/searxng",
            ], capture_output=True, text=True, check=False)
            if getattr(result, "returncode", 1) != 0:
                return Step("searxng", "failed", (getattr(result, "stderr", "") or "docker run failed").strip()[:200])
        outcome = "started"
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            with urlopen(f"{url}/search?q=test&format=json", timeout=3) as response:
                if response.status == 200:
                    from genesis_core.config import read_settings, set_search_settings
                    if read_settings().get("search", {}).get("provider") != "searxng":
                        set_search_settings("searxng", url)
                    return Step("searxng", outcome, url)
        except (URLError, OSError, ValueError, TimeoutError):
            pass
        time.sleep(1.0)
    return Step("searxng", "failed", "container is up but not answering JSON yet; retry in a minute")


# --------------------------------------------------------------------------- orchestration
def ensure_engine(report: Report = print, progress=None) -> Step:
    from genesis_core.native_runtime import find_engine

    if find_engine():
        return Step("llama.cpp engine", "ready", find_engine() or "")
    try:
        return Step("llama.cpp engine", "installed", install_engine(report, progress))
    except ProvisionError as exc:
        return Step("llama.cpp engine", "failed", str(exc))


def provision_all(report: Report = print, *, searxng: bool = True, check_only: bool = False,
                  extras: tuple[str, ...] = ("web", "documents", "pro")) -> list[Step]:
    """Make every supported tool available. With ``check_only`` nothing is changed."""
    from genesis_core.native_runtime import find_engine

    steps: list[Step] = []
    if check_only:
        steps.append(Step("llama.cpp engine", "ready" if find_engine() else "skipped",
                          find_engine() or "missing: run `genesis provision`"))
        steps.append(Step("ollama", "ready" if ollama_reachable() else "skipped",
                          "running" if ollama_reachable() else ("installed, not running" if shutil.which("ollama") else "not installed")))
        for extra in extras:
            steps.append(Step(f"python:{extra}", "ready" if extra_available(extra) else "skipped",
                              "" if extra_available(extra) else "missing"))
        steps.append(Step("searxng", "skipped", "run `genesis provision` to set it up (needs Docker)"))
        return steps
    steps.append(ensure_engine(report))
    steps.append(ensure_ollama(report))
    for extra in extras:
        steps.append(ensure_extra(extra, report))
    if searxng:
        steps.append(ensure_searxng(report))
    return steps


def format_steps(steps: list[Step]) -> str:
    marks = {"ready": "✔", "started": "✔", "installed": "✔", "skipped": "·", "failed": "✖"}
    return "\n".join(f"  {marks.get(s.status, '?')} {s.name:<20} {s.status:<9} {s.detail}".rstrip() for s in steps)


def startup_tasks(report: Report = print, interactive: bool = True) -> list[Step]:
    """Cheap, automatic steps run when the terminal or Studio opens."""
    if not auto_enabled():
        return []
    from genesis_core.config import read_settings

    steps: list[Step] = []
    model = read_settings().get("model") or {}
    if isinstance(model, dict) and model.get("provider") == "ollama":
        step = ensure_ollama(report)
        if step.status in {"started", "failed"}:
            steps.append(step)
    if interactive and not extra_available("pro"):
        step = ensure_extra("pro", report)
        if step.status in {"installed", "failed"}:
            steps.append(step)
    return steps
