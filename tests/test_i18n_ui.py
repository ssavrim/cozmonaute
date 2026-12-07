"""The English interface sources and French catalog must stay in sync."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')


class InterfaceMessages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.messages = set()
        self.planner_examples = []
        self.unmarked = []
        self.stack = []
        self.marked = []
        self.unmarked_text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'data-studio-example' in attrs:
            self.planner_examples.append(attrs)
        source = attrs.get('data-i18n')
        entry = {'source': source, 'text': ''} if source is not None else None
        if entry is not None:
            self.messages.add(source.strip())
            self.marked.append(entry)
        if tag not in {'meta', 'link', 'img', 'input', 'br', 'hr'}:
            self.stack.append((tag, entry))
        for attribute in attrs.get('data-i18n-attr', '').split(','):
            if attribute:
                self.messages.add(attrs[attribute].strip())
        for attribute in ('title', 'aria-label', 'placeholder', 'alt'):
            if attrs.get(attribute) and attribute not in attrs.get('data-i18n-attr', '').split(','):
                # Device addresses and proper names do not need translations.
                if not re.fullmatch(r'[\d.]+|Cozmonaute', attrs[attribute]):
                    self.unmarked.append((tag, attribute, attrs[attribute]))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_data(self, text):
        marked = [entry for _tag, entry in self.stack if entry is not None]
        if marked:
            for entry in marked:
                entry['text'] += text
        elif text.strip() and re.search('[a-zA-Zà-ÿ]', text) and not any(
                tag in {'script', 'style', 'svg', 'title'} for tag, _entry in self.stack):
            if text.strip() not in {'Cozmo', 'Cozmonaute', 'eSpeak NG', 'Piper', 'Anthropic',
                                    'English', 'Français', 'mm', 'mm/s', 'V', 'z', 'Z'}:
                self.unmarked_text.append(text.strip())


def interface_messages():
    messages = set(json.loads(subprocess.check_output(
        ['node', 'frontend/extract-i18n.cjs'], cwd=ROOT, text=True)))
    parser = InterfaceMessages()
    parser.feed((ROOT / 'cozmonaute/static/index.html').read_text(encoding='utf-8'))
    messages.update(parser.messages)
    return messages, parser


class InterfaceCatalogTests(unittest.TestCase):
    def test_complete_catalog_without_unused_entries(self):
        messages, parser = interface_messages()
        catalog = json.loads((ROOT / 'cozmonaute/locales/fr/ui.json').read_text(encoding='utf-8'))
        self.assertFalse(parser.unmarked, parser.unmarked)
        self.assertFalse(parser.unmarked_text, parser.unmarked_text)
        for entry in parser.marked:
            self.assertEqual(entry['source'], entry['text'].strip(), 'data-i18n must be the English text')
        self.assertEqual(messages - catalog.keys(), set(), 'Missing French entries')
        self.assertEqual(catalog.keys() - messages, set(), 'Unused French entries')
        for source in sorted(messages):
            with self.subTest(message=source):
                self.assertIsInstance(catalog[source], str)
                self.assertTrue(catalog[source])
                self.assertEqual(set(PLACEHOLDER.findall(source)), set(PLACEHOLDER.findall(catalog[source])))
                self.assertNotRegex(source, '[’«»]', 'English uses straight quotes')
                self.assertNotRegex(catalog[source], r'(?<=\S) [!?;:]')

    def test_english_html_and_language_control(self):
        text = (ROOT / 'cozmonaute/static/index.html').read_text(encoding='utf-8')
        self.assertIn('<html lang="en">', text)
        self.assertIn('for="interface-language"', text)
        self.assertLess(text.index('/i18n.js'), text.index('/brand.js'))
        self.assertIn('data-i18n-attr="', text)

    def test_planner_examples_keep_english_prompts(self):
        _messages, parser = interface_messages()
        self.assertEqual([example['data-studio-example'] for example in parser.planner_examples], [
            'Play the Hello expression, raise your head and say Hello!',
            'Do a little happy dance with your head, arm and lights.',
            'Search for my face for eight seconds, then play a greeting sound.',
        ])
        for example in parser.planner_examples:
            self.assertIn('data-i18n', example, 'The visible example label is translated')
            self.assertNotIn('data-studio-example', example.get('data-i18n-attr', '').split(','))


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
