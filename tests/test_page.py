"""The page's one click handler reaches every button it has a branch for."""
import os
import re
import unittest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "app.js")


class Clicks(unittest.TestCase):
    def test_every_button_id_the_handler_checks_is_in_its_selector(self):
        js = open(APP, encoding="utf-8").read()
        at = js.index('document.addEventListener("click", async (e) => {')
        sel = re.search(r'e\.target\.closest\("([^"]+)"\)', js[at:]).group(1).split(",")
        body = js[at:js.index("\n});", at)]
        ids = set(re.findall(r't\.id === "([\w-]+)"', body))
        self.assertTrue(ids)
        self.assertEqual(sorted(i for i in ids if f"#{i}" not in sel), [])   # on 1 Jan "Start the tour" wasn't: it did nothing


if __name__ == "__main__":
    unittest.main()
