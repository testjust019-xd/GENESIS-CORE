"""Run a downloaded GGUF model with GENESIS's own managed llama.cpp server.

GENESIS starts ``llama-server`` (llama.cpp) on a private loopback port, talks to
it through the existing OpenAI-compatible adapter and stops it on exit. No
Ollama or other model manager is involved.
"""

from __future__ import annotations

import atexit
import json
import shutil
import socket
import subprocess
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ENGINE_NAMES = ("llama-server", "llama-server.exe")

INSTALL_HELP = (
    "GENESIS needs the llama.cpp engine (llama-server) to run downloaded models.\n"
    "  Termux : pkg install llama-cpp\n"
    "  Debian/Ubuntu : build from https://github.com/ggml-org/llama.cpp (cmake -B build && cmake --build build -j)\n"
    "  then make sure `llama-server` is on your PATH (or set GENESIS_LLAMA_SERVER=/path/to/llama-server)."
)


class NativeRuntimeError(RuntimeError):
    """Raised when the managed engine cannot be found or started."""


def find_engine(env: dict[str, str] | None = None) -> str | None:
    import os

    env = os.environ if env is None else env
    explicit = env.get("GENESIS_LLAMA_SERVER")
    if explicit and Path(explicit).is_file():
        return explicit
    for name in ENGINE_NAMES:
        found = shutil.which(name)
        if found:
            return found
    from genesis_core.provisioning import find_installed_engine

    return find_installed_engine()


def log_dir() -> Path:
    import os

    path = Path(os.environ.get("GENESIS_HOME", Path.home() / ".genesis")) / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def build_command(engine: str, model_path: Path, port: int, context: int = 4096,
                  threads: int | None = None, host: str = "127.0.0.1",
                  key_file: Path | None = None) -> list[str]:
    command = [engine, "-m", str(model_path), "--host", host, "--port", str(port),
               "-c", str(context)]
    if key_file:
        command += ["--api-key-file", str(key_file)]
    if threads:
        command += ["-t", str(threads)]
    return command


class NativeRuntime:
    """Lifecycle of one managed llama-server process."""

    def __init__(self, engine: str | None = None) -> None:
        self.engine = engine or find_engine()
        self.process: subprocess.Popen | None = None
        self.port: int | None = None
        self.model_path: Path | None = None
        self._registered = False

    log_path: Path | None = None

    def log_tail(self, lines: int = 6) -> str:
        """Last lines of the engine's own output, so a crash is never silent."""
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace") if self.log_path else ""
        except OSError:
            return ""
        return "\n".join(line for line in text.splitlines()[-lines:] if line.strip())

    def _log_hint(self) -> str:
        tail = self.log_tail(4)
        where = f" Full log: {self.log_path}" if self.log_path else ""
        return (f"\nEngine said: {tail}" if tail else "") + where

    @property
    def base_url(self) -> str:
        if self.port is None:
            raise NativeRuntimeError("The native runtime is not running.")
        return f"http://127.0.0.1:{self.port}"

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, model_path: Path, context: int = 4096, ready_timeout: float = 180.0,
              threads: int | None = None, host: str = "127.0.0.1", port: int | None = None,
              key_file: Path | None = None) -> str:
        """Start the server for ``model_path`` and wait until it is ready."""
        if not self.engine:
            raise NativeRuntimeError(INSTALL_HELP)
        model_path = Path(model_path)
        if not model_path.is_file():
            raise NativeRuntimeError(f"Model file not found: {model_path}")
        if self.running and self.model_path == model_path:
            return self.base_url
        self.stop()
        self.port = port or free_port()
        self.model_path = model_path
        import os

        env = dict(os.environ)
        engine_dir = str(Path(self.engine).resolve().parent)
        env["LD_LIBRARY_PATH"] = engine_dir + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        self.log_path = log_dir() / "llama-server.log"
        log = self.log_path.open("wb")
        # A child in the same foreground process group receives terminal Ctrl+C
        # alongside GENESIS. llama.cpp treats repeated interrupts as a shutdown,
        # which can leave GENESIS talking to a dead local server. Isolate the
        # managed engine so only NativeRuntime.stop() controls its lifetime.
        process_group_options = (
            {"start_new_session": True} if os.name == "posix"
            else {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        )
        try:
            self.process = subprocess.Popen(
                build_command(self.engine, model_path, self.port, context, threads, host, key_file),
                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                **process_group_options,
            )
        finally:
            log.close()  # the child keeps its own handle
        if not self._registered:
            atexit.register(self.stop)
            self._registered = True
        self._wait_ready(ready_timeout)
        return self.base_url

    def _wait_ready(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process is None or self.process.poll() is not None:
                code = self.process.returncode if self.process else "?"
                self.stop()
                raise NativeRuntimeError(f"llama-server exited early (code {code}). The model may not fit in memory."
                                         + self._log_hint())
            try:
                with urlopen(f"{self.base_url}/health", timeout=2) as response:
                    payload = json.loads(response.read().decode("utf-8") or "{}")
                    if response.status == 200 and payload.get("status", "ok") == "ok":
                        return
            except (URLError, OSError, ValueError, TimeoutError):
                pass  # still loading (503) or not listening yet
            time.sleep(0.5)
        self.stop()
        raise NativeRuntimeError("llama-server did not become ready in time." + self._log_hint())

    def stop(self) -> None:
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        self.port = None
