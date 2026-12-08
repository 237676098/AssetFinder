import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str]) -> None:
    print(f"\n$ {' '.join(command)}")
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> None:
    engine_python = ROOT / "engine" / ".venv" / "Scripts" / "python.exe"
    if not engine_python.is_file():
        engine_python = ROOT / "engine" / ".venv" / "bin" / "python"
    run([str(engine_python), "scripts/benchmark_search.py"])
    run([str(engine_python), "scripts/benchmark_render.py", "--rerender-blanks"])
    run([str(engine_python), "scripts/benchmark_caption_retrieval.py"])
    print("\nbenchmark 全部通过")


if __name__ == "__main__":
    main()