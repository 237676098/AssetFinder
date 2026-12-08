import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
DESKTOP = ROOT / "desktop"
BUILD = ROOT / "build"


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


def build_engine() -> None:
    manifest = ENGINE / "assetfinder" / "models" / "model_manifest.json"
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
            "--collect-submodules",
            "uvicorn",
            "--collect-submodules",
            "watchdog",
            "--collect-binaries",
            "torchvision",
            "--add-data",
            f"{manifest}{os.pathsep}assetfinder/models",
            str(ENGINE / "packaging" / "engine_entry.py"),
        ],
        cwd=ENGINE,
    )


def stage_node() -> None:
    node = shutil.which("node")
    if node is None:
        raise SystemExit("缺少 node，无法打包 Spine 渲染服务")
    target_dir = BUILD / "node"
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(node, target_dir / ("node.exe" if os.name == "nt" else "node"))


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
    build_desktop(target)
    print(f"\n安装包输出目录：{DESKTOP / 'dist'}")


if __name__ == "__main__":
    main()