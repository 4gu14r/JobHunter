import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def main() -> None:
    print("=" * 42)
    print("             JOBHUNTER")
    print("          Version 0.1.0")
    print("=" * 42)
    print(f"Diretorio: {BASE_DIR}")
    print(f"Python: {sys.version.split()[0]}")
    print("Ambiente de desenvolvimento: OK")
    print("=" * 42)


if __name__ == "__main__":
    main()
