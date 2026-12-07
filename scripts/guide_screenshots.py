"""Capture reproducible guide images with a demo robot.

    uv run --with playwright python scripts/guide_screenshots.py [OUTPUT] [FILTER ...] [--lang en|fr]

English is the default; COZMONAUTE_LANG also selects the language. Images default
to docs/guide/img/. Robot name, date and time are fixed, motion is reduced and
each Shot defines a view, scenario, crop and numbered callouts. Use Playwright's
browser or set CHROME to a browser binary.
"""
import datetime
import os
import sys
import threading
import zoneinfo
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import screenshots as base  # noqa: E402

from cozmonaute.__main__ import make_handler  # noqa: E402

OUT = ROOT / 'docs/guide/img'
CHROME = os.environ.get('CHROME')
TZ = zoneinfo.ZoneInfo('Europe/Paris')
WHEN = datetime.datetime(2026, 12, 6, 14, 30, tzinfo=TZ)
base.DEMO_TRANSLATIONS.setdefault("I'm looking at you, want to play?", 'Je te regarde, tu veux jouer\u00a0?')
base.NOW = WHEN.timestamp()  # events and memory dates of the demo are relative to this instant
NAME = 'Pixel'
PHONE, DESKTOP = (390, 844), (1280, 800)
MARGIN = 16

# Every need in the same level.
NEEDS = {
    'ok': {'besoins': {'repos': {'valeur': .9}, 'jeu': {'valeur': .9}, 'entretien': {'valeur': .9}}},
    'mid': {'besoins': {'repos': {'valeur': .5}, 'jeu': {'valeur': .5}, 'entretien': {'valeur': .5}}},
    'low': {'besoins': {'repos': {'valeur': .2}, 'jeu': {'valeur': .2}, 'entretien': {'valeur': .2}}},
}
# Scenarios on top of the camera-effect states of scripts/screenshots.py.
SCENARIOS = {
    'offline': {'phase': 'disconnected', 'lifecycle': None, 'telemetry': None, 'companion': {'enabled': False},
                'camera': False, 'vision': {'enabled': False, 'faces': 0, 'name': None}},
    'error': {'phase': 'error', 'error': None, 'telemetry': None, 'companion': {'enabled': False}},
    'asleep': {'lifecycle': 'asleep', 'companion': {'state': 'sleeping', 'reason': 'Il dort.'}},
    'newborn': {'life': {'name': None, 'newborn': True, 'invite': True, 'known_faces': 0},
                'vision': {'name': None, 'faces': 0}},
    'charging': {'vision': {'name': None, 'faces': 0}, 'telemetry': {'status': 0x1000, 'charging': True, 'battery_voltage': 4.2, 'battery_percent': 100}},
    'lifted': {'telemetry': {'status': 0x8}},
}
SCENARIOS.update({'needs-' + key: value for key, value in NEEDS.items()})


class DemoSettings:
    """Connection settings with fixed, neutral values (never read from the real machine)."""

    def snapshot(self):
        return {'robot_ip': '172.31.1.1', 'wifi_ssid': 'Cozmo_ABC123', 'has_wifi_password': False, 'error': None,
                'wifi': {'available': True, 'state': 'idle', 'message': ''}}

    def wifi_networks(self):
        return {'available': True, 'error': None,
                'networks': [{'ssid': 'Cozmo_ABC123', 'active': False, 'signal': 74}]}


