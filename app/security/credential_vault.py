from __future__ import annotations

import base64
import getpass
import json
import os
import secrets
import string
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt


ROOT = Path(__file__).resolve().parents[2]
VAULT_PATH = ROOT / "data" / "security" / "credential_vault.bin"
MAGIC = b"JHV1"

MULTIPART_SUFFIXES = {
    "com.br", "net.br", "org.br", "gov.br", "edu.br",
    "co.uk", "org.uk", "ac.uk",
    "com.au", "net.au", "org.au",
    "co.nz", "co.jp",
}


def generate_password(length: int = 28) -> str:
    if length < 20:
        raise ValueError("A senha gerada deve possuir pelo menos 20 caracteres.")

    alphabet = string.ascii_letters + string.digits + "!@#$%&*+-_"
    values = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%&*+-_"),
    ]
    values.extend(secrets.choice(alphabet) for _ in range(length - len(values)))
    secrets.SystemRandom().shuffle(values)
    return "".join(values)


class CredentialVault:
    """Cofre Fernet/Scrypt com arquivo local protegido por permissões 0600."""

    def __init__(self, path: Path, master_password: str):
        if not master_password:
            raise ValueError("A senha-mestra não pode ser vazia.")

        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

        if self.path.exists():
            self._load(master_password)
        else:
            self.salt = os.urandom(16)
            self.fernet = self._derive(master_password, self.salt)
            self.records: dict[str, dict[str, str]] = {}
            self._persist()

    @staticmethod
    def _derive(password: str, salt: bytes) -> Fernet:
        kdf = Scrypt(
            salt=salt,
            length=32,
            n=2**14,
            r=8,
            p=1,
        )
        key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
        return Fernet(key)

    @classmethod
    def unlock_from_terminal(cls) -> "CredentialVault":
        path = VAULT_PATH
        password = os.getenv("JOBHUNTER_VAULT_PASSWORD_FILE")
        if password:
            password_path = Path(password).expanduser()
            if not password_path.is_absolute():
                password_path = ROOT / password_path
            password_path = password_path.resolve()
            if not password_path.is_file():
                raise FileNotFoundError(
                    f"Arquivo local de desbloqueio do cofre não encontrado: {password_path}"
                )
            if os.name == "posix" and password_path.stat().st_mode & 0o077:
                raise PermissionError(
                    "O arquivo de desbloqueio precisa ter permissões 0600."
                )
            password = password_path.read_text(encoding="utf-8").strip()
        else:
            password = os.getenv("JOBHUNTER_VAULT_PASSWORD")

        if password:
            return cls(path, password)

        if not sys.stdin.isatty():
            raise RuntimeError(
                "O cofre precisa ser desbloqueado em um terminal interativo. "
                "Não foi encontrada JOBHUNTER_VAULT_PASSWORD no ambiente."
            )

        if path.exists():
            password = getpass.getpass("Senha-mestra do cofre JobHunter: ")
        else:
            print("\nPrimeira utilização do cofre de credenciais.")
            password = getpass.getpass("Crie uma senha-mestra para o cofre: ")
            confirmation = getpass.getpass("Confirme a senha-mestra: ")

            if password != confirmation:
                raise ValueError("As senhas-mestras não coincidem.")

        return cls(path, password)

    def _load(self, password: str) -> None:
        payload = self.path.read_bytes()

        if len(payload) < 20 or payload[:4] != MAGIC:
            raise ValueError("Arquivo do cofre inválido ou incompatível.")

        self.salt = payload[4:20]
        self.fernet = self._derive(password, self.salt)

        try:
            decrypted = self.fernet.decrypt(payload[20:])
            self.records = json.loads(decrypted.decode("utf-8"))
        except InvalidToken as error:
            raise ValueError(
                "Não foi possível desbloquear o cofre. Confira a senha-mestra."
            ) from error

        if not isinstance(self.records, dict):
            raise ValueError("Conteúdo do cofre inválido.")

    @staticmethod
    def host_aliases(host: str) -> list[str]:
        host = (host or "").lower().strip(".")
        if not host:
            return []

        labels = host.split(".")
        aliases = [host]

        if len(labels) >= 2:
            last_two = ".".join(labels[-2:])
            if last_two in MULTIPART_SUFFIXES and len(labels) >= 3:
                root = ".".join(labels[-3:])
            else:
                root = last_two

            if root not in aliases:
                aliases.append(root)

        return aliases

    def get(self, host: str) -> dict[str, str] | None:
        for alias in self.host_aliases(host):
            record = self.records.get(alias)
            if record:
                return dict(record)
        return None

    def get_default_candidates(self) -> dict[str, object] | None:
        record = self.records.get("__candidate_defaults__")
        if not record:
            return None
        username = str(record.get("username") or "")
        passwords = record.get("passwords")
        if not username or not isinstance(passwords, list):
            return None
        clean = [str(value) for value in passwords if isinstance(value, str) and value]
        return {"username": username, "passwords": clean[:2]}

    def save_default_candidates(self, username: str, passwords: list[str]) -> None:
        clean = list(dict.fromkeys(value for value in passwords if value))
        if not username or not clean:
            raise ValueError("E-mail e ao menos uma senha são obrigatórios.")
        if len(clean) > 2:
            raise ValueError("O cofre aceita no máximo duas senhas candidatas.")
        self.records["__candidate_defaults__"] = {
            "username": username.strip(),
            "passwords": clean,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._persist()

    def save_for_host(self, host: str, username: str, password: str) -> None:
        if not username or not password:
            raise ValueError("Usuário e senha são obrigatórios para salvar.")

        record = {
            "username": username,
            "password": password,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        for alias in self.host_aliases(host):
            self.records[alias] = dict(record)

        self._persist()

    def _persist(self) -> None:
        encrypted = self.fernet.encrypt(
            json.dumps(self.records, ensure_ascii=False).encode("utf-8")
        )
        payload = MAGIC + self.salt + encrypted

        temporary = self.path.with_suffix(".tmp")
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            0o600,
        )

        with os.fdopen(fd, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())

        os.replace(temporary, self.path)
        os.chmod(self.path, 0o600)
