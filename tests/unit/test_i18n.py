"""Message catalogs and the language routes."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cozmonaute import i18n


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, 'en')
        self.addCleanup(i18n.reload)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name) / 'fr'
        folder.mkdir()
        (folder / 'ui.json').write_text(json.dumps({'Games': 'Jeux'}))
        (folder / 'a.json').write_text(json.dumps({'He is resting.': 'Il se repose.',
                                                   'Battery at {percent} %': 'Batterie à {percent} %'}))
        (folder / 'b.json').write_text(json.dumps({'Stop': 'Arrêt'}))
        patcher = patch.object(i18n, 'LOCALES', Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        i18n.reload()

    def test_english_is_the_source_and_needs_no_catalog(self):
        self.assertEqual(i18n._('He is resting.'), 'He is resting.')
        self.assertEqual(i18n._('Battery at {percent} %', percent=40), 'Battery at 40 %')
        self.assertEqual(i18n.ui_catalog('en'), {})

    def test_french_translates_server_messages_and_keeps_placeholders(self):
        i18n.set_language('fr')
        self.assertEqual(i18n._('He is resting.'), 'Il se repose.')
        self.assertEqual(i18n._('Battery at {percent} %', percent=40), 'Batterie à 40 %')
        self.assertEqual(i18n._('Stop'), 'Arrêt', 'every non-ui catalog file is merged')

    def test_missing_translation_falls_back_to_english(self):
        i18n.set_language('fr')
        self.assertEqual(i18n._('Unknown message'), 'Unknown message')
        self.assertEqual(i18n._('Unknown {x}', x=1), 'Unknown 1')

    def test_ui_catalog_is_kept_apart_from_server_messages(self):
        self.assertEqual(i18n.ui_catalog('fr'), {'Games': 'Jeux'})
        self.assertNotIn('Games', i18n.server_catalog('fr'))

    def test_unsupported_languages_are_refused(self):
        for bad in ('de', '', None, 5):
            with self.assertRaises(ValueError):
                i18n.set_language(bad)
        self.assertEqual(i18n.language(), 'en')

    def test_accept_language_negotiation(self):
        self.assertEqual(i18n.negotiate('fr-CH, fr;q=0.9, en;q=0.8'), 'fr')
        self.assertEqual(i18n.negotiate('de, en;q=0.5'), 'en')
        self.assertEqual(i18n.negotiate('en;q=0.4, fr;q=0.9'), 'fr')
        self.assertEqual(i18n.negotiate('de'), 'en')
        self.assertEqual(i18n.negotiate(None), 'en')

    def test_preference_is_saved_loaded_and_ignores_damage(self):
        path = Path(self.tmp.name) / 'cfg' / 'language.json'
        preference = i18n.LanguagePreference(path)
        self.assertEqual(preference.load(), 'en')
        self.assertEqual(preference.load('fr'), 'fr')
        self.assertEqual(preference.save('fr'), 'fr')
        self.assertEqual(i18n.language(), 'fr')
        self.assertEqual(preference.load(), 'fr')
        path.write_text('not json')
        self.assertEqual(preference.load(), 'en')

    def test_failed_preference_write_preserves_the_saved_and_active_language(self):
        path = Path(self.tmp.name) / 'cfg' / 'language.json'
        preference = i18n.LanguagePreference(path)
        preference.save('en')
        with patch.object(i18n.os, 'replace', side_effect=OSError('Write failed')):
            with self.assertRaises(OSError):
                preference.save('fr')
        self.assertEqual(i18n.language(), 'en')
        self.assertEqual(preference.load(), 'en')
        self.assertEqual(list(path.parent.glob('.language-*')), [])


if __name__ == '__main__':
    unittest.main()