class GuideRobot(base.DemoRobot):
    """DemoRobot with scenarios, a fixed name and a fixed clock."""

    def __init__(self):
        super().__init__()
        self.scenario = None
        real = self.media.voice_settings

        def fixed_voices():
            data = real()
            for index, voice in enumerate(data['catalog']):
                voice['installed'] = index == 0
            return data
        self.media.voice_settings = fixed_voices

    def status(self):
        snapshot = super().status()
        snapshot['life']['name'] = NAME
        if self.scenario:
            base.merge_snapshot(snapshot, SCENARIOS[self.scenario])
        return base.localize_demo(snapshot)

    def save_creation(self, name, label):
        """A small animation, as the assistant would produce it, for the creations list."""
        import json
        document = {'format': 'cozmo-rea.program', 'version': 1, 'name': label,
                    'steps': [{'op': 'face', 'name': 'rea:bonjour'}, {'op': 'head', 'degrees': 20},
                              {'op': 'sound', 'name': 'rea:bonjour'}]}
        item = self.media.studio_creations.save(json.dumps(document, ensure_ascii=False))
        path = self.media.studio_creations.root / (item['id'] + '.json')
        stamp = 1796558401 if name == 'petit_bonjour' else 1796558400
        os.utime(path, (stamp, stamp))



@dataclass
class Badge:
    n: int
    selector: str
    anchor: str = 'tl'  # tl, tr, bl, br, l, r, t, b, c
    dx: int = 0
    dy: int = 0


@dataclass
class Shot:
    name: str
    size: tuple = DESKTOP
    scheme: str = 'light'
    view: str = 'companion'          # companion, explore, jeux, studio, journal, teach or settings:<tab>
    scenario: str | None = None      # key of SCENARIOS or of base.CAMERA_EFFECT_STATES
    camera: bool = True              # serve the demo scene as camera image
    crop: tuple = ()                 # selectors to keep; empty = whole viewport
    badges: tuple = ()
    scroll: str | None = None        # selector scrolled near the top of the viewport
    prepare: str | None = None       # named preparation step, see prepare()
    stopped: bool = False
    cleaned: bool = False
    lang: str | None = None          # fixed language of this capture; default = the run language
    pick: str | None = None          # selector scrolled into the frame and highlighted by the badges


BADGE_JS = """(badges) => {
  const size = 28;
  for (const b of badges) {
    const el = document.querySelector(b.selector);
    if (!el) throw new Error('badge: not found ' + b.selector);
    const r = el.getBoundingClientRect();
    const pos = {tl: [r.left, r.top], tr: [r.right, r.top], bl: [r.left, r.bottom], br: [r.right, r.bottom],
                 l: [r.left, r.top + r.height / 2], r: [r.right, r.top + r.height / 2],
                 t: [r.left + r.width / 2, r.top], b: [r.left + r.width / 2, r.bottom],
                 c: [r.left + r.width / 2, r.top + r.height / 2]}[b.anchor];
    const dot = document.createElement('div');
    dot.className = 'guide-badge';
    dot.textContent = String(b.n);
    dot.style.cssText = `position:fixed;z-index:2147483647;width:${size}px;height:${size}px;border-radius:50%;` +
      `background:#2ee6d6;color:#08201f;font:700 15px/${size}px system-ui,sans-serif;text-align:center;` +
      `box-shadow:0 0 0 2px #fff,0 2px 6px rgba(0,0,0,.35);pointer-events:none;` +
      `left:${Math.min(Math.max(pos[0] - size / 2 + b.dx, 6), innerWidth - size - 6)}px;` +
      `top:${Math.min(Math.max(pos[1] - size / 2 + b.dy, 6), innerHeight - size - 6)}px;`;
    document.body.append(dot);
  }
}"""

FREEZE_CSS = """
*, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent !important;
  scroll-behavior: auto !important; }
"""


def union_clip(page, selectors, size):
    """Bounding box of the selectors plus a margin, clamped to the viewport."""
    boxes = page.evaluate("""(selectors) => selectors.map(s => {
        const el = document.querySelector(s);
        if (!el) throw new Error('crop: not found ' + s);
        const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })
        .concat([...document.querySelectorAll('.guide-badge')].map(el => {
          const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }))""", list(selectors))
    left = max(0, min(b[0] for b in boxes) - MARGIN)
    top = max(0, min(b[1] for b in boxes) - MARGIN)
    right = min(size[0], max(b[2] for b in boxes) + MARGIN)
    bottom = min(size[1], max(b[3] for b in boxes) + MARGIN)
    return {'x': round(left), 'y': round(top), 'width': round(right - left), 'height': round(bottom - top)}


