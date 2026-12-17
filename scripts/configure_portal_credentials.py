from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.security.credential_vault import CredentialVault, VAULT_PATH, generate_password
from app.profile.profile_store import load_profile


def _write_private_file(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(value)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    os.chmod(path, 0o600)


def _configure_unattended_unlock(master_password: str) -> None:
    # The vault remains encrypted. The local 0600 key file allows the WSL
    # systemd timer to unlock it without an interactive prompt.
    key_path = VAULT_PATH.parent / "vault_master.key"
    _write_private_file(key_path, master_password)

    env_path = ROOT / ".env"
    existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    kept_lines = [
        line for line in existing.splitlines()
        if not line.startswith("JOBHUNTER_VAULT_PASSWORD=")
        and not line.startswith("JOBHUNTER_VAULT_PASSWORD_FILE=")
    ]
    kept_lines.append("JOBHUNTER_VAULT_PASSWORD_FILE=data/security/vault_master.key")
    _write_private_file(env_path, "\n".join(kept_lines))


def main() -> int:
    print("Configuração segura das credenciais do JobHunter")
    print("As senhas dos portais serão digitadas sem aparecer na tela.")
    print("Elas serão guardadas no cofre criptografado local.")

    key_path = VAULT_PATH.parent / "vault_master.key"
    if key_path.exists():
        master = key_path.read_text(encoding="utf-8").strip()
    elif VAULT_PATH.exists():
        master = getpass.getpass("Senha-mestra atual do cofre: ")
    else:
        # Generate a unique local key so the user does not need another password.
        master = generate_password(48)

    vault = CredentialVault(VAULT_PATH, master)

    profile = load_profile()
    candidate = profile.get("candidate") or {}
    email = str(candidate.get("primary_email") or candidate.get("email") or "").strip()
    if email:
        print(f"Usando o e-mail já cadastrado no perfil: {email}")
    else:
        email = input("E-mail usado nos portais (não encontrado no perfil): ").strip()

    first = getpass.getpass("Primeira senha candidata: ")
    second = getpass.getpass("Segunda senha candidata (ENTER para pular): ")
    passwords = [value for value in (first, second) if value]

    if not email or not passwords:
        print("E-mail e pelo menos uma senha são necessários. Nada foi alterado.")
        return 2

    vault.save_default_candidates(email, passwords)
    _configure_unattended_unlock(master)

    print("Credenciais armazenadas no cofre criptografado.")
    print("Desbloqueio local automático configurado para o timer do WSL.")
    print("O arquivo de chave local tem permissões 0600 e não é enviado ao Git.")
    print("Nenhuma senha foi exibida.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
