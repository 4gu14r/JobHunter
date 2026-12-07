from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.profile.profile_store import load_profile, get_resume_path


def main() -> int:
    profile = load_profile()

    print("=== PERFIL PROFISSIONAL ===")
    print(f"Nome: {profile['candidate']['full_name']}")
    print(f"E-mail principal: {profile['candidate']['primary_email']}")
    print(f"Telefone: {profile['candidate']['phone']}")

    print("\n=== CURRICULOS ===")
    for category in ("administrative", "technical"):
        try:
            path = get_resume_path(category)
            print(f"{category}: OK ({path.stat().st_size:,} bytes)")
        except (ValueError, FileNotFoundError) as exc:
            print(f"{category}: ERRO - {exc}")

    print("\n=== REFERENCIAS SALARIAIS ===")
    salary = profile["salary_preferences"]["reference_monthly"]
    print(f"Júnior CLT: R$ {salary['junior_clt']:,.2f}")
    print(f"Júnior PJ: R$ {salary['junior_pj']:,.2f}")

    print("\n=== REGRAS DE CANDIDATURA ===")
    rules = profile["application_rules"]
    print(f"Somente candidaturas gratuitas: {rules['free_applications_only']}")
    print(f"Aprovação antes do envio: {rules['final_submission_requires_user_approval']}")

    print("\n=== CAMPOS QUE EXIGEM CONFIRMAÇÃO ===")
    for field in profile["fields_requiring_confirmation"]:
        print(f"- {field}")

    print("\nPERFIL CARREGADO COM SUCESSO.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
