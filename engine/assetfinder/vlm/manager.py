import logging
import secrets
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import httpx

from ..config import Settings
from ..core.tasks import (
    Pipeline,
    Stage,
    TaskCanceled,
    TaskCenter,
    TaskContext,
    TaskSpec,
)
from ..models.downloader import ModelDownloader
from ..models.manifest import ModelManifest, read_manifest

logger = logging.getLogger(__name__)

MANIFEST_PATH = Path(__file__).with_name("model_manifest.json")


@dataclass(frozen=True)
class VlmStatus:
    state: str
    runtime: str = "stopped"
    port: int | None = None
    error: str | None = None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class VlmManager:
    def __init__(
        self,
        settings: Settings,
        tasks: TaskCenter,
        manifest: ModelManifest | None = None,
        downloader_factory: Callable[[Path, ModelManifest], ModelDownloader] | None = None,
    ) -> None:
        self._settings = settings
        self._tasks = tasks
        self._manifest: ModelManifest = manifest or read_manifest(MANIFEST_PATH)
        self._downloader_factory = downloader_factory or ModelDownloader
        self._lock = threading.RLock()
        self._process: subprocess.Popen[str] | None = None
        self._api_key = ""
        self._stderr = ""
        self._total = sum(item.size for item in self._manifest.files)
        self._status = VlmStatus(state="missing")
        self._refresh_installed()

    @property
    def manifest(self) -> ModelManifest:
        return self._manifest

    def status(self) -> VlmStatus:
        with self._lock:
            return self._status

    def api_key(self) -> str:
        return self._api_key

    def _model_files(self) -> tuple[Path, Path]:
        files = self._manifest.files
        return (
            self._settings.models_dir / self._manifest.id / files[0].name,
            self._settings.models_dir / self._manifest.id / files[1].name,
        )

    def _is_installed(self) -> bool:
        model, projector = self._model_files()
        files = self._manifest.files
        return (
            model.is_file()
            and projector.is_file()
            and model.stat().st_size == files[0].size
            and projector.stat().st_size == files[1].size
        )

    def _refresh_installed(self) -> None:
        if self._is_installed():
            self._set_status(state="ready", error=None)

    def _set_status(self, **changes) -> VlmStatus:
        with self._lock:
            self._status = replace(self._status, **changes)
            return self._status

    def prepare(
        self, *, trigger: str = "manual", force_download: bool = False
    ) -> TaskContext | None:
        with self._lock:
            if self._status.state == "ready" and not force_download:
                return None
        stages = []
        if force_download or not self._is_installed():
            stages.append(Stage("download", self._download_stage))
        if not stages:
            return None
        return self._tasks.submit(
            TaskSpec(
                kind="vlm_prepare",
                subject_id=self._manifest.id,
                subject_name=self._manifest.name,
                trigger=trigger,
                serial_group="vlm_prepare",
                dedupe_key=self._manifest.id,
                can_pause=True,
                can_cancel=True,
                worker=lambda task: Pipeline(stages).run(task, None),
            )
        )

    def _download_stage(self, _state, task: TaskContext) -> None:
        task.set_controls(can_pause=True, can_cancel=True)
        task.set_total(self._total)
        if self._is_installed():
            task.set_progress(self._total, self._total)
            self._set_status(state="ready", error=None)
            return

        offsets = []
        prior = 0
        for item in self._manifest.files:
            offsets.append(prior)
            prior += item.size

        def on_progress(index: int, downloaded: int) -> None:
            task.set_progress(offsets[index] + downloaded, self._total)

        downloader = self._downloader_factory(self._settings.models_dir, self._manifest)
        try:
            downloader.download(task, on_progress)
        except TaskCanceled:
            raise
        except Exception as exc:
            logger.exception("VLM 模型下载失败")
            self._set_status(state="error", error=str(exc))
            raise
        task.set_progress(self._total, self._total)
        self._set_status(state="ready", error=None)

    def ensure_runtime(self) -> str:
        with self._lock:
            if self._status.state != "ready":
                raise RuntimeError("VLM 模型尚未下载完成")
            process = self._process
            if (
                process is not None
                and process.poll() is None
                and self._status.port
            ):
                return f"http://127.0.0.1:{self._status.port}"
            server = self._settings.vlm_runtime_dir / (
                "llama-server.exe" if self._is_windows() else "llama-server"
            )
            if not server.is_file():
                raise RuntimeError(f"VLM 运行时不存在：{server}")
            port = _free_port()
            model, projector = self._model_files()
            self._api_key = secrets.token_hex(24)
            command = [
                str(server),
                "-m",
                str(model),
                "--mmproj",
                str(projector),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--api-key",
                self._api_key,
                "--no-webui",
                "--image-min-tokens",
                "1024",
                "-ngl",
                "99",
                "-c",
                "8192",
            ]
            self._stderr = ""
            process = subprocess.Popen(
                command,
                cwd=str(server.parent),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self._process = process
            self._set_status(runtime="loading", port=port, error=None)
            thread = threading.Thread(
                target=self._wait_runtime,
                args=(process, port),
                name="assetfinder-vlm-runtime",
                daemon=True,
            )
            thread.start()
            return f"http://127.0.0.1:{port}"

    def _wait_runtime(self, process: subprocess.Popen[str], port: int) -> None:
        if process.stderr is not None:
            threading.Thread(
                target=self._collect_stderr,
                args=(process,),
                name="assetfinder-vlm-stderr",
                daemon=True,
            ).start()
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self._set_status(
                    runtime="stopped", error=self._stderr[-1000:] or "VLM 运行时退出"
                )
                return
            try:
                response = httpx.get(
                    f"{base}/health",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    timeout=2.0,
                )
                if response.status_code == 200:
                    self._set_status(runtime="ready", error=None)
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1.0)
        self._set_status(runtime="error", error="VLM 运行时启动超时")

    def _collect_stderr(self, process: subprocess.Popen[str]) -> None:
        assert process.stderr is not None
        for line in process.stderr:
            self._stderr = (self._stderr + line)[-4000:]

    def wait_until_ready(
        self, task: TaskContext | None = None, timeout: float = 180.0
    ) -> str:
        base = self.ensure_runtime()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if task is not None:
                task.checkpoint()
            else:
                time.sleep(0.5)
            status = self.status()
            if status.runtime == "ready":
                return base
            if status.runtime in {"stopped", "error"}:
                raise RuntimeError(status.error or "VLM 运行时启动失败")
        raise RuntimeError("VLM 运行时启动超时")

    def stop_runtime(self) -> None:
        with self._lock:
            process = self._process
            self._process = None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        self._set_status(runtime="stopped", port=None)

    @staticmethod
    def _is_windows() -> bool:
        import os

        return os.name == "nt"