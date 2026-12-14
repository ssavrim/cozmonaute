"""Real layout and touch regression, with a fixture and no robot connection.

CHROME=/path/to/chrome uv run --no-sync --with playwright python -m unittest discover -s tests -p test_browser.py -v
"""
from http.server import ThreadingHTTPServer
import os
from functools import wraps
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def both_languages(test):
    @wraps(test)
    def run(self):
        from cozmonaute import i18n
        self.addCleanup(i18n.set_language, 'en')
        for language in ('en', 'fr'):
            with self.subTest(language=language):
                test(self, language)
    return run


@unittest.skipIf(sync_playwright is None, 'Optional Playwright: run with uv run --with playwright.')
class BrowserLayoutTests(unittest.TestCase):
    def test_language_switch_updates_text_attributes_and_preserves_input(self):
        from cozmonaute.__main__ import make_handler
        from scripts.screenshots import DemoRobot, DemoPlanner
        from cozmonaute import i18n
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                'COZMO_CREATIONS': str(Path(directory) / 'creations'),
                'XDG_CONFIG_HOME': str(Path(directory) / 'config')}):
            robot = DemoRobot(language='en')
            server = ThreadingHTTPServer(('127.0.0.1', 41002), make_handler(robot, planner=DemoPlanner()))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get('CHROME'), args=['--no-sandbox'])
                    try:
                        for width, height in ((390, 844), (1440, 900)):
                            page = browser.new_page(viewport={'width': width, 'height': height})
                            page.goto(f'http://127.0.0.1:{server.server_port}/settings#robot')
                            page.locator('html[lang="en"]').wait_for(state='attached')
                            page.locator('#interface-language:not([disabled])').wait_for()
                            self.assertEqual(page.locator('#settings-open').get_attribute('aria-label'), 'Settings')
                            self.assertEqual(page.locator('#stop').get_attribute('aria-label'), 'Stop')
                            self.assertEqual(page.locator('#studio-request').get_attribute('placeholder'), 'Say hello, then look for a face…')
                            page.locator('#studio-request').evaluate("el => { el.value = 'Keep this unfinished request'; }")
                            navigations = []
                            page.on('framenavigated', lambda frame: navigations.append(frame.url))
                            page.locator('#interface-language').select_option('fr')
                            page.locator('html[lang="fr"]').wait_for(state='attached')
                            page.locator('#stop[aria-label="Arrêt"]').wait_for()
                            self.assertEqual(page.locator('#settings-open').get_attribute('title'), 'Réglages')
                            self.assertEqual(page.locator('#studio-request').get_attribute('placeholder'), 'Dis bonjour, puis cherche un visage…')
                            self.assertEqual(page.locator('#studio-request').input_value(), 'Keep this unfinished request')
                            self.assertEqual(page.locator('#settings-tab-robot').inner_text(), 'Informations')
                            self.assertIn('Repos', page.locator('#mood-repos-info').get_attribute('aria-label'))
                            self.assertEqual(navigations, [], 'changing language does not navigate')
                            self.assertEqual(i18n.language(), 'fr')
                            page.reload()
                            page.locator('html[lang="fr"]').wait_for(state='attached')
                            self.assertEqual(page.locator('#interface-language').input_value(), 'fr')
                            self.assertEqual(page.locator('#stop').get_attribute('aria-label'), 'Arrêt')
                            page.locator('#interface-language').select_option('en')
                            page.locator('html[lang="en"]').wait_for(state='attached')
                            self.assertEqual(page.locator('#stop').get_attribute('aria-label'), 'Stop')
                            self.assertEqual(page.locator('#studio-request').get_attribute('placeholder'), 'Say hello, then look for a face…')
                            self.assertIn('Rest', page.locator('#mood-repos-info').get_attribute('aria-label'))
                            self.assertEqual(page.locator('#settings-tab-robot').inner_text(), 'Information')
                            page.close()
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                robot._tmp.cleanup()
                i18n.set_language('en')

    @both_languages
    def test_companion_overview_journal_teaching_and_footer(self, language):
        label = lambda english, french: french if language == 'fr' else english
        from cozmonaute.__main__ import make_handler
        from scripts.screenshots import DemoRobot
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                'COZMO_CREATIONS': str(Path(directory) / 'creations'),
                'XDG_CONFIG_HOME': str(Path(directory) / 'config')}):
            robot = DemoRobot(language=language)
            snapshot = robot.status

            def named_status():
                state = snapshot()
                state['life'].update(name='Neo')
                state['events'] = [{'message': 'Neo joue'}, {'message': 'Neo joue'}]
                return state

            robot.status = named_status
            server = ThreadingHTTPServer(('127.0.0.1', 41002), make_handler(robot))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get('CHROME'),
                                                          args=['--no-sandbox'])
                    try:
                        for width, height in ((320, 844), (390, 844), (1440, 900)):
                            robot.status = named_status
                            robot.maintenance_value = .9
                            page = browser.new_page(viewport={'width': width, 'height': height})
                            writes = []
                            page.on('request', lambda request: writes.append(request.url)
                                    if request.method == 'POST' else None)
                            page.goto(f'http://127.0.0.1:{server.server_port}/')
                            page.locator('#workspace[data-online=true]').wait_for()
                            page.locator(f'html[lang="{language}"]').wait_for(state='attached')
                            self.assertEqual(page.locator('#settings-open').get_attribute('aria-label'), label('Settings', 'Réglages'))
                            self.assertEqual(page.locator('#studio-request').get_attribute('placeholder'),
                                             label('Say hello, then look for a face…', 'Dis bonjour, puis cherche un visage…'))
                            self.assertIn('Neo', page.locator('#hero-title').inner_text())
                            self.assertEqual(page.locator('#view-companion .mood-button:visible').count(), 3)
                            self.assertEqual(page.locator('#life-praise, #senses-title').count(), 0)
                            self.assertTrue(page.locator('#hero-action').is_hidden())
                            text = page.locator('#view-companion').inner_text().lower()
                            for technical in ('médiane', 'hypothèse 3d', 'protocole', 'mcp', 'simulée'):
                                self.assertNotIn(technical, text)
                            self.assertTrue(page.locator('#hero-context').is_hidden())
                            self.assertEqual(page.locator('#camera').get_attribute('aria-label'), label("Paused. Enable camera", "En pause. Activer la caméra"))
                            camera = page.locator('.camera').bounding_box()
                            self.assertAlmostEqual(camera['width'] / camera['height'], 4 / 3, places=2)
                            for button in page.locator('.mood-button').all():
                                self.assertEqual(button.inner_text(), '')
                                self.assertTrue(button.get_attribute('title'))
                                self.assertTrue(button.get_attribute('aria-label'))
                            self.assertEqual(page.locator('#settings-tab-workshop, #mode-toggle, [data-advanced]').count(), 0)
                            self.assertLess(page.evaluate('document.documentElement.scrollHeight'), 2500)
                            for selector in ('#hero-title', '#mood-repos-info', '#life-maintenance',
                                             '#view-companion [data-view-link=journal]',
                                             '#view-companion [data-view-link=teach]'):
                                box = page.locator(selector).bounding_box()
                                self.assertLessEqual(box['y'] + box['height'], height)
                            for selector in ('#mood-repos-info', '#mood-jeu', '#life-maintenance', '#settings-open', '#camera', '#camera-empty'):
                                box = page.locator(selector).bounding_box()
                                self.assertGreaterEqual(box['width'], 44)
                                self.assertGreaterEqual(box['height'], 44)
                            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)
                            before = len(writes)
                            # The sun only informs: it is not a button and sends nothing.
                            self.assertTrue(page.locator('#mood-repos').is_hidden())
                            self.assertIn(label("Rest", "Repos"), page.locator('#mood-repos-info').get_attribute('aria-label'))
                            page.locator('#mood-repos-info').click()
                            self.assertEqual(len(writes), before)

                            def tired_status():
                                state = named_status()
                                state['besoins']['repos'] = {**state['besoins']['repos'], 'valeur': .2}
                                return state

                            robot.status = tired_status
                            page.locator('#mood-repos').wait_for()
                            moon = page.locator('#mood-repos').bounding_box()
                            self.assertGreaterEqual(min(moon['width'], moon['height']), 44)
                            self.assertTrue(page.locator('#mood-repos-info').is_hidden())
                            robot.status = named_status
                            page.locator('#mood-repos-info').wait_for()
                            page.locator('#life-maintenance').click()
                            self.assertEqual(page.locator('#life-care-status').inner_text(), label("All clean", "Tout propre"))
                            self.assertFalse(any('/api/memory/maintenance' in url for url in writes))
                            robot.maintenance_value = .2
                            page.locator('#life-maintenance[data-level=low]').wait_for()
                            page.locator('#life-maintenance').click()
                            page.locator('#life-care-status').filter(has_text=label('Cleaned', 'Nettoyé')).wait_for()
                            self.assertIn(label("Neo is all clean", "Neo est tout propre"), page.locator('#hero-title').inner_text())
                            self.assertTrue(any('/api/memory/maintenance' in url for url in writes))
                            self.assertEqual(page.locator('[role=dialog]').count(), 0)
                            page.locator('#mood-jeu').focus()
                            page.keyboard.press('Enter')
                            page.locator('#view-jeux:not([hidden])').wait_for()
                            page.locator('.activity-nav [data-view=companion]').click()
                            page.locator('#view-companion [data-view-link=journal]').click()
                            page.locator('#memory-episodes li').first.wait_for()
                            self.assertEqual(page.locator('#events li').count(), 1)
                            self.assertTrue(page.locator('#view-journal h1').evaluate(
                                '(el) => el === document.activeElement'))
                            self.assertEqual(page.locator('#view-journal h1').evaluate(
                                '(el) => getComputedStyle(el).outlineStyle'), 'none')
                            self.assertNotIn('Déduction', page.locator('#view-journal').inner_text())
                            self.assertTrue(page.locator('#sense-age').is_visible())
                            self.assertTrue(page.locator('#voice-stage').is_visible())
                            page.reload()
                            page.locator('#view-journal:not([hidden])').wait_for()
                            page.locator('#view-journal .companion-back').click()
                            page.locator('#view-companion [data-view-link=teach]').click()
                            page.locator('#face-enroll > summary').click()
                            self.assertTrue(page.locator('#face-name').is_visible())
                            self.assertIn(label("kept on this PC", "conservés sur ce PC"), page.locator('#face-enroll').inner_text())
                            self.assertEqual(page.locator('#face-enroll').evaluate(
                                '(el) => getComputedStyle(el).marginTop'), '0px')
                            self.assertEqual(page.locator('#face-enroll').evaluate(
                                '(el) => getComputedStyle(el).borderTopWidth'), '0px')
                            page.locator('#hands-teach > summary').click()
                            page.locator('#hands-person').fill('Léa')
                            page.locator('#hands-label').fill('viens')
                            page.locator('#hands-start').click()
                            self.assertIn(label("consent", "consentement"), page.locator('#hands-feedback').inner_text())
                            self.assertFalse(any('/api/hands/' in url for url in writes))
                            page.locator('#view-teach .companion-back').click()
                            # The birth invitation opens the name field at the top of teaching.
                            original = robot.status
                            robot.status = lambda: {**original(), 'life': {
                                **original()['life'], 'invite': True, 'known_faces': 0}}
                            page.locator('#hero-action').wait_for()
                            page.locator('#hero-action').click()
                            self.assertTrue(page.locator('#face-name').evaluate('(el) => el === document.activeElement'))
                            field = page.locator('#face-name').bounding_box()
                            self.assertGreaterEqual(field['y'], 0)
                            self.assertLess(field['y'] + field['height'], height)
                            robot.status = original
                            page.locator('#view-teach .companion-back').click()
                            footer = page.locator('.app-footer')
                            footer.scroll_into_view_if_needed()
                            self.assertIn(label("Unofficial project", "Projet non officiel"), footer.inner_text())
                            page.locator('.footer-legal > summary').click()
                            self.assertIn('Digital Dream Labs', footer.inner_text())
                            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)
                            page.locator('#settings-open').click()
                            page.locator('[data-settings-tab=robot]').click()
                            self.assertTrue(page.locator('#theme-toggle').is_visible())
                            self.assertEqual(page.locator('#mode-toggle').count(), 0)
                            page.locator('[data-settings-tab=meeting]').click()
                            self.assertTrue(page.locator('#settings-meeting-title').is_visible())
                            page.close()
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                robot._tmp.cleanup()

    @both_languages
    def test_entering_explorer_allows_arrow_driving_and_keeps_range_keys_local(self, language):
        label = lambda english, french: french if language == 'fr' else english
        from cozmonaute.__main__ import make_handler
        from scripts.screenshots import DemoRobot, DemoPlanner
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                'COZMO_CREATIONS': str(Path(directory) / 'creations'),
                'XDG_CONFIG_HOME': str(Path(directory) / 'config')}):
            robot = DemoRobot(language=language)
            snapshot = robot.status
            companion_status = {'enabled': True, 'stopped': False}
            robot.status = lambda: {**snapshot(), 'companion': companion_status}
            server = ThreadingHTTPServer(('127.0.0.1', 41002), make_handler(robot))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get('CHROME'),
                                                          args=['--no-sandbox'])
                    try:
                        page = browser.new_page()
                        drives = []
                        page.on('request', lambda request: drives.append(request.post_data_json)
                                if request.url.endswith('/api/command/drive') else None)
                        page.goto(f'http://127.0.0.1:{server.server_port}/')
                        page.locator('#workspace[data-online=true]').wait_for()
                        page.locator(f'html[lang="{language}"]').wait_for(state='attached')
                        self.assertEqual(page.locator('#settings-open').get_attribute('aria-label'), label('Settings', 'Réglages'))
                        self.assertEqual(page.locator('#studio-request').get_attribute('placeholder'),
                                         label('Say hello, then look for a face…', 'Dis bonjour, puis cherche un visage…'))
                        self.assertEqual(page.locator('#companion').count(), 0)
                        self.assertEqual(page.locator('#companion-wheels, #companion-explore').count(), 0)
                        companion_status['stopped'] = True
                        page.locator('#stop[data-state="stopped"]').wait_for()
                        self.assertEqual(page.locator('#stop').get_attribute('aria-label'), label("Resume", "Reprendre"))
                        with page.expect_request('**/api/command/resume'):
                            page.locator('#stop').click()
                        companion_status['stopped'] = False
                        page.locator('#stop[data-state="running"]').wait_for()
                        page.locator('.activity-nav [data-view="explore"]').click()
                        with page.expect_request('**/api/command/drive', timeout=2000) as request:
                            page.keyboard.down('ArrowUp')
                        self.assertGreater(request.value.post_data_json['left'], 0)
                        self.assertGreater(request.value.post_data_json['right'], 0)
                        with page.expect_request('**/api/command/drive', timeout=2000) as request:
                            page.keyboard.up('ArrowUp')
                        self.assertEqual(request.value.post_data_json, {'left':0, 'right':0})
                        before = len(drives)
                        camera = page.locator('.camera').bounding_box()
                        self.assertAlmostEqual(camera['width'] / camera['height'], 4 / 3, places=2)
                        page.locator('#head').focus()
                        angle = page.locator('#head').input_value()
                        page.keyboard.press('ArrowRight')
                        self.assertNotEqual(page.locator('#head').input_value(), angle)
                        page.wait_for_timeout(220)
                        self.assertEqual(len(drives), before, 'range keys must not drive the robot')
                        page.locator('.activity-nav [data-view="companion"]').click()
                        self.assertTrue(page.locator('#hero-action').is_hidden(), 'no main action when everything is fine')
                        camera = page.locator('.camera').bounding_box()
                        self.assertAlmostEqual(camera['width'] / camera['height'], 4 / 3, places=2)
                        page.keyboard.press('ArrowUp')
                        page.wait_for_timeout(220)
                        self.assertEqual(len(drives), before, 'driving keys belong to Explorer')
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                robot._tmp.cleanup()

    @both_languages
    def test_narrow_touch_navigation_and_range_names_with_connected_content(self, language):
        label = lambda english, french: french if language == 'fr' else english
        import json
        from cozmonaute.__main__ import make_handler
        from scripts.screenshots import DemoRobot, DemoPlanner
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                'COZMO_CREATIONS': str(Path(directory) / 'creations'),
                'XDG_CONFIG_HOME': str(Path(directory) / 'config')}):
            robot = DemoRobot(language=language)
            server = ThreadingHTTPServer(('127.0.0.1', 41002), make_handler(robot, planner=DemoPlanner()))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get('CHROME'),
                                                          args=['--no-sandbox'])
                    try:
                        page = browser.new_page(viewport={'width': 320, 'height': 900},
                                                is_mobile=True, has_touch=True)
                        page.goto(f'http://127.0.0.1:{server.server_port}/')
                        page.locator('#workspace[data-online=true]').wait_for()
                        page.locator(f'html[lang="{language}"]').wait_for(state='attached')
                        self.assertEqual(page.locator('#settings-open').get_attribute('aria-label'), label('Settings', 'Réglages'))
                        self.assertEqual(page.locator('#studio-request').get_attribute('placeholder'),
                                         label('Say hello, then look for a face…', 'Dis bonjour, puis cherche un visage…'))
                        for view in ('companion', 'explore', 'jeux', 'studio'):
                            with self.subTest(view=view):
                                page.locator(f'.activity-nav [data-view="{view}"]').tap()
                                self.assertEqual(page.locator('#workspace').get_attribute('data-view'), view)
                                dimensions = page.evaluate('''() => ({
                                    viewport: document.documentElement.clientWidth,
                                    content: document.documentElement.scrollWidth})''')
                                self.assertLessEqual(dimensions['content'], dimensions['viewport'] + 1)
                        self.assertEqual(page.locator('#animation-editor').count(), 0)
                        self.assertEqual(page.locator('#speech-text').count(), 0)
                        launches = []
                        page.route('**/api/command/program_start', lambda route: (
                            launches.append(route.request.post_data_json), route.fulfill(json={'ok': True})))
                        example = page.locator('[data-studio-example]').first
                        self.assertEqual(example.inner_text(), label('A little hello', 'Un petit bonjour'))
                        example.tap()
                        planner_prompt = 'Play the Hello expression, raise your head and say Hello!'
                        self.assertEqual(page.locator('#studio-request').input_value(), planner_prompt)
                        with page.expect_request('**/api/studio/plan') as planning:
                            page.locator('#studio-run').tap()
                        self.assertEqual(planning.value.post_data_json, {'text': planner_prompt})
                        page.locator('#studio-plan:not([hidden])').wait_for()
                        self.assertEqual(launches, [], 'a proposal sends no program command')
                        page.locator('#studio-save').tap()
                        page.locator('#studio-message').filter(has_text=label(
                            '"A little hello" saved to my creations.',
                            '«\u00a0Un petit bonjour\u00a0» enregistrée dans mes créations.')).wait_for()
                        page.locator('#studio-tab-creations').tap()
                        page.locator('#studio-creations .studio-creation').wait_for()
                        self.assertEqual(page.locator('#studio-cube').count(), 0)
                        self.assertTrue(page.get_by_role('link', name=label("Export", "Exporter"), exact=True).is_visible())
                        with page.expect_download() as downloaded:
                            page.get_by_role('link', name=label("Export", "Exporter"), exact=True).tap()
                        self.assertTrue(downloaded.value.suggested_filename.endswith('.json'))
                        imported = {'format': 'cozmo-rea.program', 'version': 1,
                                    'name': 'Import <b>Bonjour</b>', 'steps': [{'op': 'wait', 'ms': 100}]}
                        page.locator('#studio-import-file').set_input_files({'name': 'bonjour.json',
                            'mimeType': 'application/json', 'buffer': json.dumps(imported).encode()})
                        page.locator('#studio-creations-message').filter(has_text=label('imported', 'importée')).wait_for()
                        self.assertEqual(page.locator('#studio-creations .studio-creation').count(), 2)
                        self.assertEqual(page.locator('#studio-creations b').count(), 0, 'names render as text')
                        page.locator('#studio-import-file').set_input_files({'name': 'hostile.json',
                            'mimeType': 'application/json', 'buffer': json.dumps({**imported, 'shell': 'bad'}).encode()})
                        page.locator('#studio-creations-message').filter(has_text=label('invalid', 'invalides')).wait_for()
                        self.assertEqual(page.locator('#studio-creations .studio-creation').count(), 2)
                        first_creation = page.locator('#studio-creations .studio-creation').first
                        first_creation.get_by_role('button', name=label("Delete creation", "Supprimer"), exact=True).tap()
                        first_creation.get_by_role('button', name=label("Delete creation", "Supprimer"), exact=True).tap()
                        page.locator('#studio-creations-message').filter(has_text=label('Creation deleted.', 'Création supprimée.')).wait_for()
                        self.assertEqual(page.locator('#studio-creations .studio-creation').count(), 1)

                        page.locator('#studio-creations').get_by_role('button', name=label("Delete creation", "Supprimer"), exact=True).tap()
                        self.assertIn(label("This action is permanent", "Cette action est définitive"), page.locator('#studio-creations').inner_text())
                        page.get_by_role('button', name=label("Cancel", "Annuler"), exact=True).tap()
                        page.locator('#studio-tab-expressions').tap()
                        page.locator('#media-all').tap()
                        page.locator('#media-search').fill('bonjour')
                        self.assertTrue(page.locator('#media-list .media-card').count() > 0)
                        page.locator('#studio-tab-ask').tap()
                        page.locator('#studio-launch').tap()
                        page.locator('#studio-message').filter(has_text=label('Sequence started.', 'Séquence lancée.')).wait_for()
                        self.assertEqual(len(launches), 1)
                        page.locator('.activity-nav [data-view="jeux"]').tap()
                        page.set_viewport_size({'width': 390, 'height': 844})
                        page.evaluate('window.scrollTo(0, 0)')
                        self.assertEqual(page.locator('#view-jeux details').count(), 0)
                        self.assertTrue(page.locator('#game-screen').is_hidden())
                        robot.stopped = True
                        page.locator('#stop[data-state="stopped"]').wait_for()
                        self.assertTrue(page.locator('#stop').is_enabled(), 'Stop keeps Play available in Games')
                        robot.stopped = False
                        page.locator('#stop[data-state="running"]').wait_for()
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollHeight'), 844)
                        choices = page.locator('#view-jeux [data-game]').all()
                        boxes = [choice.bounding_box() for choice in choices]
                        self.assertEqual(len({box['x'] for box in boxes}), 1)
                        self.assertEqual(len({box['width'] for box in boxes}), 1)
                        self.assertTrue(all(box['height'] >= 96 for box in boxes))
                        nav = page.locator('.activity-nav').bounding_box()
                        self.assertLessEqual(boxes[-1]['y'] + boxes[-1]['height'], nav['y'])
                        self.assertEqual(page.locator('#view-jeux [data-game] strong').all_text_contents(),
                                         [label('Green Light', 'Feu vert'), label('Memory', 'Mémoire')])
                        for game_name in ('feu_vert', 'memoire_cubes'):
                            with page.expect_request('**/api/command/game_play') as request:
                                page.locator(f'[data-game="{game_name}"]').tap()
                            self.assertEqual(request.value.post_data_json, {'name': game_name})
                            page.locator('#game-status').filter(has_text=label('Use the blinking cubes.', 'Utilise les cubes qui clignotent.')).wait_for()
                            self.assertTrue(page.locator('#game-list').is_hidden())
                            self.assertTrue(page.locator('.hero').is_hidden())
                            self.assertEqual(page.locator('#game-start').inner_text(), label("Stop game", "Arrêter la partie"))
                            play = page.locator('#game-start').bounding_box()
                            stop = page.locator('#stop').bounding_box()
                            self.assertGreaterEqual(stop['width'], 60)
                            self.assertAlmostEqual(play['x'] + play['width'] / 2, 195, delta=2)
                            self.assertLessEqual(play['y'] + play['height'], stop['y'])
                            signal = page.locator('#game-status').bounding_box()
                            self.assertLessEqual(signal['y'] + signal['height'], nav['y'])
                            robot.game_demo = {'name': game_name, 'active': True, 'state': 'ready',
                                               'score': 5, 'round': 6, 'total_rounds': 6,
                                               'phrase': label("Green: tap the cube!", "Vert : tapote le cube !")}
                            page.locator('#game-status').filter(has_text=label('Green: tap the cube!', 'Vert : tapote le cube !')).wait_for()
                            for ident in ('game-status', 'game-score'):
                                box = page.locator('#' + ident).bounding_box()
                                self.assertIsNotNone(box)
                                self.assertGreaterEqual(box['y'], 0)
                                self.assertLessEqual(box['y'] + box['height'], nav['y'])
                                self.assertTrue(box['y'] + box['height'] <= stop['y'] or
                                                box['x'] + box['width'] <= stop['x'])
                            with page.expect_request('**/api/command/game_stop'):
                                page.locator('#game-start').tap()
                            page.locator('#game-list:not([hidden])').wait_for()
                        robot.game_demo = {'name': 'feu_vert', 'state': 'finished', 'active': False,
                                           'score': 5, 'total_rounds': 6, 'best_ms': 410,
                                           'results': [{'round': n, 'outcome': 'hit' if n < 6 else 'miss',
                                                        'elapsed_ms': 410} for n in range(1, 7)]}
                        for width, height in ((390, 844), (1440, 900)):
                            page.set_viewport_size({'width': width, 'height': height})
                            page.reload()
                            page.locator('#game-results li').first.wait_for()
                            self.assertEqual(page.locator('#game-results li').count(), 6)
                            self.assertEqual('5 / 6', page.locator('#game-score').inner_text())
                            self.assertIn(label("0.41 s", "0,41 s"), page.locator('#game-record').inner_text())
                            self.assertTrue(page.locator('.hero').is_hidden())
                            score = page.locator('#game-score').bounding_box()
                            limit = page.locator('.activity-nav').bounding_box()['y'] if width == 390 else height
                            self.assertLessEqual(score['y'] + score['height'], limit)
                            if width == 390:
                                action = page.locator('#game-start').bounding_box()
                                stop = page.locator('#stop').bounding_box()
                                self.assertAlmostEqual(action['x'] + action['width'] / 2, width / 2, delta=2)
                                self.assertLessEqual(action['y'] + action['height'], stop['y'])
                        with page.expect_request('**/api/command/game_play') as request:
                            page.locator('#game-start').click()
                        self.assertEqual(request.value.post_data_json, {'name': 'feu_vert'})
                        page.locator('#game-start').click()
                        page.locator('#game-list:not([hidden])').wait_for()
                        robot.game_demo = {'name': 'memoire_cubes', 'state': 'idle', 'active': False,
                                           'preparation': {'name': 'memoire_cubes', 'state': 'failed',
                                                           'message': label("Cube 3 is asleep. Shake it, then touch Try again.", "Le cube 3 dort. Secoue-le, puis touche Réessayer.")}}
                        page.reload()
                        page.locator('#game-status:has-text("cube 3")').wait_for()
                        self.assertEqual(page.locator('#game-title').inner_text(), label("Memory", "Mémoire"))
                        self.assertEqual(page.locator('#game-start').inner_text(), label("Try again", "Réessayer"))
                        page.set_viewport_size({'width': 390, 'height': 844})
                        for ident in ('game-start', 'game-check-cubes'):
                            action = page.locator('#' + ident).bounding_box()
                            self.assertAlmostEqual(action['x'] + action['width'] / 2, 195, delta=2)
                            self.assertLessEqual(action['y'] + action['height'], page.locator('#stop').bounding_box()['y'])
                        page.locator('.activity-nav [data-view="companion"]').click()
                        self.assertIn('cube 3', page.locator('#welcome-message').inner_text().lower())
                        page.locator('.activity-nav [data-view="jeux"]').click()
                        page.locator('#game-check-cubes').click()
                        page.locator('#settings-panel-cubes:not([hidden])').wait_for()
                        self.assertTrue(page.locator('#cube-controls').is_visible())
                        self.assertEqual(page.locator('#settings-tab-workshop').count(), 0)
                        robot.game_demo = None
                        page.goto(f'http://127.0.0.1:{server.server_port}/#cubes')
                        page.locator('#workspace[data-view="jeux"]').wait_for()
                        self.assertTrue(page.url.endswith('#jeux'))
                        for ident in ('speed', 'head', 'lift', 'volume'):
                            with self.subTest(control=ident):
                                self.assertGreater(page.locator('#' + ident).evaluate('(el) => el.labels.length'), 0)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                robot._tmp.cleanup()
