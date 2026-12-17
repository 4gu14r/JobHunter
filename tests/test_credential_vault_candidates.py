import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from app.browser.browser_use_agent import BrowserUseAgent
from app.security.credential_vault import CredentialVault


class CredentialVaultCandidateTests(unittest.TestCase):
    def test_browser_agent_unlocks_vault_once_per_execution(self):
        agent = BrowserUseAgent.__new__(BrowserUseAgent)
        agent._vault = None
        vault = object()

        with patch(
            "app.browser.browser_use_agent.CredentialVault.unlock_from_terminal",
            return_value=vault,
        ) as unlock:
            self.assertIs(agent._get_vault(), vault)
            self.assertIs(agent._get_vault(), vault)

        unlock.assert_called_once_with()

    def test_default_login_candidates_round_trip_encrypted_vault(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "credentials.bin"
            vault = CredentialVault(path, "test-master-password")
            vault.save_default_candidates(
                "candidate@example.com",
                ["first-password", "second-password"],
            )

            reopened = CredentialVault(path, "test-master-password")
            self.assertEqual(
                reopened.get_default_candidates(),
                {
                    "username": "candidate@example.com",
                    "passwords": ["first-password", "second-password"],
                },
            )
            self.assertNotIn(b"first-password", path.read_bytes())
            self.assertNotIn(b"second-password", path.read_bytes())

    def test_unattended_unlock_reads_only_a_private_key_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            vault_path = root / "vault.bin"
            key_path = root / "vault_master.key"
            CredentialVault(vault_path, "test-master-password")
            key_path.write_text("test-master-password", encoding="utf-8")
            key_path.chmod(0o600)

            with patch("app.security.credential_vault.VAULT_PATH", vault_path):
                with patch.dict(
                    os.environ,
                    {"JOBHUNTER_VAULT_PASSWORD_FILE": str(key_path)},
                    clear=False,
                ):
                    unlocked = CredentialVault.unlock_from_terminal()

            self.assertEqual(unlocked.records, {})

    def test_only_two_candidate_passwords_are_allowed(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = CredentialVault(Path(directory) / "credentials.bin", "master")
            with self.assertRaises(ValueError):
                vault.save_default_candidates(
                    "candidate@example.com",
                    ["one", "two", "three"],
                )


if __name__ == "__main__":
    unittest.main()
