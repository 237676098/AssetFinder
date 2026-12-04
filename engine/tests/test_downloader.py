import hashlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from assetfinder.models.downloader import (
    DownloadPaused,
    IntegrityError,
    ModelDownloader,
)
from assetfinder.models.manifest import ModelFile, ModelManifest, load_manifest

BODY = b"assetfinder-model-" * 8192


class _Handler(BaseHTTPRequestHandler):
    body = BODY
    requests: list = []

    def do_GET(self):
        _Handler.requests.append(self)
        if self.path == "/missing.bin":
            self.send_response(404)
            self.end_headers()
            return
        range_header = self.headers.get("Range")
        start = 0
        if range_header and range_header.startswith("bytes="):
            start = int(range_header.split("=", 1)[1].split("-", 1)[0] or 0)
        payload = self.body[start:]
        if start:
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(self.body) - 1}/{len(self.body)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        for index in range(0, len(payload), 4096):
            self.wfile.write(payload[index : index + 4096])
            self.wfile.flush()
            time.sleep(0.002)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def model_server():
    _Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _manifest(server, urls=None, sha=None):
    base = f"http://127.0.0.1:{server.server_address[1]}"
    return ModelManifest(
        id="test-model",
        name="Test Model",
        version="1.0.0",
        files=(
            ModelFile(
                name="model.bin",
                size=len(BODY),
                sha256=sha or hashlib.sha256(BODY).hexdigest(),
                urls=urls or (f"{base}/model.bin",),
            ),
        ),
    )


def test_downloads_and_verifies(tmp_path, model_server):
    target = ModelDownloader(tmp_path, _manifest(model_server), lambda progress: None).download(
        threading.Event()
    )
    downloaded = target / "model.bin"
    assert downloaded.read_bytes() == BODY
    assert not (target / "model.bin.part").exists()


def test_resumes_from_part(tmp_path, model_server):
    part = tmp_path / "test-model" / "model.bin.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(BODY[:4096])
    ModelDownloader(tmp_path, _manifest(model_server), lambda progress: None).download(
        threading.Event()
    )
    assert _Handler.requests[-1].headers["Range"] == "bytes=4096-"


def test_sha_mismatch_keeps_part_and_raises(tmp_path, model_server):
    bad = _manifest(model_server, sha="0" * 64)
    with pytest.raises(IntegrityError):
        ModelDownloader(tmp_path, bad, lambda progress: None).download(threading.Event())
    assert (tmp_path / "test-model" / "model.bin.part").exists()


def test_falls_back_to_second_mirror(tmp_path, model_server):
    base = f"http://127.0.0.1:{model_server.server_address[1]}"
    manifest = _manifest(model_server, urls=(f"{base}/missing.bin", f"{base}/model.bin"))
    target = ModelDownloader(tmp_path, manifest, lambda progress: None).download(threading.Event())
    assert (target / "model.bin").read_bytes() == BODY


def test_pause_stops_download(tmp_path, model_server):
    pause = threading.Event()
    downloader = ModelDownloader(
        tmp_path,
        _manifest(model_server),
        lambda progress: pause.set(),
    )
    with pytest.raises(DownloadPaused):
        downloader.download(pause)
    assert (tmp_path / "test-model" / "model.bin.part").exists()


def test_bundled_manifest_is_valid():
    manifest = load_manifest()
    assert manifest.id == "clip-cn-vit-b-16"
    assert manifest.files[0].name == "clip_cn_vit-b-16.pt"
    assert manifest.files[0].size == 753196934
    assert (
        manifest.files[0].sha256
        == "5997ef32c50de18f3ac06eb5d746c324a639053c3bed8f2986f97ebb22b2ecde"
    )