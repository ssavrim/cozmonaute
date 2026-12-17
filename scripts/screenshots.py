"""Capture the interface with a demo robot (no robot or camera required).

    uv run --with playwright python scripts/screenshots.py [OUTPUT] [FILTER ...] [--lang en|fr]

English is the default; COZMONAUTE_LANG also selects the language. Images default
to assets/screenshots/. (The README and guide images come from scripts/guide_screenshots.py.) Use Playwright's browser or set CHROME to a browser binary.
"""
import argparse
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from cozmonaute.__main__ import make_handler
from cozmonaute.media import MediaLibrary
from cozmonaute import i18n

OUT = Path(__file__).resolve().parents[1] / 'assets/screenshots'
CHROME = os.environ.get('CHROME')
NOW = time.time()


def screenshot_arguments(default_output, argv=None):
    parser = argparse.ArgumentParser(description='Capture the interface with a demo robot.')
    parser.add_argument('output', nargs='?', type=Path, default=default_output)
    parser.add_argument('shots', nargs='*', help='Optional capture name filters')
    parser.add_argument('--lang', choices=('en', 'fr'), default=os.environ.get('COZMONAUTE_LANG', 'en'))
    return parser.parse_args(argv)


# Fixed demo data is localized here, as real status messages are localized by the server.
DEMO_TRANSLATIONS = {
    " and ": " et ",
    "1 face found": "1 visage retrouvé",
    "1 successful game": "1 partie réussie",
    "2 cubes found": "2 cubes retrouvés",
    "2 games played": "2 parties jouées",
    "4 taps": "4 tapes",
    "7 days": "7 jours",
    "A cube!": "Un cube !",
    "A little hello": "Un petit bonjour",
    "A little show for Léa": "Petit spectacle offert à Léa",
    "A little walk around the charger": "Petite promenade autour du chargeur",
    "Birth": "Naissance",
    "Called by his name: he responds": "Appelé par son nom : il répond",
    "Care": "Soins",
    "Child": "Enfant",
    "Cleaned": "Nettoyé",
    "Companion": "Compagnon",
    "Companion ready": "Compagnon prêt",
    "Cube 3 is asleep. Shake it, then touch Try again.": "Le cube 3 dort. Secoue-le, puis touche Réessayer.",
    "Curious look": "Regard curieux",
    "Daytime": "Journée",
    "Delete creation": "Supprimer",
    "Demonstration": "Démonstration",
    "Demonstration: no manual diagnostics requested.": "Démonstration : aucun diagnostic manuel demandé.",
    "Did you sign PLAY?": "Tu as signé JOUER ?",
    "Discovery": "Découverte",
    "Evening": "Soirée",
    "Explore": "Explorer",
    "Fast": "Rapide",
    "Firmware 2381 reported by the robot.": "Firmware 2381 annoncé par le robot.",
    "Games": "Jeux",
    "Green": "Vert",
    "Green: tap the cube!": "Vert : tapote le cube !",
    "He's asleep.": "Il dort.",
    "Hello": "Bonjour",
    "Hello!": "Bonjour !",
    "Hide and Seek": "Cache-cache",
    "His journal": "Son journal",
    "I haven't seen it.": "Je ne l’ai pas vu.",
    "I saw it there 2 min ago; it has moved since; I need to look for it.": "Je l’ai vu là il y a 2 min ; il a bougé depuis ; je dois le chercher.",
    "I saw it there 40 s ago; nothing indicates it has moved.": "Je l’ai vu là il y a 40 s ; rien ne dit qu’il a bougé.",
    "Left the charger": "Descendu du chargeur",
    "Little hello": "Petit bonjour",
    "Lively": "Vif",
    "No": "Non",
    "No sequence in progress.": "Aucune séquence en cours.",
    "On ": "Le ",
    "Pixel becomes a child": "Pixel devient enfant",
    "Pixel is celebrating his first week!": "Pixel fête sa première semaine !",
    "Pixel's birth": "Naissance de Pixel",
    "Play": "Jeu",
    "Relaxed": "Tranquille",
    "Rest": "Repos",
    "Settings": "Réglages",
    "Simulated demonstration, without a camera.": "Démonstration simulée, sans caméra.",
    "Sound": "Son",
    "To become an adult, he needs 23 more days of age, 9 visits and 6 games.": "Pour devenir un adulte, il lui manque 23 jours d’âge, 9 visites et 6 parties de jeu.",
    "Today": "Aujourd’hui",
    "Today I played twice with someone and lost at Hide and Seek.": "Aujourd’hui, j’ai joué deux fois avec une personne et j’ai perdu au Cache-cache.",
    "Try again": "Réessayer",
    "Two faces recognized": "Deux visages reconnus",
    "Use the blinking cubes.": "Utilise les cubes qui clignotent.",
    "Well done!": "Bravo !",
    "blue": "bleu",
    "cleaning": "nettoyage",
    "connected": "connecté",
    "cube moved out of my sight": "cube déplacé hors de ma vue",
    "detected": "détecté",
    "face seen": "visage vu",
    "game completed": "partie terminée",
    "green": "vert",
    "it has moved since": "il a bougé depuis",
    "person left": "personne partie",
    "red": "rouge",
    "return to charger": "retour au chargeur",
    "seen by the camera": "vu par la caméra",
    "sleep on the charger": "sommeil sur le chargeur",
    "sound": "son",
    "touched": "touché",
    "vocalization": "vocalisation",
    "wants to play": "envie de jouer",
    "I am watching you; want to play?": "Je te regarde, tu veux jouer ?",
    "open palm": "paume ouverte"
}


