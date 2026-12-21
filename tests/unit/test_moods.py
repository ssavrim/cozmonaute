import unittest

from cozmonaute.moods import Humeurs


class MoodLanguageTests(unittest.TestCase):
    def test_marked_event_labels_translate_when_read(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        moods = Humeurs(clock=lambda: 0., wall=lambda: 0.)
        moods.apply('cube_perdu')
        i18n.set_language('en')
        self.assertEqual(moods.cause('confiance'), '1 failed cube search')
        i18n.set_language('fr')
        self.assertEqual(moods.cause('confiance'), '1 recherche de cube ratée')


if __name__ == '__main__':
    unittest.main()
