import unittest

from cozmonaute import i18n
from cozmonaute.llm import SequencePlanner, parse_plan


class FrenchMessageTests(unittest.TestCase):
    def setUp(self):
        i18n.set_language('fr')
        self.addCleanup(i18n.set_language, 'en')

    def test_plan_errors_keep_their_french_wording(self):
        with self.assertRaisesRegex(ValueError, 'Réponse LLM vide ou trop volumineuse'):
            parse_plan(None)
        with self.assertRaisesRegex(ValueError, 'Reformule la demande'):
            parse_plan('pas du JSON')

    def test_configuration_errors_keep_their_french_wording(self):
        with self.assertRaisesRegex(ValueError, 'Moteur LLM inconnu'):
            SequencePlanner.validate_config({'provider': 'inconnu'})


if __name__ == '__main__': unittest.main()