def demo_text(english):
    return DEMO_TRANSLATIONS.get(english, english) if i18n.language() == 'fr' else english


def localize_demo(value):
    if isinstance(value, dict):
        localized = {}
        text_fields = {
            'message', 'reason', 'age', 'stade_label', 'explication', 'phase_label',
            'level_label', 'label', 'phrase', 'texte', 'text', 'libelle', 'name', 'cause', 'state',
            'last_result', 'raison', 'confirmation', 'geste',
        }
        for key, item in value.items():
            if key == 'mood_cause':
                localized[key] = {dimension: demo_text(cause) for dimension, cause in item.items()}
            elif key in text_fields and isinstance(item, str):
                localized[key] = demo_text(item)
            else:
                localized[key] = localize_demo(item)
        return localized
    if isinstance(value, list):
        return [localize_demo(item) for item in value]
    return value


def status():
    result = {
        'phase': 'connected', 'error': None, 'lifecycle': 'awake', 'firmware': 2381,
        'rencontre': {'enabled': True, 'paired': False, 'state': 'pairing', 'code': '123456',
                      'local_confirmed': False, 'interface': '192.0.2.10', 'port': 41010,
                      'peer': '192.0.2.11', 'peer_port': 41011, 'meetings': 2,
                      'familiar': False, 'error': None, 'visual_detection': False},
        'voix': {'vocalisations': True, 'stade': 'prenoms', 'vocabulaire': 3,
                 'mots': [{'texte': 'bonjour', 'depuis': '2026-11-22T10:00:00Z'},
                          {'texte': 'jouer', 'depuis': '2026-11-24T10:00:00Z'},
                          {'texte': 'Léa', 'depuis': '2026-11-25T10:00:00Z'}],
                 'derniere_parole': {'type': 'word', 'texte': 'bonjour', 'emotion': 'joie'}},
        'mains': {'disponible': True, 'raison': 'Simulated demonstration, without a camera.',
                  'mains_vues': 1, 'geste': 'open palm', 'dernier_signe': 'BONJOUR',
                  'confirmation': 'Did you sign PLAY?',
                  'gestes': [{'nom': 'stop', 'action': 'stop', 'type': 'gesture', 'personne': 'personne:Léa'}],
                  'signes': [{'nom': 'BONJOUR', 'action': 'BONJOUR', 'type': 'sign', 'personne': 'personne:Léa'}],
                  'couleurs': [{'personne': 'personne:Léa', 'nom': 'bleu', 'confiance': .72},
                               {'personne': 'personne:Léa', 'nom': 'rouge', 'confiance': .65}]},
        'regard': {'follower': 'driving', 'target_kind': 'cube', 'point': [.6, .4]},
        'telemetry': {'battery_voltage': 3.98, 'battery_percent': 72, 'charging': False, 'status': 0,
                      'head_deg': 12.0, 'lift_mm': 32.0, 'left_mmps': 0.0, 'right_mmps': 0.0,
                      'x_mm': 182.0, 'y_mm': -36.0, 'heading_rad': 0.4, 'age_s': 0.0},
        'companion': {'enabled': True, 'stopped': False, 'state': 'watching', 'reason': 'I am watching you; want to play?',
                      'low_battery_voltage': 3.5, 'battery_low_voltage': 3.7, 'battery_critical_voltage': 3.6,
                      'wheels': True, 'explore': True, 'orientation': 'upright', 'reacting': False,
                      'charger_known': True,
                      'mood': {'confiance': 0.42, 'envie_de_jouer': 0.55, 'sociabilite': 0.1, 'calme': -0.36},
                      'mood_cause': {'confiance': '2 cubes found', 'envie_de_jouer': '1 successful game',
                                     'sociabilite': '1 face found', 'calme': '4 taps'}},
        'life': {'name': 'Pixel', 'born_at': '2026-11-21T10:00:00Z', 'newborn': False,
                 'first_face': False, 'known_faces': 1, 'invite': False, 'reunion_days': None},
        'vie': {'age': '7 days', 'age_s': 604800, 'stade': 'enfant', 'stade_label': 'Child',
                'prochain_stade': 'adulte', 'besoins_prochain_stade': {'days': 23, 'visits': 9, 'games': 6, 'skills': 0},
                'explication': 'To become an adult, he needs 23 more days of age, 9 visits and 6 games.',
                'phase': 'journee', 'phase_label': 'Daytime', 'vacances': False,
                'jeux_debloques': ['feu_vert', 'memoire_cubes']},
        'besoins': {'repos': {'valeur': .8, 'cause': 'sleep on the charger'},
                    'jeu': {'valeur': .65, 'cause': '2 games played'},
                    'entretien': {'valeur': .9, 'cause': 'cleaning'}},
        'vision': {'enabled': True, 'faces': 2, 'name': 'Léa', 'autonomy': True, 'searching': False,
                   'search_reason': None},
        'camera': True, 'motion': False, 'volume_percent': 40, 'voice_variant': 'fr',
        'game': {'name': 'feu_vert', 'state': 'idle', 'active': False, 'object_id': None, 'level': 1, 'automatic': True,
                 'level_label': 'Relaxed', 'response_s': 2.4, 'round': 0, 'total_rounds': 6,
                 'reason': None, 'score': 0, 'best_ms': None, 'results': []},
        'progress': {'level': 1, 'played': 4, 'storage': 'saved', 'recovered': False,
                     'levels': [{'played': 2, 'best_score': 6, 'best_ms': 298.0},
                                {'played': 2, 'best_score': 5, 'best_ms': 341.0}, {}, {}],
                     'recent': [{'level': 0, 'score': 5, 'automatic': True}, {'level': 0, 'score': 6, 'automatic': True},
                                {'level': 1, 'score': 4, 'automatic': True}, {'level': 1, 'score': 5, 'automatic': True}],
                     'level_options': [{'level': 0, 'label': 'Discovery', 'response_s': 3.2},
                                       {'level': 1, 'label': 'Relaxed', 'response_s': 2.4},
                                       {'level': 2, 'label': 'Lively', 'response_s': 1.7},
                                       {'level': 3, 'label': 'Fast', 'response_s': 1.2}]},
        'program': {'state': 'idle', 'active': False, 'reason': 'No sequence in progress.', 'results': [],
                    'variables': {}, 'cleanup_errors': []},
        'objects': [{'factory_id': 11, 'type': 'Block_LIGHTCUBE1', 'type_value': 1, 'rssi': 58, 'saved': True, 'connected': True},
                    {'factory_id': 12, 'type': 'Block_LIGHTCUBE2', 'type_value': 2, 'rssi': 63, 'saved': True, 'connected': False},
                    {'factory_id': 13, 'type': 'Block_LIGHTCUBE3', 'type_value': 3, 'rssi': 70, 'saved': True, 'connected': False}],
        'cubes_multi': {'confirmed': False, 'diagnostic_running': False,
                        'last_result': 'Demonstration: no manual diagnostics requested.',
                        'cubes': [{'number': n, 'connected': n == 1, 'state': 'connected' if n == 1 else 'detected'} for n in (1, 2, 3)]},
        'cubes': [{'object_id': 1, 'factory_id': 11, 'type': 'Block_LIGHTCUBE1', 'color': 'blue'}],
        'world': {'cube1': {'etat': 'deplace', 'position': [210.0, 40.0], 'repere_valide': True, 'depuis_s': 130.0,
                            'raison': 'it has moved since', 'incertitude_mm': 20,
                            'phrase': 'I saw it there 2 min ago; it has moved since; I need to look for it.'},
                  'cube2': {'etat': 'connu', 'position': [120.0, -90.0], 'repere_valide': True, 'depuis_s': 40.0,
                            'raison': 'seen by the camera', 'incertitude_mm': 18,
                            'phrase': 'I saw it there 40 s ago; nothing indicates it has moved.'},
                  'cube3': {'etat': 'inconnu', 'position': None, 'repere_valide': False, 'depuis_s': None,
                            'raison': '', 'incertitude_mm': None, 'phrase': "I haven't seen it."}},
        'docking': {'state': 'idle', 'active': False, 'home_known': True},
        'charger_exit': {'state': 'idle', 'active': False},
        'firmware_details': {'message': 'Firmware 2381 reported by the robot.', 'build': 'DEVELOPMENT',
                             'expected_version': 2381, 'schema_relation': 'reference_match'},
        'events': [{'message': m, 'at': NOW - i * 40} for i, m in enumerate(reversed([
            'Companion ready', 'Left the charger', 'A little walk around the charger',
            'A cube!', 'Two faces recognized', 'A little show for Léa', 'Called by his name: he responds']))],
    }
    # Skills appear in His journal once body discovery has measured them.
    result['apprentissage'] = {'competences': []}
    return result


