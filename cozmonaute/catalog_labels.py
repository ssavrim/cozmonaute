"""Readable categories and labels for the local animation and sound catalog.

Names come from the user's local resources (e.g. ``anim_reacttoblock_react_01``
or ``Robot_VO__Shared_Happy_Long_01_WM.wav``). Only the naming scheme is used
here; no resource is embedded.
"""
import re

from .i18n import N_, _, _ as translate

ANIMATION_GROUPS = [
    (N_('Project sequences'), ('rea:',)),
    (N_('Emotions and reactions'), ('reacttoblock', 'react2block', 'reacttocliff', 'reacttoface', 'reacttppl', 'poked', 'pokedreaction', 'dizzy', 'hiccup', 'majorfail', 'majorwin', 'fistbump', 'greeting', 'bored', 'neutral', 'sparking')),
    (N_('Daily life'), ('energy', 'repair', 'keepalive', 'lookinplaceforfaces', 'gotosleep', 'launch', 'pause', 'upgrade', 'workout', 'hiking')),
    (N_('Games'), ('memorymatch', 'rtpmemorymatch', 'mm', 'speedtap', 'keepaway', 'rtpkeepaway', 'pyramid', 'pounce', 'guarddog', 'peekaboo', 'gamesetup', 'bouncer', 'rollblock', 'laser')),
    (N_('Exploration'), ('explorer', 'freeplay', 'driving', 'loco', 'petdetection', 'motiontrack')),
    (N_('Speech and singing'), ('cozmosays', 'cozmosings', 'dancing', 'endmambo', 'vc', 'meetcozmo')),
    (N_('Code Lab and misc'), ()),
]

PREFIX_LABELS = {
    'reacttoblock': N_('Reacts to cube'), 'react2block': N_('Reacts to cube'), 'reacttocliff': N_('Edge'),
    'reacttoface': N_('Face'), 'reacttppl': N_('Person'), 'poked': N_('Poked'), 'pokedreaction': N_('Poked'),
    'dizzy': N_('Dizzy'), 'hiccup': N_('Hiccup'), 'majorfail': N_('Major fail'), 'majorwin': N_('Major win'),
    'fistbump': N_('Fist bump'), 'greeting': N_('Greeting'), 'bored': N_('Boredom'), 'neutral': N_('Neutral'),
    'sparking': N_('Spark'), 'energy': N_('Energy'), 'repair': N_('Repair'), 'keepalive': N_('Alive'),
    'lookinplaceforfaces': N_('Looks for faces'), 'gotosleep': N_('Sleep'), 'launch': N_('Wake-up'),
    'pause': N_('Pause'), 'upgrade': N_('Upgrade'), 'workout': N_('Workout'), 'hiking': N_('Hiking'),
    'memorymatch': N_('Memory'), 'rtpmemorymatch': N_('Memory'), 'mm': N_('Memory'), 'speedtap': N_('Speed tap'),
    'keepaway': N_('Cat and mouse'), 'rtpkeepaway': N_('Cat and mouse'), 'pyramid': N_('Pyramid'),
    'pounce': N_('Pounce'), 'guarddog': N_('Guard dog'), 'peekaboo': N_('Peekaboo'), 'gamesetup': N_('Game setup'),
    'bouncer': N_('Bounces'), 'rollblock': N_('Rolls the cube'), 'laser': N_('Laser'), 'explorer': N_('Explorer'),
    'freeplay': N_('Free play'), 'driving': N_('Driving'), 'loco': N_('Locomotion'), 'petdetection': N_('Pet'),
    'motiontrack': N_('Follows motion'), 'cozmosays': N_('Cozmo says'), 'cozmosings': N_('Cozmo sings'),
    'dancing': N_('Dancing'), 'endmambo': N_('Mambo'), 'vc': N_('Voice command'), 'meetcozmo': N_('Meeting'),
    'codelab': N_('Code Lab'),
}

SOUND_GROUPS = {
    'shared': N_('Expressions'), 'react': N_('Reactions'), 'nurture': N_('Needs'), 'effort': N_('Efforts'),
    'dizzy': N_('Reactions'), 'sparked': N_('Sparks'), 'gp': N_('Games'), 'pyramid': N_('Games'), 'fist': N_('Games'),
    'singing': N_('Singing'), 'word': N_('Words'), 'pet': N_('Animals'), 'codelab': N_('Code Lab'),
    'onboarding': N_('Discovery'), 'meet': N_('Discovery'), 'cs': N_('Discovery'), 'hiking': N_('Hiking'),
}


