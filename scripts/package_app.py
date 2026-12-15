import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
DESKTOP = ROOT / "desktop"
BUILD = ROOT / "build"
LLAMA_VERSION = "b13065"
LLAMA_URL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/"
    f"{LLAMA_VERSION}/llama-{LLAMA_VERSION}-bin-win-vulkan-x64.zip"
)
LLAMA_SHA256 = "facb79388575c4ebec51f78b570627956d55ca35ad5d7e8ddb66b42c6b068321"


def run(command: list[str], cwd: Path) -> None:
    print(f"\n$ {' '.join(command)}")
    subprocess.run(command, cwd=cwd, check=True)


def pyinstaller_binary() -> Path:
    scripts = ENGINE / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    binary = scripts / ("pyinstaller.exe" if os.name == "nt" else "pyinstaller")
    if not binary.is_file():
        raise SystemExit(
            "缺少 PyInstaller，请先执行：uv pip install --python engine/.venv "
            "pyinstaller pyinstaller-hooks-contrib"
        )
    return binary


def torchvision_binaries() -> list[str]:
    site_packages = next((ENGINE / ".venv").glob("Lib/site-packages"), None) or next(
        (ENGINE / ".venv").glob("lib/python*/site-packages"), None
    )
    if site_packages is None:
        raise SystemExit("缺少虚拟环境 site-packages，无法打包 torchvision 扩展")
    args: list[str] = []
    package = site_packages / "torchvision"
    for path in sorted([*package.glob("*.pyd"), *package.glob("*.dll")]):
        args += ["--add-binary", f"{path}{os.pathsep}torchvision"]
    return args


def build_engine() -> None:
    manifest = ENGINE / "assetfinder" / "models" / "model_manifest.json"
    vlm_manifest = ENGINE / "assetfinder" / "vlm" / "model_manifest.json"
    run(
        [
            str(pyinstaller_binary()),
            "--noconfirm",
            "--clean",
            "--onedir",
            "--name",
            "assetfinder-engine",
            "--distpath",
            str(BUILD / "engine"),
            "--workpath",
            str(BUILD / "pyinstaller"),
            "--specpath",
            str(BUILD / "spec"),
            "--collect-data",
            "cn_clip",
            "--collect-binaries",
            "sqlite_vec",
            "--collect-submodules",
            "uvicorn",
            "--collect-submodules",
            "watchdog",
            "--collect-submodules",
            "pypinyin",
            *torchvision_binaries(),
            "--add-data",
            f"{manifest}{os.pathsep}assetfinder/models",
            "--add-data",
            f"{vlm_manifest}{os.pathsep}assetfinder/vlm",
            str(ENGINE / "packaging" / "engine_entry.py"),
        ],
        cwd=ENGINE,
    )


def stage_node() -> None:
    node = shutil.which("node")
    if node is None:
        raise SystemExit("缺少 node，无法打包 Spine 渲染服务")
    if not (ROOT / "services" / "spine-render" / "node_modules").is_dir():
        raise SystemExit("缺少 Spine 渲染依赖，请先执行 npm --prefix services/spine-render install")
    target_dir = BUILD / "node"
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(node, target_dir / ("node.exe" if os.name == "nt" else "node"))


def stage_vlm_runtime() -> None:
    target = BUILD / "vlm"
    if (target / "llama-server.exe").is_file():
        return
    download_dir = BUILD / "vlm-download"
    download_dir.mkdir(parents=True, exist_ok=True)
    archive = download_dir / "llama.zip"
    if not archive.is_file() or sha256_of(archive) != LLAMA_SHA256:
        print(f"\n$ download {LLAMA_URL}")
        urllib.request.urlretrieve(LLAMA_URL, archive)
    if sha256_of(archive) != LLAMA_SHA256:
        raise SystemExit("llama.cpp 运行时校验失败")
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(download_dir / "llama")
    target.mkdir(parents=True, exist_ok=True)
    for item in (download_dir / "llama").rglob("*"):
        if item.is_file():
            destination = target / item.name
            shutil.copy2(item, destination)


def sha256_of(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def build_desktop(target: str) -> None:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise SystemExit("缺少 pnpm，无法构建 Electron 壳")
    run([pnpm, "run", "build"], cwd=DESKTOP)
    run([pnpm, "exec", "electron-builder", target], cwd=DESKTOP)


def main() -> None:
    if sys.platform == "win32":
        target = "--win"
    elif sys.platform == "darwin":
        target = "--mac"
    else:
        target = "--linux"
    build_engine()
    stage_node()
    stage_vlm_runtime()
    build_desktop(target)
    print(f"\n安装包输出目录：{DESKTOP / 'dist'}")


if __name__ == "__main__":
    main()