CAMERA = '#robot-panel .camera'
MOODS = '.camera-moods'
# The three mood icons, numbered 1 (Repos), 2 (Jeu), 3 (Soins).
MOOD_BADGES = (Badge(1, '#mood-repos-info', 't', 0, -2), Badge(2, '#mood-jeu', 't', 0, -2),
               Badge(3, '#life-maintenance', 't', 0, -2))
MOON_BADGES = (Badge(1, '#mood-repos', 't', 0, -2), Badge(2, '#mood-jeu', 't', 0, -2),
               Badge(3, '#life-maintenance', 't', 0, -2))

SHOTS = [
    # --- 01 Getting started
    Shot('01-getting-started-offline-phone', PHONE, scenario='offline', camera=False,
         badges=(Badge(1, '#hero-action', 'tr', -4, -4), Badge(2, '#settings-open', 'bl', 0, 4))),
    Shot('01-getting-started-settings-connection-desktop', DESKTOP, view='settings:connection', scenario='offline', camera=False,
         crop=('#settings-panel-connection',),
         badges=(Badge(1, '#ip', 'tl', 0, 0), Badge(2, '#wifi-ssid', 'tl', 0, 0), Badge(3, '#wifi-password', 'tl', 0, 0),
                 Badge(4, '#connection-save', 'tr', -4, -6), Badge(5, '#wifi-connect', 'tr', -4, -6))),
    Shot('01-getting-started-wake-phone', PHONE, scenario='asleep', camera=False,
         badges=(Badge(1, '#hero-action', 'tr', -4, -4),)),
    Shot('01-getting-started-naming-phone', PHONE, view='teach', scenario='newborn', camera=False,
         crop=('#life-invite',), badges=(Badge(1, '#life-name', 'tl', 0, 0), Badge(2, '#life-name-save', 'tr', -4, -6),
                                         Badge(3, '#life-meet', 'tr', -4, -6))),
    # --- 02 Companion
    Shot('02-companion-desktop', DESKTOP, scenario='needs-ok',
         badges=(Badge(1, '.activity-nav', 'tl', 8, -2), Badge(2, '#settings-open', 'bl', 0, 6), Badge(3, '#stop', 'br', -6, 2),
                 Badge(4, '#camera', 'tl', -4, -2), Badge(5, '.voice-help summary', 'tr', -4, 4),
                 Badge(6, '#mood-repos-info', 'b', 0, 8), Badge(7, '#mood-jeu', 'b', 0, 8), Badge(8, '#life-maintenance', 'b', 0, 8),
                 Badge(9, '#hero-title', 'l', 0, 0), Badge(10, '.companion-links a:first-child', 'r', 20, 0),
                 Badge(11, '.companion-links a:last-child', 'r', 20, 0))),
    Shot('02-companion-phone', PHONE, scenario='needs-ok',
         badges=(Badge(1, '#camera', 'tl', -4, -2), Badge(2, '.voice-help summary', 'tr', -4, 4),
                 Badge(3, '#mood-repos-info', 'b', 0, 8), Badge(4, '#mood-jeu', 'b', 0, 8), Badge(5, '#life-maintenance', 'b', 0, 8),
                 Badge(6, '#hero-title', 'tr', -6, -10))),
    Shot('02-companion-phone-dark', PHONE, scheme='dark', scenario='needs-ok'),
    # README images (no callouts): python scripts/guide_screenshots.py assets/screenshots readme-
    Shot('readme-companion', DESKTOP, scenario='needs-ok'),
    Shot('readme-phone-light', PHONE, scenario='needs-ok'),
    Shot('readme-phone-dark', PHONE, scheme='dark', scenario='needs-ok'),
    Shot('readme-studio', PHONE, scheme='dark', view='studio', prepare='studio-plan'),
    Shot('readme-games', PHONE, view='jeux', camera=False),
    Shot('02-needs-good', PHONE, scenario='needs-ok', crop=(CAMERA,), badges=MOOD_BADGES),
    Shot('02-needs-mid', PHONE, scenario='needs-mid', crop=(CAMERA,), badges=MOON_BADGES),
    Shot('02-needs-low', PHONE, scenario='needs-low', crop=(CAMERA,), badges=MOON_BADGES),
    Shot('02-care-cleaned', PHONE, cleaned=True, crop=(CAMERA, '#hero-title'),
         badges=(Badge(1, '#life-maintenance', 'br', -10, 6), Badge(2, '#life-care-status', 'tl', 4, -4))),
    Shot('02-no-image-phone', PHONE, camera=False, scenario='needs-ok', crop=(CAMERA, '#hero-title'),
         badges=(Badge(1, '#camera-empty', 'c', 140, 0),)),
    Shot('02-journal-desktop', DESKTOP, view='journal', crop=('#view-journal',)),
    Shot('02-teach-phone', PHONE, view='teach', scenario='needs-ok', camera=False, prepare='teach-open',
         crop=('#view-teach',)),
    Shot('02-stop-phone', PHONE, scenario='pause',
         badges=(Badge(1, '#stop', 'tl', 2, -2), Badge(2, '#hero-action', 'tr', -4, -4))),
    Shot('02-held-phone', PHONE, scenario='lifted'),
    Shot('02-charger-phone', PHONE, scenario='charging'),
    # --- 03 Games
    Shot('03-games-list-phone', PHONE, view='jeux',
         badges=(Badge(1, '[data-game="feu_vert"]', 'tr', -6, 6), Badge(2, '[data-game="memoire_cubes"]', 'tr', -6, 6))),
    Shot('03-games-list-desktop', DESKTOP, view='jeux', crop=('.view-heading', '#game-list'),
         badges=(Badge(1, '[data-game="feu_vert"]', 'tr', -6, 6), Badge(2, '[data-game="memoire_cubes"]', 'tr', -6, 6))),
    Shot('03-games-preparation-phone', PHONE, view='jeux', prepare='memory-prepare', camera=False),
    Shot('03-games-playing-phone', PHONE, view='jeux', prepare='game-playing', camera=False,
         badges=(Badge(1, '#game-back', 'tr', 0, 0), Badge(2, '#game-status', 'tl', -6, -10), Badge(3, '#game-rules', 'tl', -6, -10))),
    Shot('03-games-finished-phone', PHONE, view='jeux', prepare='game-finished', camera=False,
         badges=(Badge(1, '#game-score', 'tl', 6, -6), Badge(2, '#game-results', 'tl', 6, -6), Badge(3, '#game-start', 'tr', -6, -6))),
    Shot('03-games-failed-phone', PHONE, view='jeux', prepare='game-failed', camera=False),
    Shot('03-settings-games-desktop', DESKTOP, view='settings:games', crop=('#settings-panel-games',),
         badges=(Badge(1, '#game-level', 'tr', -6, -6), Badge(2, '#game-progress', 'tl', -34, 0))),
    Shot('03-settings-cubes-desktop', DESKTOP, view='settings:cubes', crop=('#settings-panel-cubes',),
         badges=(Badge(1, '#cube-controls', 'tl', 6, 6), Badge(2, '#game-diagnose', 'tr', -4, -6))),
    # --- 04 Explore
    Shot('04-explore-desktop', DESKTOP, view='explore', scenario='needs-ok', crop=('.view-heading', '.explore-layout'),
         badges=(Badge(1, '#camera-slot-explore .camera', 'tl', 8, 8), Badge(2, '.direction', 'tl', 0, -6),
                 Badge(3, '#speed', 'tr', 4, -14), Badge(4, '#head', 'tr', 4, -14), Badge(5, '#lift', 'tr', 4, -14),
                 Badge(6, '#charger-exit', 'tl', 0, -8), Badge(7, '#charger-return', 'tr', 0, -8))),
    Shot('04-explore-phone', PHONE, view='explore', scenario='needs-ok',
         badges=(Badge(1, '#camera-slot-explore .camera', 'tl', 8, 8), Badge(2, '.direction', 'tl', 0, -6))),
    Shot('04-explore-phone-controls', PHONE, view='explore', scenario='needs-ok', scroll='.drive-panel', crop=('.drive-panel',),
         badges=(Badge(2, '.direction', 'tl', 0, -6), Badge(3, '#speed', 'tr', 4, -14), Badge(4, '#head', 'tr', 4, -14),
                 Badge(5, '#lift', 'tr', 4, -14), Badge(6, '#charger-exit', 'tl', 0, -8), Badge(7, '#charger-return', 'tr', 0, -8))),
    Shot('04-explore-face-search-desktop', DESKTOP, view='explore', scroll='.face-search', crop=('.face-search',),
         badges=(Badge(1, '#vision', 'tr', -4, -6), Badge(2, '#autonomy', 'tr', -4, -6), Badge(3, '#search', 'tr', -4, -6))),
    # --- 05 Studio
    Shot('05-studio-desktop', DESKTOP, view='studio', prepare='studio-plan',
         crop=('.studio-tabs', '#studio-request-layout'),
         badges=(Badge(1, '#studio-request', 'tr', -6, -6), Badge(2, '#studio-run', 'tr', -4, -6),
                 Badge(3, '#studio-launch', 'tr', -4, -6), Badge(4, '#studio-save', 'tr', -4, -6))),
    Shot('05-studio-phone', PHONE, view='studio',
         badges=(Badge(1, '#studio-request', 'tr', -6, -6), Badge(2, '#studio-run', 'tr', -4, -6))),
    Shot('05-studio-phone-dark', PHONE, scheme='dark', view='studio', prepare='studio-plan'),
    Shot('05-studio-suggestion-phone', PHONE, view='studio', prepare='studio-plan',
         badges=(Badge(1, '#studio-launch', 'tr', -4, -6), Badge(2, '#studio-save', 'tr', -4, -6),
                 Badge(3, '#studio-change', 'tr', -4, -6))),
    Shot('05-studio-expressions-desktop', DESKTOP, view='studio', prepare='studio-expressions',
         crop=('.studio-tabs', '#studio-panel-expressions'),
         badges=(Badge(1, '#media-search', 'tr', -6, -6), Badge(2, '#media-all', 'tr', -4, -6))),
    Shot('05-studio-expressions-phone', PHONE, view='studio', prepare='studio-expressions'),
    Shot('05-studio-creations-desktop', DESKTOP, view='studio', prepare='studio-creations',
         crop=('.studio-tabs', '#studio-panel-creations'),
         badges=(Badge(1, '[data-studio-play]', 't', 0, -4),
                 Badge(2, '#studio-creations li:first-child a', 't', 0, -4),
                 Badge(3, '#studio-import', 't', 0, -4))),
    Shot('05-studio-creations-phone', PHONE, view='studio', prepare='studio-creations'),
    Shot('05-studio-delete-phone', PHONE, view='studio', prepare='studio-delete'),
    Shot('05-settings-llm-desktop', DESKTOP, view='settings:llm', crop=('#settings-panel-llm',),
         badges=(Badge(1, '#llm-provider', 'tr', -6, -6), Badge(2, '#llm-save', 'tr', -4, -6))),
    # --- 06 Settings and memory
    Shot('06-settings-desktop', DESKTOP, view='settings:robot', crop=('.settings-tabs', '#settings-panel-robot'),
         badges=(Badge(1, '#settings-tab-connection', 'tl', 6, -10), Badge(2, '#settings-tab-voice', 'tl', 6, -10),
                 Badge(3, '#settings-tab-llm', 'tl', 6, -10), Badge(4, '#settings-tab-memory', 'tl', 6, -10),
                 Badge(5, '#settings-tab-meeting', 'tl', 6, -10), Badge(6, '#settings-tab-robot', 'tl', 6, -10),
                 Badge(7, '#settings-tab-games', 'tl', 6, -10), Badge(8, '#settings-tab-cubes', 'tl', 6, -10),
                 Badge(9, '#theme-toggle', 'tr', -4, -4))),
    Shot('06-settings-voice-desktop', DESKTOP, view='settings:voice', crop=('#settings-panel-voice',),
         badges=(Badge(1, '#voice-engine', 'tr', -6, -6), Badge(2, '#voice-test', 'tr', -4, -6))),
    Shot('06-memory-desktop', DESKTOP, view='settings:memory', crop=('#settings-panel-memory',),
         badges=(Badge(1, '#memory-name', 'tr', -6, -6), Badge(2, '#memory-holidays', 'tl', -34, 0),
                 Badge(3, '#memory-share-names', 'tl', -34, 0), Badge(4, '#memory-erase-person', 'tr', -4, -6),
                 Badge(5, '#memory-erase-all', 'tr', -4, -6))),
    Shot('06-memory-phone-dark', PHONE, scheme='dark', view='settings:memory'),
    Shot('06-journal-phone', PHONE, view='journal', crop=('#view-journal',)),
    Shot('06-microphone-phone', PHONE, prepare='mic-open', scenario='needs-ok', crop=(CAMERA, '.voice-help > div'),
         badges=(Badge(1, '.voice-help summary', 'tr', -4, 4), Badge(2, '#listen', 'tr', -4, -6))),
    Shot('06-language-selector-desktop', DESKTOP, view='settings:robot', crop=('[aria-labelledby="settings-interface-title"]',),
         badges=(Badge(1, '#interface-language', 'tr', -6, -6), Badge(2, '#theme-toggle', 'tr', -4, -6)), lang='en'),
    Shot('06-language-selector-fr-desktop', DESKTOP, view='settings:robot', crop=('[aria-labelledby="settings-interface-title"]',),
         badges=(Badge(1, '#interface-language', 'tr', -6, -6), Badge(2, '#theme-toggle', 'tr', -4, -6)), lang='fr'),
    Shot('06-language-companion-fr-phone', PHONE, scenario='needs-ok', lang='fr',
         badges=(Badge(1, '#mood-repos-info', 'b', 0, 8), Badge(2, '#mood-jeu', 'b', 0, 8), Badge(3, '#life-maintenance', 'b', 0, 8))),
    # --- 07 Safety
    Shot('07-stop-desktop', DESKTOP, scenario='pause', crop=('.topbar', '#robot-hero'),
         badges=(Badge(1, '#stop', 'bl', 4, 4), Badge(2, '#hero-action', 'tr', -4, -4))),
    Shot('07-charger-phone', PHONE, scenario='charging', crop=(CAMERA, '#robot-hero')),
    # --- 08 Troubleshooting
    Shot('08-connection-error-phone', PHONE, scenario='error', camera=False,
         badges=(Badge(1, '#hero-action', 'tr', -4, -4),)),
    Shot('08-no-image-desktop', DESKTOP, camera=False, crop=(CAMERA,), badges=(Badge(1, '#camera-empty', 'c', 140, 0),)),
]
# One capture per camera effect, cropped to the widget.
EFFECT_NAMES = {
    'dirty-low': 'blur', 'exhausted': 'eyelids', 'tired': 'tired', 'bored': 'colours', 'win': 'confetti',
    'hearts': 'hearts', 'face': 'face', 'back': 'back', 'battery': 'battery', 'evening': 'evening', 'pause': 'stop',
    'shaken': 'dizzy', 'returning': 'return-to-charger',
}
SHOTS.extend(Shot('02-effect-' + label, PHONE, scenario=key, crop=(CAMERA,))
             for key, label in EFFECT_NAMES.items())