WORDS = {
    'short': N_('short'), 'long': N_('long'), 'medium': N_('medium'), 'fail': N_('fail'), 'happy': N_('happy'),
    'angry': N_('angry'), 'getout': N_('get out'), 'getin': N_('get in'), 'loop': N_('loop'), 'idle': N_('idle'),
    'curious': N_('curious'), 'react': N_('reaction'), 'lose': N_('loses'), 'severe': N_('severe'),
    'stuck': N_('stuck'), 'request': N_('request'), 'win': N_('wins'), 'play': N_('plays'), 'fix': N_('fixes'),
    'thinking': N_('thinking'), 'start': N_('start'), 'wake': N_('wake'), 'wakeup': N_('wake up'),
    'surprised': N_('surprised'), 'surprise': N_('surprise'), 'sad': N_('sad'), 'fakeout': N_('fake-out'),
    'struggle': N_('struggle'), 'detection': N_('detection'), 'success': N_('success'), 'muttering': N_('mutters'),
    'mutter': N_('mutters'), 'snore': N_('snores'), 'turtle': N_('turtle'), 'roll': N_('rolls'),
    'shake': N_('shakes'), 'pickup': N_('picked up'), 'fussy': N_('fussy'), 'giggle': N_('giggle'),
    'idea': N_('idea'), 'level': N_('level'), 'cat': N_('cat'), 'dog': N_('dog'), 'drive': N_('drives'),
    'reaction': N_('reaction'), 'end': N_('end'), 'bump': N_('bumps'), 'excited': N_('excited'),
    'inhale': N_('inhales'), 'suspicious': N_('suspicious'), 'stop': N_('stop'), 'fast': N_('fast'),
    'turn': N_('turns'), 'growl': N_('growls'), 'heavy': N_('heavy'), 'face': N_('face'),
    'interested': N_('interested'), 'player': N_('player'), 'down': N_('down'), 'grunt': N_('grunts'),
    'hum': N_('hums'), 'tired': N_('tired'), 'squint': N_('squints'), 'big': N_('big'), 'look': N_('looks'),
    'bored': N_('bored'), 'disappointed': N_('disappointed'), 'frantic': N_('frantic'), 'pain': N_('pain'),
    'frustrated': N_('frustrated'), 'hiccup': N_('hiccup'), 'roar': N_('roars'), 'sneeze': N_('sneezes'),
    'confused': N_('confused'), 'laugh': N_('laughs'), 'focused': N_('focused'), 'awe': N_('awe'), 'spin': N_('spin'),
    'jolt': N_('jolt'), 'concern': N_('concerned'), 'yes': N_('yes'), 'no': N_('no'), 'hello': N_('hello'),
    'goodbye': N_('goodbye'), 'sleep': N_('sleep'), 'asleep': N_('asleep'), 'fall': N_('falls'),
    'scared': N_('scared'), 'afraid': N_('afraid'), 'eat': N_('eats'), 'hungry': N_('hungry'),
    'singing': N_('singing'), 'sing': N_('sings'), 'dance': N_('dances'), 'celebrate': N_('celebrates'),
    'yawn': N_('yawns'), 'cry': N_('cries'), 'love': N_('love'), 'edge': N_('edge'), 'lift': N_('lift'),
    'loud': N_('loud'), 'quiet': N_('quiet'), 'charged': N_('charged'), 'complete': N_('complete'), 'got': N_('got'),
}


def _translate(tokens):
    return [translate(WORDS[t.lower()]) if t.lower() in WORDS else t for t in tokens]


def _humanize(tokens):
    text, angle = [], None
    i = 0
    while i < len(tokens):
        if tokens[i:i + 2] == ['head', 'angle'] and i + 2 < len(tokens):
            angle = tokens[i + 2]
            i += 3
            continue
        text.append(tokens[i])
        i += 1
    label = ' '.join(_translate(text))
    return label + (' ' + _('(head {angle}°)', angle=angle) if angle is not None else '')


def animation_group_names():
    """The animation groups in display order, in the current language."""
    return [translate(group) for group, _prefixes in ANIMATION_GROUPS]


def animation_group(name):
    if name.startswith('rea:'):
        return translate(ANIMATION_GROUPS[0][0])
    prefix = name.split('_')[1] if name.startswith('anim_') and '_' in name[5:] else ''
    for group, prefixes in ANIMATION_GROUPS[1:]:
        if prefix in prefixes:
            return translate(group)
    return translate(ANIMATION_GROUPS[-1][0])


def animation_label(name):
    if not name.startswith('anim_'):
        return name
    tokens = name[5:].split('_')
    head = translate(PREFIX_LABELS[tokens[0]]) if tokens[0] in PREFIX_LABELS else tokens[0].capitalize()
    rest = _humanize(tokens[1:])
    return _('{head} · {rest}', head=head, rest=rest) if rest else head


def sound_group(name):
    match = re.match(r'robot_vo__([a-z]+)', name.lower())
    group = SOUND_GROUPS.get(match.group(1)) if match else None
    return translate(group) if group else _('Other')


def sound_label(name):
    match = re.match(r'Robot_VO__(.+?)(?:_WM)?\.wav$', name, re.IGNORECASE)
    if not match:
        return name
    tokens = [t for t in re.split(r'_+', match.group(1)) if t]
    if tokens and tokens[0].lower() in SOUND_GROUPS:
        tokens = tokens[1:]
    words = _translate(tokens)
    return (' '.join(words[:1]).capitalize() + (' ' + ' '.join(words[1:]) if len(words) > 1 else '')) or name
