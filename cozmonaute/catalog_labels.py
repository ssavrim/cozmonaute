"""Readable French categories and labels for the local animation and sound catalog.

Names come from the user's local resources (e.g. ``anim_reacttoblock_react_01``
or ``Robot_VO__Shared_Happy_Long_01_WM.wav``). Only the naming scheme is used
here; no resource is embedded.
"""
import re

ANIMATION_GROUPS = [
    ('Séquences du projet', ('rea:',)),
    ('Émotions et réactions', ('reacttoblock', 'react2block', 'reacttocliff', 'reacttoface', 'reacttppl', 'poked',
                               'pokedreaction', 'dizzy', 'hiccup', 'majorfail', 'majorwin', 'fistbump', 'greeting',
                               'bored', 'neutral', 'sparking')),
    ('Vie quotidienne', ('energy', 'repair', 'keepalive', 'lookinplaceforfaces', 'gotosleep', 'launch', 'pause',
                         'upgrade', 'workout', 'hiking')),
    ('Jeux', ('memorymatch', 'rtpmemorymatch', 'mm', 'speedtap', 'keepaway', 'rtpkeepaway', 'pyramid', 'pounce',
              'guarddog', 'peekaboo', 'gamesetup', 'bouncer', 'rollblock', 'laser')),
    ('Exploration', ('explorer', 'freeplay', 'driving', 'loco', 'petdetection', 'motiontrack')),
    ('Parole et chant', ('cozmosays', 'cozmosings', 'dancing', 'endmambo', 'vc', 'meetcozmo')),
    ('Code Lab et divers', ()),
]

PREFIX_LABELS = {
    'reacttoblock': 'Réagit au cube', 'react2block': 'Réagit au cube', 'reacttocliff': 'Bord', 'reacttoface': 'Visage',
    'reacttppl': 'Personne', 'poked': 'Touché', 'pokedreaction': 'Touché', 'dizzy': 'Étourdi', 'hiccup': 'Hoquet',
    'majorfail': 'Gros échec', 'majorwin': 'Grande victoire', 'fistbump': 'Check', 'greeting': 'Salut', 'bored': 'Ennui',
    'neutral': 'Neutre', 'sparking': 'Étincelle', 'energy': 'Énergie', 'repair': 'Réparation', 'keepalive': 'Vivant',
    'lookinplaceforfaces': 'Cherche des visages', 'gotosleep': 'Sommeil', 'launch': 'Réveil', 'pause': 'Pause',
    'upgrade': 'Amélioration', 'workout': 'Exercice', 'hiking': 'Balade', 'memorymatch': 'Mémoire',
    'rtpmemorymatch': 'Mémoire', 'mm': 'Mémoire', 'speedtap': 'Tap rapide', 'keepaway': 'Chat et souris',
    'rtpkeepaway': 'Chat et souris', 'pyramid': 'Pyramide', 'pounce': 'Bond', 'guarddog': 'Chien de garde',
    'peekaboo': 'Coucou', 'gamesetup': 'Préparation du jeu', 'bouncer': 'Rebonds', 'rollblock': 'Fait rouler le cube',
    'laser': 'Laser', 'explorer': 'Explorateur', 'freeplay': 'Jeu libre', 'driving': 'Conduite', 'loco': 'Déplacement',
    'petdetection': 'Animal', 'motiontrack': 'Suit le mouvement', 'cozmosays': 'Cozmo dit', 'cozmosings': 'Cozmo chante',
    'dancing': 'Danse', 'endmambo': 'Mambo', 'vc': 'Commande vocale', 'meetcozmo': 'Rencontre', 'codelab': 'Code Lab',
}

SOUND_GROUPS = {
    'shared': 'Expressions', 'react': 'Réactions', 'nurture': 'Besoins', 'effort': 'Efforts', 'dizzy': 'Réactions',
    'sparked': 'Étincelles', 'gp': 'Jeux', 'pyramid': 'Jeux', 'fist': 'Jeux', 'singing': 'Chant', 'word': 'Mots',
    'pet': 'Animaux', 'codelab': 'Code Lab', 'onboarding': 'Découverte', 'meet': 'Découverte', 'cs': 'Découverte',
    'hiking': 'Balade',
}


