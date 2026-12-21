"""The English interface sources and French catalog must stay in sync."""
from pathlib import Path
import unittest

class ScreenshotLanguageTests(unittest.TestCase):
    def test_screenshot_language_arguments_and_demo_messages(self):
        import os
        from unittest.mock import patch
        from cozmonaute import i18n
        from scripts.screenshots import DEMO_TRANSLATIONS, DemoRobot, demo_text, screenshot_arguments
        self.addCleanup(i18n.set_language, 'en')
        with patch.dict(os.environ, {'COZMONAUTE_LANG': 'fr'}):
            self.assertEqual(screenshot_arguments(Path('captures'), []).lang, 'fr')
            self.assertEqual(screenshot_arguments(Path('captures'), ['--lang', 'en']).lang, 'en')
        for french in DEMO_TRANSLATIONS.values():
            self.assertNotRegex(french, r'(?<=\S) [!?;:]')
        for code, age, greeting in [('en', '7 days', 'Companion ready'), ('fr', '7 jours', 'Compagnon prêt')]:
            with self.subTest(language=code):
                robot = DemoRobot(language=code)
                try:
                    status = robot.status()
                    self.assertEqual(status['vie']['age'], age)
                    self.assertEqual(demo_text('Delete creation'), 'Delete creation' if code == 'en' else 'Supprimer')
                    self.assertEqual(demo_text('Hello!'), 'Hello!' if code == 'en' else 'Bonjour\u00a0!')
                    self.assertIn(greeting, [event['message'] for event in status['events']])
                    # API identifiers remain unchanged in either language.
                    self.assertEqual(status['game']['name'], 'feu_vert')
                    self.assertEqual(robot.memory_view()['reflections'][0]['nature'], 'interprétation')
                finally:
                    robot._tmp.cleanup()