def prepare(page, shot):
    step = shot.prepare
    if step == 'teach-open':
        page.locator('#face-enroll > summary').click()
    elif step == 'mic-open':
        page.locator('.voice-help summary').click()
    elif step == 'memory-prepare':
        page.click('[data-game="memoire_cubes"]')
        page.locator('#game-status', has_text=base.demo_text('Use the blinking cubes.')).wait_for()
    elif step in ('studio-expressions', 'studio-creations', 'studio-delete'):
        page.click('#studio-tab-' + ('expressions' if step == 'studio-expressions' else 'creations'))
        if step != 'studio-expressions':
            page.wait_for_selector('#studio-creations .studio-creation')
        if step == 'studio-delete':
            page.locator('#studio-creations li:first-child').get_by_role('button', name=ui('Delete creation'), exact=True).click()
    elif step == 'studio-plan':
        page.fill('#studio-request', pick('Do a little hello, then say hello and play a sound.', 'Fais un petit bonjour, puis dis bonjour et joue un son.'))
        page.click('#studio-run')
        page.wait_for_selector('#studio-plan:not([hidden])')
    page.wait_for_timeout(300)


def ui(english):
    """An interface label in the language being captured."""
    return base.i18n.ui_catalog('fr').get(english, english) if base.i18n.language() == 'fr' else english


