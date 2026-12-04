"""Persistent local model download and preparation manager."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from genesis_core import model_hub
from genesis_core.state import default_database_path

ACTIVE_STATUSES = {"queued", "connecting", "downloading", "verifying", "preparing"}
RESUMABLE_STATUSES = {"paused", "failed", "cancelled"}


class ModelManagerError(RuntimeError):
    """Raised when a model job cannot be started or controlled."""


class ModelDownloadManager:
    """Manages resumable local model downloads, verification, and preparation."""

    def __init__(
        self,
        database_path: str | Path | None = None,
        models_directory: str | Path | None = None,
    ) -> None:
        self.database_path = Path(database_path) if database_path else default_database_path()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.models_directory = Path(models_directory) if models_directory else model_hub.models_dir()
        self.models_directory.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._controls: dict[str, model_hub.DownloadControl] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._initialise()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialise(self) -> None:
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS model_jobs (
                    id TEXT PRIMARY KEY,
                    spec TEXT NOT NULL,
                    model_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    status TEXT NOT NULL,
                    bytes_done INTEGER NOT NULL DEFAULT 0,
                    total_bytes INTEGER NOT NULL DEFAULT 0,
                    speed_bps REAL NOT NULL DEFAULT 0.0,
                    eta_seconds REAL,
                    attempt INTEGER NOT NULL DEFAULT 0,
                    expected_sha256 TEXT,
                    actual_sha256 TEXT,
                    file_path TEXT,
                    error TEXT,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_model_jobs_status ON model_jobs(status, updated_at)")

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        raw_meta = data.pop("metadata_json", None)
        data["metadata"] = json.loads(raw_meta) if raw_meta else None
        total = data.get("total_bytes") or 0
        done = data.get("bytes_done") or 0
        data["progress_pct"] = round(min(done / total, 1.0) * 100.0, 1) if total > 0 else 0.0
        return data

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM model_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row)

    def list_jobs(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 200))
        with self._connect() as db:
            if status:
                rows = db.execute(
                    "SELECT * FROM model_jobs WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM model_jobs ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [item for row in rows if (item := self._row_to_dict(row)) is not None]

    def _update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = self._now()
        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = list(fields.values()) + [job_id]
        with self._connect() as db:
            db.execute(f"UPDATE model_jobs SET {assignments} WHERE id = ?", values)

    def start_download(
        self,
        spec: str,
        expected_sha256: str | None = None,
        prepare: bool = True,
        strict_gguf: bool = False,
        opener: Callable[..., object] = urlopen,
        run_async: bool = True,
    ) -> dict[str, Any]:
        """Queue and start downloading/preparing a model from ``spec``."""
        try:
            model = model_hub.resolve_spec(spec)
        except model_hub.HubError as exc:
            raise ModelManagerError(str(exc)) from exc

        filename = Path(model.filename).name
        with self._connect() as db:
            existing = db.execute(
                "SELECT * FROM model_jobs WHERE filename = ? ORDER BY updated_at DESC LIMIT 1",
                (filename,),
            ).fetchone()
            if existing and existing["status"] in ACTIVE_STATUSES:
                return self._row_to_dict(existing)  # type: ignore[return-value]

        now = self._now()
        job_id = uuid.uuid4().hex[:12]
        sha_target = expected_sha256 or model.sha256
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO model_jobs(
                    id, spec, model_key, title, repo, filename, status,
                    bytes_done, total_bytes, speed_bps, eta_seconds, attempt,
                    expected_sha256, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, 0, 0.0, NULL, 0, ?, ?, ?)
                """,
                (job_id, spec, model.key, model.title, model.repo, filename, sha_target, now, now),
            )

        self._launch_worker(
            job_id=job_id,
            model=model,
            expected_sha256=sha_target,
            prepare=prepare,
            strict_gguf=strict_gguf,
            opener=opener,
            run_async=run_async,
        )
        return self.get_job(job_id) or {"id": job_id, "status": "queued"}

    def _launch_worker(
        self,
        job_id: str,
        model: model_hub.CatalogModel,
        expected_sha256: str | None,
        prepare: bool,
        strict_gguf: bool,
        opener: Callable[..., object],
        run_async: bool,
    ) -> None:
        control = model_hub.DownloadControl()
        with self._lock:
            self._controls[job_id] = control

        def worker() -> None:
            last_flush = 0.0
            last_phase = ""

            def on_event(event: dict[str, Any]) -> None:
                nonlocal last_flush, last_phase
                phase = str(event.get("phase") or "downloading")
                now_mono = time.monotonic()
                if phase == last_phase and phase == "downloading" and (now_mono - last_flush) < 0.2:
                    return
                last_flush = now_mono
                last_phase = phase
                self._update_job(
                    job_id,
                    status=phase,
                    bytes_done=int(event.get("done") or 0),
                    total_bytes=int(event.get("total") or 0),
                    speed_bps=float(event.get("speed_bps") or 0.0),
                    eta_seconds=event.get("eta_seconds"),
                    attempt=int(event.get("attempt") or 0),
                )

            try:
                path = model_hub.download(
                    model,
                    directory=self.models_directory,
                    opener=opener,
                    control=control,
                    expected_sha256=expected_sha256,
                    on_event=on_event,
                )
                if prepare:
                    self._update_job(job_id, status="preparing", file_path=str(path), speed_bps=0.0, eta_seconds=0.0)
                    report = model_hub.prepare_model(
                        path,
                        expected_sha256=expected_sha256,
                        compute_hash=True,
                        check_engine=True,
                        strict_gguf=strict_gguf,
                    )
                    self._update_job(
                        job_id,
                        status="ready",
                        file_path=str(path),
                        bytes_done=report.file_size,
                        total_bytes=report.file_size,
                        actual_sha256=report.sha256,
                        metadata_json=json.dumps(report.to_dict()),
                        error=None,
                    )
                else:
                    size = path.stat().st_size
                    self._update_job(
                        job_id,
                        status="ready",
                        file_path=str(path),
                        bytes_done=size,
                        total_bytes=size,
                        error=None,
                    )
            except model_hub.DownloadPaused as exc:
                self._update_job(job_id, status="paused", speed_bps=0.0, eta_seconds=None, error=str(exc))
            except model_hub.DownloadCancelled as exc:
                self._update_job(job_id, status="cancelled", speed_bps=0.0, eta_seconds=None, error=str(exc))
            except Exception as exc:
                self._update_job(job_id, status="failed", speed_bps=0.0, eta_seconds=None, error=str(exc))
            finally:
                with self._lock:
                    self._controls.pop(job_id, None)
                    self._threads.pop(job_id, None)

        if run_async:
            thread = threading.Thread(target=worker, daemon=True, name=f"genesis-dl-{job_id}")
            with self._lock:
                self._threads[job_id] = thread
            thread.start()
        else:
            worker()

    def pause(self, job_id: str) -> dict[str, Any]:
        job = self.get_job(job_id)
        if job is None:
            raise ModelManagerError(f"Model job '{job_id}' not found.")
        with self._lock:
            control = self._controls.get(job_id)
        if control is not None:
            control.pause()
        elif job["status"] in ACTIVE_STATUSES:
            self._update_job(job_id, status="paused", speed_bps=0.0, eta_seconds=None)
        return self.get_job(job_id) or job

    def cancel(self, job_id: str) -> dict[str, Any]:
        job = self.get_job(job_id)
        if job is None:
            raise ModelManagerError(f"Model job '{job_id}' not found.")
        with self._lock:
            control = self._controls.get(job_id)
        if control is not None:
            control.cancel()
        elif job["status"] in ACTIVE_STATUSES or job["status"] == "paused":
            self._update_job(job_id, status="cancelled", speed_bps=0.0, eta_seconds=None)
        return self.get_job(job_id) or job

    def resume(
        self,
        job_id: str,
        prepare: bool = True,
        strict_gguf: bool = False,
        opener: Callable[..., object] = urlopen,
        run_async: bool = True,
    ) -> dict[str, Any]:
        job = self.get_job(job_id)
        if job is None:
            raise ModelManagerError(f"Model job '{job_id}' not found.")
        if job["status"] in ACTIVE_STATUSES:
            return job
        if job["status"] == "ready":
            return job
        if job["status"] not in RESUMABLE_STATUSES:
            raise ModelManagerError(f"Cannot resume job in status '{job['status']}'.")
        try:
            model = model_hub.resolve_spec(job["spec"])
        except model_hub.HubError as exc:
            raise ModelManagerError(str(exc)) from exc
        self._update_job(job_id, status="queued", error=None)
        self._launch_worker(
            job_id=job_id,
            model=model,
            expected_sha256=job.get("expected_sha256"),
            prepare=prepare,
            strict_gguf=strict_gguf,
            opener=opener,
            run_async=run_async,
        )
        return self.get_job(job_id) or job

    def delete_job(self, job_id: str, remove_files: bool = False) -> bool:
        job = self.get_job(job_id)
        if job is None:
            return False
        if job["status"] in ACTIVE_STATUSES:
            self.cancel(job_id)
            self.wait(job_id, timeout=2.0)
        if remove_files:
            filename = Path(job["filename"]).name
            final = self.models_directory / filename
            part = final.with_suffix(final.suffix + ".part")
            part.unlink(missing_ok=True)
            final.unlink(missing_ok=True)
        with self._connect() as db:
            cursor = db.execute("DELETE FROM model_jobs WHERE id = ?", (job_id,))
        return cursor.rowcount > 0

    def wait(self, job_id: str, timeout: float | None = None) -> dict[str, Any] | None:
        with self._lock:
            thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout=timeout)
        return self.get_job(job_id)

    def verify_installed(
        self,
        filename_or_path: str,
        expected_sha256: str | None = None,
        strict_gguf: bool = True,
    ) -> dict[str, Any]:
        """Verify and prepare an already-installed GGUF model."""
        candidate = Path(filename_or_path)
        if not candidate.is_file():
            candidate = self.models_directory / Path(filename_or_path).name
        try:
            report = model_hub.prepare_model(
                candidate,
                expected_sha256=expected_sha256,
                compute_hash=True,
                check_engine=True,
                strict_gguf=strict_gguf,
            )
        except model_hub.HubError as exc:
            raise ModelManagerError(str(exc)) from exc
        return report.to_dict()
