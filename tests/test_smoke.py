import unittest
from pathlib import Path

import main


class JobHunterSmokeTests(unittest.TestCase):

    def test_project_directory_exists(self):
        self.assertTrue(main.BASE_DIR.is_dir())

    def test_main_module_has_entrypoint(self):
        self.assertTrue(callable(main.main))


if __name__ == "__main__":
    unittest.main()
