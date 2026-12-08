import json
import logging
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)


class SpineRenderError(RuntimeError):
    pass


class SpineRenderer:
    """Persistent Node worker that renders Spine 3.8 skeletons to PNG."""

    def __init__(self, service_dir: Path) -> None:
        self._service_dir = Path(service_dir)
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def _ensure_process(self) -> subprocess.Popen[str]:
        if self._process is not None and self._process.poll() is None:
            return self._process
        node = shutil.which("node")
        if node is None:
            raise SpineRenderError("未找到 node，可执行文件无法渲染 Spine")
        server = self._service_dir / "server.mjs"
        if not server.is_file():
            raise SpineRenderError(f"Spine 渲染服务不存在：{server}")
        self._process = subprocess.Popen(
            [node, str(server)],
            cwd=str(self._service_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        return self._process

    def render(
        self,
        json_path: Path,
        atlas_path: Path,
        out_path: Path,
        size: int = 512,
        animation: str | None = None,
        time: float | None = None,
        premultiplied_alpha: bool | None = None,
    ) -> dict:
        request = {
            "id": uuid.uuid4().hex,
            "jsonPath": str(json_path),
            "atlasPath": str(atlas_path),
            "outPath": str(out_path),
            "size": size,
            "animation": animation,
            "time": time,
            "premultipliedAlpha": premultiplied_alpha,
        }
        with self._lock:
            process = self._ensure_process()
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            if not line:
                raise SpineRenderError("Spine 渲染服务已退出")
            response = json.loads(line)
            if response.get("error"):
                raise SpineRenderError(str(response["error"]))
            return response.get("result") or {}

    def close(self) -> None:
        with self._lock:
            process = self._process
            self._process = None
        if process is not None and process.poll() is None:
            process.terminate()