def pick(english, french):
    """The demo text of the language being captured."""
    return french if base.i18n.language() == 'fr' else english


def run(shot, browser, demo, url, language):
    base.i18n.set_language(shot.lang or language)
    demo.scenario = shot.scenario if shot.scenario in SCENARIOS else None
    demo.camera_demo = shot.scenario if shot.scenario in base.CAMERA_EFFECT_STATES else None
    demo.stopped = shot.stopped
    demo.game_demo = None
    demo.camera_enabled = shot.camera and demo.scenario not in ('offline', 'error')
    demo.maintenance_value = .2 if shot.cleaned else .9
    if shot.prepare in ('game-playing', 'game-finished'):
        finished = shot.prepare == 'game-finished'
        demo.game_demo = {'name': 'feu_vert', 'state': 'finished' if finished else 'ready', 'active': not finished,
                          'score': 5, 'round': 6, 'total_rounds': 6,
                          'phrase': pick('Well done!', 'Bravo !') if finished else pick('Green: tap the cube!', 'Vert : tapote le cube !'), 'best_ms': 410,
                          'results': [{'round': n, 'outcome': 'hit' if n < 6 else 'miss', 'elapsed_ms': 410} for n in range(1, 7)]}
    elif shot.prepare == 'game-failed':
        demo.game_demo = {'name': 'memoire_cubes', 'active': False, 'state': 'idle',
                          'preparation': {'name': 'memoire_cubes', 'state': 'failed',
                                          'message': pick('Cube 3 is asleep. Shake it, then touch Try again.', 'Le cube 3 dort. Secoue-le, puis touche Réessayer.')}}
    # Cropped shots use a tall viewport so that the whole region is laid out; frames keep 1280×800 and 390×844.
    height = shot.size[1] if not shot.crop else (1800 if shot.size[0] > 600 else 2600)
    ctx = browser.new_context(viewport={'width': shot.size[0], 'height': height}, color_scheme=shot.scheme,
                              device_scale_factor=2, locale=base.i18n.language(), timezone_id='Europe/Paris',
                              reduced_motion='reduce', bypass_csp=True)
    page = ctx.new_page()
    page.clock.set_fixed_time(WHEN)
    if demo.camera_enabled:
        scene = ROOT / 'tests/fixtures/camera-demo.svg'
        page.route('**/api/camera', lambda route: route.fulfill(
            status=200, content_type='image/svg+xml', body=scene.read_bytes()))
    pause_after_frame = demo.camera_demo == 'pause'
    if pause_after_frame:
        demo.camera_demo = None
    view, _, tab = shot.view.partition(':')
    page.goto(url + ('settings#' + tab if view == 'settings' else '#' + view))
    page.add_style_tag(content=FREEZE_CSS)
    if demo.scenario in ('offline', 'error'):
        page.wait_for_selector('#workspace')
    else:
        page.wait_for_selector('#workspace[data-online="true"]')
    if view == 'settings':
        page.wait_for_selector(f'#settings-panel-{tab}:not([hidden])')
        if tab == 'memory':
            page.wait_for_function("document.querySelector('#memory-name').value === 'Pixel' && document.querySelector('#memory-status').textContent.length > 0")
    elif view not in ('journal', 'teach', 'companion'):
        page.click(f'.activity-nav [data-view="{view}"]')
    page.wait_for_timeout(1200)
    if demo.camera_enabled and view in ('companion', 'explore'):
        page.wait_for_selector('#image:not([hidden])')
    if pause_after_frame:
        demo.camera_demo = 'pause'
        page.evaluate('poll()')
        page.wait_for_selector('#companion-feed[data-effect=stopped]')
    elif demo.camera_demo:
        page.wait_for_function("document.querySelector('#companion-feed').dataset.effect !== undefined")
    if shot.cleaned:
        page.click('#life-maintenance')
        page.get_by_text(base.demo_text('Cleaned'), exact=True).wait_for()
    if view == 'journal':
        page.wait_for_selector('#memory-episodes li')
    if shot.prepare:
        prepare(page, shot)
    expected = {'offline': 'disconnected', 'error': 'error'}.get(demo.scenario, 'connected')
    for _attempt in range(20):
        page.evaluate("() => { if (typeof renderHero === 'function' && lastStatus && lastStatus.phase) renderHero(lastStatus); }")
        if page.evaluate('() => lastStatus && lastStatus.phase') == expected:
            break
        page.wait_for_timeout(250)
    else:
        raise RuntimeError(f'{shot.name}: the demo robot never reached the phase {expected!r}')
    page.evaluate('window.scrollTo(0, 0)')
    if shot.scroll:
        page.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); window.scrollBy(0, r.top - 24); }", shot.scroll)
    page.mouse.move(0, 0)
    page.evaluate('() => document.activeElement && document.activeElement.blur()')
    if shot.badges:
        page.evaluate(BADGE_JS, [b.__dict__ for b in shot.badges])
    page.wait_for_timeout(150)
    kwargs = {'path': str(OUT / f'{shot.name}.png'), 'animations': 'disabled', 'caret': 'hide'}
    if shot.crop:
        kwargs['clip'] = union_clip(page, shot.crop, (shot.size[0], height))
    assert page.locator('#settings-tab-workshop, #mode-toggle, [data-advanced]').count() == 0
    page.screenshot(**kwargs)
    ctx.close()


def main():
    global OUT
    options = base.screenshot_arguments(OUT)
    OUT = options.output
    demo = GuideRobot()
    base.i18n.set_language(options.lang)
    demo.save_creation('petit_bonjour', base.demo_text('Little hello'))
    demo.save_creation('regard_curieux', base.demo_text('Curious look'))
    server = ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('COZMO_SCREENSHOT_PORT', '41000'))), make_handler(demo, planner=base.DemoPlanner(), settings=DemoSettings()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_address[1]}/'

    from playwright.sync_api import sync_playwright  # noqa: E402

    OUT.mkdir(parents=True, exist_ok=True)
    only = options.shots
    selected = [shot for shot in SHOTS if not only or any(o in shot.name for o in only)]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=['--no-sandbox'])  # CHROME=None: Playwright's browser
        for shot in selected:
            run(shot, browser, demo, url, options.lang)
        browser.close()
    server.shutdown()
    print(len(selected), 'captures in', OUT)


if __name__ == '__main__':
    main()
