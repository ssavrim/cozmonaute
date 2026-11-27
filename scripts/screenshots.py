"""Captures d'écran du README, avec un robot simulé (aucun robot ni caméra requis).

    uv run --with playwright python scripts/screenshots.py [DOSSIER]

Par défaut, les images vont dans assets/screenshots/. Le navigateur est celui de
Playwright (`uv run --with playwright playwright install chromium`), ou celui
désigné par la variable CHROME.
"""
import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from cozmonaute.__main__ import make_handler
from cozmonaute.media import MediaLibrary

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'assets/screenshots'
CHROME = os.environ.get('CHROME')
NOW = time.time()


def status():
    return {
        'phase': 'connected', 'error': None, 'lifecycle': 'awake', 'firmware': 2381,
        'telemetry': {'battery_voltage': 3.98, 'battery_percent': 72, 'charging': False, 'status': 0,
                      'head_deg': 12.0, 'lift_mm': 32.0, 'left_mmps': 0.0, 'right_mmps': 0.0,
                      'x_mm': 182.0, 'y_mm': -36.0, 'heading_rad': 0.4, 'age_s': 0.0},
        'companion': {'enabled': True, 'state': 'watching', 'reason': 'Je te regarde, tu veux jouer ?',
                      'low_battery_voltage': 3.5, 'battery_low_voltage': 3.7, 'battery_critical_voltage': 3.6,
                      'wheels': True, 'explore': True, 'orientation': 'upright', 'reacting': False,
                      'charger_known': True,
                      'mood': {'confiance': 0.42, 'envie_de_jouer': 0.55, 'sociabilite': 0.1, 'calme': -0.36},
                      'mood_cause': {'confiance': '2 cubes retrouvés', 'envie_de_jouer': '1 partie réussie',
                                     'sociabilite': '1 visage retrouvé', 'calme': '4 tapes'}},
        'vision': {'enabled': True, 'faces': 1, 'name': None, 'autonomy': True, 'searching': False,
                   'search_reason': None},
        'camera': False, 'motion': False, 'volume_percent': 40, 'voice_variant': 'fr',
        'game': {'state': 'idle', 'active': False, 'object_id': None, 'level': 1, 'automatic': True,
                 'level_label': 'Tranquille', 'response_s': 2.4, 'round': 0, 'total_rounds': 6,
                 'reason': None, 'score': 0, 'best_ms': None, 'results': []},
        'progress': {'level': 1, 'played': 4, 'storage': 'saved', 'recovered': False,
                     'levels': [{'played': 2, 'best_score': 6, 'best_ms': 298.0},
                                {'played': 2, 'best_score': 5, 'best_ms': 341.0}, {}, {}],
                     'recent': [{'level': 0, 'score': 5, 'automatic': True}, {'level': 0, 'score': 6, 'automatic': True},
                                {'level': 1, 'score': 4, 'automatic': True}, {'level': 1, 'score': 5, 'automatic': True}],
                     'level_options': [{'level': 0, 'label': 'Découverte', 'response_s': 3.2},
                                       {'level': 1, 'label': 'Tranquille', 'response_s': 2.4},
                                       {'level': 2, 'label': 'Vif', 'response_s': 1.7},
                                       {'level': 3, 'label': 'Rapide', 'response_s': 1.2}]},
        'program': {'state': 'idle', 'active': False, 'reason': 'Aucune séquence en cours.', 'results': [],
                    'variables': {}, 'cleanup_errors': []},
        'objects': [{'factory_id': 11, 'type': 'Block_LIGHTCUBE1', 'type_value': 1, 'rssi': 58, 'saved': True, 'connected': True},
                    {'factory_id': 12, 'type': 'Block_LIGHTCUBE2', 'type_value': 2, 'rssi': 63, 'saved': True, 'connected': False},
                    {'factory_id': 13, 'type': 'Block_LIGHTCUBE3', 'type_value': 3, 'rssi': 70, 'saved': True, 'connected': False}],
        'cubes': [{'object_id': 1, 'factory_id': 11, 'type': 'Block_LIGHTCUBE1'}],
        'world': {'cube1': {'etat': 'deplace', 'position': [210.0, 40.0], 'repere_valide': True, 'depuis_s': 130.0,
                            'raison': 'il a bougé depuis', 'incertitude_mm': 20,
                            'phrase': 'Je l’ai vu là il y a 2 min ; il a bougé depuis ; je dois le chercher.'},
                  'cube2': {'etat': 'connu', 'position': [120.0, -90.0], 'repere_valide': True, 'depuis_s': 40.0,
                            'raison': 'vu par la caméra', 'incertitude_mm': 18,
                            'phrase': 'Je l’ai vu là il y a 40 s ; rien ne dit qu’il a bougé.'},
                  'cube3': {'etat': 'inconnu', 'position': None, 'repere_valide': False, 'depuis_s': None,
                            'raison': '', 'incertitude_mm': None, 'phrase': 'Je ne l’ai pas vu.'}},
        'docking': {'state': 'idle', 'active': False, 'home_known': True},
        'charger_exit': {'state': 'idle', 'active': False},
        'firmware_details': {'message': 'Firmware 2381 annoncé par le robot.', 'build': 'DEVELOPMENT',
                             'expected_version': 2381, 'schema_relation': 'reference_match'},
        'events': [{'message': m, 'at': NOW - i * 40} for i, m in enumerate(reversed([
            'Mode compagnon activé', 'Descendu du chargeur', 'Petite promenade autour du chargeur',
            'Un cube !', 'Un visage !', 'Tapoté : il rit']))],
    }