# Demonstration snapshots only: each effect uses the public status contract.
CAMERA_EFFECT_STATES = {
    'dirty-mid': {'besoins': {'entretien': {'valeur': .5}}},
    'dirty-low': {'besoins': {'entretien': {'valeur': .2}}},
    'tired': {'besoins': {'repos': {'valeur': .5}}},
    'exhausted': {'besoins': {'repos': {'valeur': .2}}},
    'bored': {'besoins': {'jeu': {'valeur': .2}}},
    'win': {'camera_effects': {'shaken': False, 'reward': {'kind': 'win', 'id': 1, 'remaining_s': 4}}},
    'hearts': {'camera_effects': {'shaken': False, 'reward': {'kind': 'hearts', 'id': 2, 'remaining_s': 4}}},
    'shaken': {'camera_effects': {'shaken': True}},
    'face': {'vision': {'boxes': [{'name': 'Léa', 'x': .53, 'y': .19, 'width': .22, 'height': .31, 'remaining_s': 2}]}},
    'back': {'companion': {'orientation': 'on_back'}},
    'battery': {'telemetry': {'battery_voltage': 3.4, 'battery_percent': 0}},
    'evening': {'vie': {'phase': 'soiree', 'phase_label': 'Evening'}},
    'pause': {'companion': {'stopped': True}},
    'returning': {'besoins': {'repos': {'valeur': .5}}, 'companion': {'rest_return': {'active': True}}},
    'combined': {'besoins': {'repos': {'valeur': .5}, 'jeu': {'valeur': .2}, 'entretien': {'valeur': .5}},
                 'vie': {'phase': 'soiree', 'phase_label': 'Evening'}},
    'back-empty': {'companion': {'orientation': 'on_back'}},
    'battery-empty': {'telemetry': {'battery_voltage': 3.4, 'battery_percent': 0}},
    'pause-empty': {'companion': {'stopped': True}},
    'reduced': {'besoins': {'repos': {'valeur': .5}, 'entretien': {'valeur': .2}},
                'camera_effects': {'shaken': False, 'reward': {'kind': 'hearts', 'id': 3, 'remaining_s': 4}}},
}


