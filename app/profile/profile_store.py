from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = ROOT / "data" / "profile" / "profile.json"


def load_profile() -> dict[str, Any]:
    if not PROFILE_PATH.is_file():
        raise FileNotFoundError(
            f"Perfil profissional não encontrado: {PROFILE_PATH}"
        )

    with PROFILE_PATH.open("r", encoding="utf-8") as file:
        profile = json.load(file)

    required = ("candidate", "education", "experience", "skills", "resumes")
    missing = [key for key in required if key not in profile]

    if missing:
        raise ValueError(
            f"Campos obrigatórios ausentes no perfil: {', '.join(missing)}"
        )

    return profile


def get_resume_path(category: str) -> Path:
    profile = load_profile()

    if category not in profile["resumes"]:
        raise ValueError(f"Categoria de currículo desconhecida: {category}")

    relative_path = Path(profile["resumes"][category]["path"])
    path = (ROOT / relative_path).resolve()

    if not path.is_relative_to(ROOT / "data" / "resumes"):
        raise ValueError("Caminho do currículo fora da pasta autorizada.")

    if not path.is_file():
        raise FileNotFoundError(f"Currículo não encontrado: {path}")

    return path
