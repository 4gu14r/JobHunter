from __future__ import annotations

import subprocess
import sys
import venv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENV_DIR = ROOT / ".venv-stagehand"
PYTHON = ENV_DIR / "bin" / "python"


def main() -> int:
    if not PYTHON.exists():
        print(f"Criando ambiente isolado: {ENV_DIR}")
        venv.EnvBuilder(with_pip=True, clear=False).create(ENV_DIR)

    command = [
        str(PYTHON),
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "-r",
        str(ROOT / "requirements-stagehand.txt"),
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    print("Stagehand instalado no ambiente isolado.")
    print("O .venv principal do Browser Use não foi alterado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