def merge_snapshot(snapshot, changes):
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(snapshot.get(key), dict):
            merge_snapshot(snapshot[key], value)
        else:
            snapshot[key] = value


class DemoRobot:
    def __init__(self, language=None):
        i18n.set_language(language or os.environ.get('COZMONAUTE_LANG', 'en'))
        self.lock = threading.Lock()
        self.image = None
        self.game_demo = None
        self.stopped = False
        self.camera_enabled = False
        self.maintenance_value = .9
        self.camera_demo = None
        self._tmp = tempfile.TemporaryDirectory()
        self.media = MediaLibrary(self._tmp.name, creations_root=Path(self._tmp.name) / 'creations')

    def status(self):
        snapshot = status()
        snapshot['camera'] = self.camera_enabled
        snapshot['besoins']['entretien']['valeur'] = self.maintenance_value
        snapshot['companion'].update(stopped=self.stopped, enabled=not self.stopped)
        if self.camera_demo:
            merge_snapshot(snapshot, CAMERA_EFFECT_STATES[self.camera_demo])
        if self.game_demo:
            snapshot['game'] = self.game_demo
            if self.game_demo['name'] == 'memoire_cubes':
                snapshot['cubes'] = [{'object_id': n - 1, 'factory_id': n + 10,
                                      'type': 'Block_LIGHTCUBE' + str(n), 'color': 'blue'} for n in (1, 2, 3)]
                snapshot['cubes_multi'].update(confirmed=True, connected_count=3,
                    cubes=[{'number': n, 'connected': True, 'state': 'connected'} for n in (1, 2, 3)])
        return localize_demo(snapshot)

    def declare_maintenance(self, action='cleaning'):
        self.maintenance_value = 1.0
        return self.status()['besoins']

    def command(self, action, data):
        if action == 'camera':
            self.camera_enabled = data['enabled']
            return
        from cozmonaute.animation_editor import parse_timeline, preview_timeline
        if action == 'game_play':
            self.game_demo = {'name': data['name'], 'active': False, 'state': 'idle', 'score': 0,
                              'preparation': {'name': data['name'], 'state': 'blinking',
                                              'message': 'Use the blinking cubes.'}}
            return
        if action == 'resume':
            self.stopped = False
            return
        if action in ('stop', 'game_stop'):
            self.stopped = action == 'stop'
            self.game_demo = None
            return
        if action == 'creation_preview':
            return preview_timeline(parse_timeline(data['document']))
        if action == 'creation_load':
            return self.media.creations.get(data['kind'], data['name'])
        if action == 'creation_save':
            document = parse_timeline(data['document']).to_document()
            self.media.creations.save(document)
            return document

    def diagnostics(self):
        return {}

    def memory_view(self):
        def at(minutes):
            return time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(NOW - minutes * 60))
        return localize_demo({'state': 'open', 'robot': '00c0ffee', 'message': None, 'partage_noms': False, 'partage_possible': True,
                'vie': {'naissance_a': '2026-11-21T10:00:00Z', 'nom': 'Pixel'},
                'jalons': [{'date': at(30), 'type': 'anniversaire', 'texte': 'Pixel is celebrating his first week!'},
                           {'date': '2026-11-24T10:00:00Z', 'type': 'stade', 'texte': 'Pixel becomes a child'},
                           {'date': '2026-11-21T10:00:00Z', 'type': 'naissance', 'texte': "Pixel's birth"}],
                'episodes': [
                    {'kind': 'jeu', 'activities': ['feu_vert'], 'participants': ['personne:1'],
                     'started_at': at(6), 'ended_at': at(6), 'outcome': 'won', 'shared': True,
                     'feeling': {'label': 'wants to play'}, 'nature': 'déduction', 'complete': True},
                    {'kind': 'jeu', 'activities': ['cache_cache'], 'participants': ['personne:1'],
                     'started_at': at(75), 'ended_at': at(75), 'outcome': 'lost', 'shared': True,
                     'feeling': None, 'nature': 'déduction', 'complete': True}],
                'reflections': [{'day': at(0)[:10],
                                 'text': 'Today I played twice with someone and lost at Hide and Seek.',
                                 'nature': 'interprétation', 'complete': True, 'transient': True}],
                'personnes': [{'sujet': 'personne:Léa', 'nom': 'Léa'}],
                'souvenirs': [
                    {'date': at(2), 'type': 'touche', 'libelle': 'touched', 'sujet': None, 'personne': None,
                     'donnees': {}},
                    {'date': at(6), 'type': 'jeu_fini', 'libelle': 'game completed', 'sujet': None, 'personne': None,
                     'donnees': {'jeu': 'feu_vert', 'score': 5, 'manches': 6, 'niveau': 1}},
                    {'date': at(9), 'type': 'objet_deplace_hors_vue', 'libelle': 'cube moved out of my sight',
                     'sujet': 'cube2', 'personne': None, 'donnees': {}},
                    {'date': at(14), 'type': 'visage_vu', 'libelle': 'face seen', 'sujet': 'personne:Léa',
                     'personne': 'Léa', 'donnees': {}},
                    {'date': at(80), 'type': 'personne_partie', 'libelle': 'person left', 'sujet': 'personne:Léa',
                     'personne': 'Léa', 'donnees': {'duree_s': 540, 'personnes_reconnues': 1}},
                    {'date': at(95), 'type': 'retour_chargeur', 'libelle': 'return to charger', 'sujet': None,
                     'personne': None, 'donnees': {}}]})


