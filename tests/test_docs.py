"""The documentation site's settings reference is generated from config.DEFAULTS and kept up to date."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools"))
sys.path.insert(0, HERE)
import docs_config  # noqa: E402
from foyer_lib import config  # noqa: E402


class SettingsPage(unittest.TestCase):
    def test_every_setting_is_in_one_group(self):
        grouped = [k for _, _, keys in docs_config.GROUPS for k in keys]
        self.assertEqual(sorted(grouped), sorted(config.DEFAULTS))          # each once, none left out, none unknown

    def test_every_setting_says_what_it_does(self):
        self.assertEqual([k for k, _, c in docs_config.settings() if not c], [])

    def test_the_page_is_up_to_date(self):
        with open(docs_config.PAGE, encoding="utf-8") as f:
            self.assertEqual(f.read(), docs_config.page(), "run: python3 tools/docs_config.py")


if __name__ == "__main__":
    unittest.main()
