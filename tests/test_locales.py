"""Every server message is translated, with the same placeholders."""
import subprocess
import sys
import unittest
from pathlib import Path


class LocaleCompletenessTests(unittest.TestCase):
    def test_every_translatable_message_has_a_translation(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, str(root / 'scripts/check_locales.py')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout[-4000:])


if __name__ == '__main__':
    unittest.main()
