import asyncio
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import stagehand_worker


class FakeLocalBrowser:
    def __init__(self):
        self.options = None
        self.browser = FakeBrowser()

    async def launch(self, **options):
        self.options = options
        return self.browser


class FakeBrowser:
    cdp_url = "http://127.0.0.1:9222"

    def __init__(self):
        self.disconnected = False
        self.closed = False

    async def disconnect(self):
        self.disconnected = True

    async def close(self):
        self.closed = True


class FakeConnectBrowser:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class StagehandWorkerLaunchTests(unittest.TestCase):
    def test_chromium_executable_selects_full_chromium_not_headless_shell(self):
        with tempfile.TemporaryDirectory() as home:
            cache = Path(home) / ".cache" / "ms-playwright"
            headless_shell = (
                cache / "chromium_headless_shell-1234" / "chrome-linux" / "headless_shell"
            )
            full_chromium = cache / "chromium-1234" / "chrome-linux64" / "chrome"
            headless_shell.parent.mkdir(parents=True)
            full_chromium.parent.mkdir(parents=True)
            headless_shell.write_text("headless shell")
            full_chromium.write_text("full chromium")

            with patch.object(Path, "home", return_value=Path(home)):
                selected = stagehand_worker.chromium_executable()

        self.assertEqual(selected, str(full_chromium))

    def test_chromium_executable_does_not_use_headless_shell_alone(self):
        with tempfile.TemporaryDirectory() as home:
            headless_shell = (
                Path(home)
                / ".cache"
                / "ms-playwright"
                / "chromium_headless_shell-1234"
                / "chrome-linux"
                / "headless_shell"
            )
            headless_shell.parent.mkdir(parents=True)
            headless_shell.write_text("headless shell")

            with patch.object(Path, "home", return_value=Path(home)):
                selected = stagehand_worker.chromium_executable()

        self.assertIsNone(selected)

    def test_configured_headless_shell_is_rejected(self):
        with tempfile.TemporaryDirectory() as home:
            cache = Path(home) / ".cache" / "ms-playwright"
            headless_shell = Path(home) / "configured" / "headless_shell"
            full_chromium = cache / "chromium-1234" / "chrome-linux64" / "chrome"
            headless_shell.parent.mkdir(parents=True)
            full_chromium.parent.mkdir(parents=True)
            headless_shell.write_text("headless shell")
            full_chromium.write_text("full chromium")

            with (
                patch.object(Path, "home", return_value=Path(home)),
                patch.dict(os.environ, {"JOBHUNTER_CHROMIUM_PATH": str(headless_shell)}),
            ):
                selected = stagehand_worker.chromium_executable()

        self.assertEqual(selected, str(full_chromium))

    def test_close_command_closes_the_browser_attached_by_cdp(self):
        local = FakeLocalBrowser()
        attached = FakeConnectBrowser()

        async def connect(*, cdp_url):
            if cdp_url != "http://127.0.0.1:9222":
                raise AssertionError("CDP incorreto")
            return attached

        local.connect = connect
        fake_stagehand = types.ModuleType("stagehand")
        fake_stagehand.local_browser = local

        with patch.dict(sys.modules, {"stagehand": fake_stagehand}):
            asyncio.run(stagehand_worker.close_browser("http://127.0.0.1:9222"))

        self.assertTrue(attached.closed)

    def test_local_browser_is_kept_alive_for_cdp_handoff(self):
        local = FakeLocalBrowser()
        fake_stagehand = types.ModuleType("stagehand")
        fake_stagehand.local_browser = local

        with tempfile.TemporaryDirectory() as profile:
            with patch.dict(sys.modules, {"stagehand": fake_stagehand}):
                asyncio.run(stagehand_worker.launch(Path(profile)))

        self.assertIsNotNone(local.options)
        self.assertTrue(local.options["keep_alive"])
        self.assertTrue(local.options["preserve_user_data_dir"])
        self.assertEqual(local.options["headless"], False)
        self.assertTrue(local.browser.disconnected)
        self.assertFalse(local.browser.closed)


    def test_keep_process_waits_after_cdp_handoff(self):
        local = FakeLocalBrowser()
        fake_stagehand = types.ModuleType("stagehand")
        fake_stagehand.local_browser = local

        class ImmediateEvent:
            def __init__(self):
                self.waited = False

            async def wait(self):
                self.waited = True

        event = ImmediateEvent()
        with tempfile.TemporaryDirectory() as profile:
            with (
                patch.dict(sys.modules, {"stagehand": fake_stagehand}),
                patch("scripts.stagehand_worker.asyncio.Event", return_value=event),
            ):
                asyncio.run(stagehand_worker.launch(Path(profile), keep_process=True))

        self.assertTrue(event.waited)
        self.assertTrue(local.browser.disconnected)
        self.assertFalse(local.browser.closed)


if __name__ == "__main__":
    unittest.main()