WORDS = {
    'short': 'court', 'long': 'long', 'medium': 'moyen', 'fail': 'échec', 'happy': 'joyeux', 'angry': 'fâché',
    'getout': 'sortie', 'getin': 'entrée', 'loop': 'boucle', 'idle': 'repos', 'curious': 'curieux', 'react': 'réaction',
    'lose': 'perd', 'severe': 'fort', 'stuck': 'coincé', 'request': 'demande', 'win': 'gagne', 'play': 'joue',
    'fix': 'répare', 'thinking': 'réfléchit', 'start': 'début', 'wake': 'réveil', 'wakeup': 'réveil',
    'surprised': 'surpris', 'surprise': 'surprise', 'sad': 'triste', 'fakeout': 'feinte', 'struggle': 'peine',
    'detection': 'détection', 'success': 'réussite', 'muttering': 'marmonne', 'mutter': 'marmonne', 'snore': 'ronfle',
    'turtle': 'tortue', 'roll': 'roule', 'shake': 'secoue', 'pickup': 'soulevé', 'fussy': 'grognon',
    'giggle': 'gloussement', 'idea': 'idée', 'level': 'niveau', 'cat': 'chat', 'dog': 'chien', 'drive': 'roule',
    'reaction': 'réaction', 'end': 'fin', 'bump': 'cogne', 'excited': 'excité', 'inhale': 'inspire',
    'suspicious': 'méfiant', 'stop': 'arrêt', 'fast': 'rapide', 'turn': 'tourne', 'growl': 'grogne', 'heavy': 'lourd',
    'face': 'visage', 'interested': 'intéressé', 'player': 'joueur', 'down': 'bas', 'grunt': 'grogne', 'hum': 'fredonne',
    'tired': 'fatigué', 'squint': 'plisse les yeux', 'big': 'grand', 'look': 'regarde', 'bored': 'ennuyé',
    'disappointed': 'déçu', 'frantic': 'affolé', 'pain': 'douleur', 'frustrated': 'frustré', 'hiccup': 'hoquet',
    'roar': 'rugit', 'sneeze': 'éternue', 'confused': 'perplexe', 'laugh': 'rit', 'focused': 'concentré',
    'awe': 'émerveillé', 'spin': 'tourbillon', 'jolt': 'sursaut', 'concern': 'inquiet', 'yes': 'oui', 'no': 'non',
    'hello': 'bonjour', 'goodbye': 'au revoir', 'sleep': 'sommeil', 'asleep': 'endormi', 'fall': 'tombe',
    'scared': 'peur', 'afraid': 'peur', 'eat': 'mange', 'hungry': 'faim', 'singing': 'chant', 'sing': 'chante',
    'dance': 'danse', 'celebrate': 'fête', 'yawn': 'bâille', 'cry': 'pleure', 'love': 'amour', 'edge': 'bord',
    'lift': 'bras', 'loud': 'fort', 'quiet': 'doux', 'charged': 'chargé', 'complete': 'terminé', 'got': 'a eu',
}


def _translate(tokens):
    return [WORDS.get(t.lower(), t) for t in tokens]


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
    return label + (f' (tête {angle}°)' if angle is not None else '')


def animation_group(name):
    if name.startswith('rea:'):
        return ANIMATION_GROUPS[0][0]
    prefix = name.split('_')[1] if name.startswith('anim_') and '_' in name[5:] else ''
    for group, prefixes in ANIMATION_GROUPS[1:]:
        if prefix in prefixes:
            return group
    return ANIMATION_GROUPS[-1][0]


def animation_label(name):
    if not name.startswith('anim_'):
        return name
    tokens = name[5:].split('_')
    head = PREFIX_LABELS.get(tokens[0], tokens[0].capitalize())
    rest = _humanize(tokens[1:])
    return f'{head} · {rest}' if rest else head


def sound_group(name):
    match = re.match(r'robot_vo__([a-z]+)', name.lower())
    return SOUND_GROUPS.get(match.group(1), 'Autres') if match else 'Autres'


def sound_label(name):
    match = re.match(r'Robot_VO__(.+?)(?:_WM)?\.wav$', name, re.IGNORECASE)
    if not match:
        return name
    tokens = [t for t in re.split(r'_+', match.group(1)) if t]
    if tokens and SOUND_GROUPS.get(tokens[0].lower()):
        tokens = tokens[1:]
    words = _translate(tokens)
    return (' '.join(words[:1]).capitalize() + (' ' + ' '.join(words[1:]) if len(words) > 1 else '')) or name