class DemoPlanner:
    """Fixed, local proposal for screenshots; no external inference or robot command."""
    running = False

    def snapshot(self):
        return {'available': True, 'selected': 'api', 'config': {
            'provider': 'api', 'api_type': 'openai', 'base_url': '', 'model': ''}}

    def cancel(self):
        pass

    def run(self, robot, data, *, launch=True):
        from cozmonaute.programs import compile_program
        document = {'format': 'cozmo-rea.program', 'version': 1, 'name': 'A little hello',
                    'steps': [{'op': 'face', 'name': 'rea:bonjour'},
                              {'op': 'speech', 'text': 'Hello!'},
                              {'op': 'sound', 'name': 'rea:bonjour'}]}
        return {'program': localize_demo(document), 'summary': compile_program(document).summary()}


def main():
    global OUT
    options = screenshot_arguments(OUT)
    OUT = options.output
    demo = DemoRobot(options.lang)
    server = ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('COZMO_SCREENSHOT_PORT', '41000'))), make_handler(demo, planner=DemoPlanner()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_address[1]}/'

    from playwright.sync_api import sync_playwright  # noqa: E402

    SHOTS = [
        # name, viewport, colour scheme, view, full page
        ('compagnon-clair', (1440, 900), 'light', 'companion:live'),
        ('compagnon-direct-mobile', (390, 844), 'light', 'companion:live'),
        ('compagnon-mobile-sombre', (390, 844), 'dark', 'companion'),
        ('compagnon-nettoye-mobile', (390, 844), 'light', 'companion:cleaned'),
        ('compagnon-320', (320, 844), 'light', 'companion'),
        ('journal-clair', (1440, 900), 'light', 'journal'),
        ('journal-mobile-sombre', (390, 844), 'dark', 'journal'),
        ('apprendre-clair', (1440, 900), 'light', 'teach'),
        ('apprendre-mobile', (390, 844), 'light', 'teach'),
        ('compagnon-arrete-mobile', (390, 844), 'light', 'companion:stopped'),
        ('compagnon-arrete-clair', (1440, 900), 'light', 'companion:stopped'),
        ('memoire-clair', (1440, 900), 'light', 'settings:memory'),
        ('memoire-mobile-sombre', (390, 844), 'dark', 'settings:memory'),
        ('rencontre-clair', (1440, 900), 'light', 'settings:meeting'),
        ('rencontre-mobile-sombre', (390, 844), 'dark', 'settings:meeting'),
        ('creation-clair', (1440, 900), 'light', 'studio:creations'),
        ('creation-mobile-sombre', (390, 844), 'dark', 'studio:creations'),
        ('studio-sombre', (1440, 900), 'dark', 'studio'),
        ('studio-demander-mobile', (390, 844), 'light', 'studio:ask'),
        ('studio-proposition-mobile', (390, 844), 'light', 'studio'),
        ('studio-expressions-clair', (1440, 900), 'light', 'studio:expressions'),
        ('studio-expressions-mobile', (390, 844), 'light', 'studio:expressions'),
        ('cubes-clair', (1440, 900), 'light', 'jeux:memory'),
        ('jeux-mobile-clair', (390, 844), 'light', 'jeux'),
        ('jeux-liste-clair', (1440, 900), 'light', 'jeux'),
        ('jeux-partie-mobile', (390, 844), 'light', 'jeux:playing'),
        ('jeux-partie-clair', (1440, 900), 'light', 'jeux:playing'),
        ('jeux-fin-mobile', (390, 844), 'light', 'jeux:finished'),
        ('jeux-fin-clair', (1440, 900), 'light', 'jeux:finished'),
        ('jeux-echec-mobile', (390, 844), 'light', 'jeux:failed'),
        ('jeux-echec-clair', (1440, 900), 'light', 'jeux:failed'),
        ('mobile-clair', (390, 844), 'light', 'companion'),
        ('mobile-sombre', (390, 844), 'dark', 'explore'),
    ]
    SHOTS.extend(('camera-effet-' + effect, (390, 844), 'light', 'companion:fx-' + effect)
                 for effect in CAMERA_EFFECT_STATES)
    SHOTS.append(('camera-explorer-sans-effet', (390, 844), 'light', 'explore:fx-combined'))
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=['--no-sandbox'])  # CHROME=None : navigateur de Playwright
        for name, (w, h), scheme, view in SHOTS:
            if options.shots and not any(part in name for part in options.shots):
                continue
            demo.game_demo = None
            ctx = browser.new_context(viewport={'width': w, 'height': h}, color_scheme=scheme,
                                      device_scale_factor=2 if w < 600 else 1, locale=options.lang)
            view, _, mode = view.partition(':')
            demo.camera_demo = mode.removeprefix('fx-') if mode.startswith('fx-') else None
            demo.stopped = mode == 'stopped'
            demo.camera_enabled = mode in ('live', 'cleaned') or bool(demo.camera_demo and not demo.camera_demo.endswith('-empty'))
            demo.maintenance_value = .2 if mode == 'cleaned' else .9
            if mode in ('finished', 'playing'):
                demo.game_demo = {'name': 'feu_vert', 'state': 'finished' if mode == 'finished' else 'ready',
                                  'active': mode == 'playing', 'score': 5, 'round': 6, 'total_rounds': 6,
                                  'phrase': 'Well done!' if mode == 'finished' else 'Green: tap the cube!',
                                  'best_ms': 410, 'results': [{'round': n, 'outcome': 'hit' if n < 6 else 'miss',
                                                            'elapsed_ms': 410} for n in range(1, 7)]}
            elif mode == 'failed':
                demo.game_demo = {'name': 'memoire_cubes', 'active': False, 'state': 'idle',
                                  'preparation': {'name': 'memoire_cubes', 'state': 'failed',
                                                  'message': 'Cube 3 is asleep. Shake it, then touch Try again.'}}
            page = ctx.new_page()
            if demo.camera_demo == 'reduced':
                page.emulate_media(reduced_motion='reduce')
            if demo.camera_enabled:
                scene = Path(__file__).resolve().parents[1] / 'tests/fixtures/camera-demo.svg'
                page.route('**/api/camera', lambda route: route.fulfill(
                    status=200, content_type='image/svg+xml', body=scene.read_bytes()))
            pause_after_frame = demo.camera_demo == 'pause'
            if pause_after_frame:
                demo.camera_demo = None
            page.goto(url + ('settings#' + mode if view == 'settings' else '#' + view))
            page.wait_for_selector('#workspace[data-online="true"]')
            if view == 'settings':
                page.wait_for_selector('#settings-panel-' + mode + ':not([hidden])')
                if mode in ('memory', 'meeting'):
                    if mode == 'memory':
                        page.wait_for_function("document.querySelector('#memory-name').value === 'Pixel' && document.querySelector('#memory-status').textContent.length > 0")
                    else:
                        page.wait_for_selector('#meeting-pair:not([disabled])')
            if view not in ('settings', 'journal', 'teach'):
                page.click(f'.activity-nav [data-view="{view}"]')
            page.wait_for_timeout(1200)
            if demo.camera_enabled:
                page.wait_for_selector('#image:not([hidden])')
            if pause_after_frame:
                demo.camera_demo = 'pause'
                page.evaluate('poll()')
                page.wait_for_selector('#companion-feed[data-effect=stopped]')
            if demo.camera_demo:
                page.wait_for_function("document.querySelector('#companion-feed').dataset.effect !== undefined")
            if mode == 'cleaned':
                page.click('#life-maintenance')
                page.get_by_text(demo_text('Cleaned'), exact=True).wait_for()
            if view == 'journal':
                page.wait_for_selector('#memory-episodes li')
            elif view == 'teach':
                page.locator('#face-enroll > summary').click()
            if view == 'studio' and not mode:
                page.fill('#studio-request', 'Fais un petit bonjour, puis dis bonjour et joue un son.')
                page.click('#studio-run')
                page.wait_for_selector('#studio-plan:not([hidden])')
            if mode == 'memory' and view == 'jeux':
                page.click('[data-game="memoire_cubes"]')
                page.locator('#game-status', has_text=demo_text('Use the blinking cubes.')).wait_for()
            if mode in ('creations', 'expressions', 'ask'):
                if mode == 'creations':
                    page.fill('#studio-request', 'Fais un petit bonjour.')
                    page.click('#studio-run')
                    page.wait_for_selector('#studio-plan:not([hidden])')
                    page.click('#studio-save')
                    page.locator('#studio-save:disabled').wait_for()
                page.click('#studio-tab-' + mode)
            else:
                page.evaluate('window.scrollTo(0, 0)')
            assert page.locator('#settings-tab-workshop, #mode-toggle, [data-advanced]').count() == 0
            page.screenshot(path=str(OUT / f'{name}.png'), full_page=view in ('companion', 'journal', 'teach', 'settings'))
            ctx.close()
        browser.close()
    server.shutdown()
    print('captures :', ', '.join(s[0] for s in SHOTS))


if __name__ == "__main__":
    main()