class DemoRobot:
    def __init__(self):
        self.lock = threading.Lock()
        self.image = None
        self._tmp = tempfile.TemporaryDirectory()
        self.media = MediaLibrary(self._tmp.name)

    def status(self):
        return status()

    def command(self, action, data):
        pass

    def diagnostics(self):
        return {}

    def bench_view(self):
        return {**self.bench.snapshot(), 'pret': True}

    def demo_bench(self):
        """Two finished trials and one running, as during a measurement session."""
        from pycozmo import protocol_encoder as pe
        from cozmonaute.banc_cubes import CubeBench
        self.bench = CubeBench(Path(self._tmp.name) / 'bancs')
        cubes = {1: {'type': 'Block_LIGHTCUBE1', 'factory_id': 11}}
        for gesture, taps, axis in (('tape', 2, None), ('retourne', 0, 2)):
            self.bench.start(gesture, 'A', 'lampe', True, cubes)
            start = self.bench.trial.start
            for i in range(80):
                self.bench.record(pe.ObjectAccel(object_id=1, accel_x=.1, accel_y=.2, accel_z=9.8 + (i % 7) * .3),
                                  now=start + i * .03)
            self.bench.record(pe.ObjectMoved(object_id=1, axis_of_accel=5), now=start + .8)
            for _ in range(taps):
                self.bench.record(pe.ObjectTapped(object_id=1, num_taps=1), now=start + 1.0)
            if axis is not None:
                self.bench.record(pe.ObjectUpAxisChanged(object_id=1, axis=axis), now=start + 1.6)
            self.bench.record(pe.ObjectStoppedMoving(object_id=1), now=start + 2.0)
            self.bench.trial.start -= 2.4
            self.bench.end('termine')
        self.bench.start('secoue', 'A', 'lampe', True, cubes)
        for i in range(40):
            self.bench.record(pe.ObjectAccel(object_id=1, accel_x=9.0 * (-1) ** i, accel_y=0, accel_z=9.8))
        self.bench.record(pe.ObjectMoved(object_id=1, axis_of_accel=5))
        self.bench.trial.start -= 1.3

    def memory_view(self):
        def at(minutes):
            return time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(NOW - minutes * 60))
        return {'state': 'open', 'robot': '4322cf6f', 'message': None, 'partage_noms': False, 'partage_possible': True,
                'personnes': [{'sujet': 'personne:Léa', 'nom': 'Léa'}],
                'souvenirs': [
                    {'date': at(2), 'type': 'touche', 'libelle': 'touché', 'sujet': None, 'personne': None,
                     'donnees': {}},
                    {'date': at(6), 'type': 'jeu_fini', 'libelle': 'partie terminée', 'sujet': None, 'personne': None,
                     'donnees': {'jeu': 'feu_vert', 'score': 5, 'manches': 6, 'niveau': 1}},
                    {'date': at(9), 'type': 'objet_deplace_hors_vue', 'libelle': 'cube déplacé hors de ma vue',
                     'sujet': 'cube2', 'personne': None, 'donnees': {}},
                    {'date': at(14), 'type': 'visage_vu', 'libelle': 'visage vu', 'sujet': 'personne:Léa',
                     'personne': 'Léa', 'donnees': {}},
                    {'date': at(80), 'type': 'personne_partie', 'libelle': 'personne partie', 'sujet': 'personne:Léa',
                     'personne': 'Léa', 'donnees': {'duree_s': 540, 'personnes_reconnues': 1}},
                    {'date': at(95), 'type': 'retour_chargeur', 'libelle': 'retour au chargeur', 'sujet': None,
                     'personne': None, 'donnees': {}}]}


demo = DemoRobot()
demo.demo_bench()
server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(demo))
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f'http://127.0.0.1:{server.server_address[1]}/'

from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = [
    # name, viewport, colour scheme, view, full page
    ('compagnon-clair', (1440, 900), 'light', 'companion'),
    ('studio-sombre', (1440, 900), 'dark', 'studio'),
    ('cubes-clair', (1440, 900), 'light', 'cubes'),
    ('banc-cubes-clair', (1440, 900), 'light', 'cubes:advanced'),
    ('banc-cubes-mobile-sombre', (390, 844), 'dark', 'cubes:advanced'),
    ('mobile-clair', (390, 844), 'light', 'companion'),
    ('mobile-sombre', (390, 844), 'dark', 'explore'),
]
OUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, args=['--no-sandbox'])  # CHROME=None : navigateur de Playwright
    for name, (w, h), scheme, view in SHOTS:
        ctx = browser.new_context(viewport={'width': w, 'height': h}, color_scheme=scheme,
                                  device_scale_factor=2 if w < 600 else 1)
        view, _, mode = view.partition(':')
        if mode:
            ctx.add_init_script(f"localStorage.setItem('mode', '{mode}')")
        page = ctx.new_page()
        page.goto(url)
        page.wait_for_timeout(1500)
        page.click(f'.activity-nav [data-view="{view}"]')
        page.wait_for_timeout(1200)
        if mode:
            page.evaluate("document.getElementById('bench-trials-details').open = true")
            page.locator('#cube-bench').scroll_into_view_if_needed()
            page.wait_for_timeout(300)
        else:
            page.evaluate('window.scrollTo(0, 0)')
        page.screenshot(path=str(OUT / f'{name}.png'))
        ctx.close()
    browser.close()
server.shutdown()
print('captures :', ', '.join(s[0] for s in SHOTS))
