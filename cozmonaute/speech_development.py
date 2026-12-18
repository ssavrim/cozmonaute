"""Pure L2 speech development; all time and randomness come from the caller.

Events are explicit facts supplied by the caller, never inferred from speech.
Snapshots are immutable. Persist observe_event() results, and call record_use()
only after an utterance actually plays (a cancelled plan teaches nothing).
Known people are current person IDs, supplied separately to avoid retaining the
right to pronounce a name after its person has been forgotten.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
import math
import random
import unicodedata
from typing import Any, Iterable, Mapping

from .life import Experience
from .i18n import _

SPEECH_BABILLAGE = 'babillage'
SPEECH_MOTS_SIMPLES = 'mots_simples'
SPEECH_PRENOMS = 'prenoms'
SPEECH_PHRASES_COURTES = 'phrases_courtes'
SPEECH_STAGES = (SPEECH_BABILLAGE, SPEECH_MOTS_SIMPLES,
                 SPEECH_PRENOMS, SPEECH_PHRASES_COURTES)

# Provisional thresholds: tune through observed use, not calendar time alone.
WORDS_MIN_DAYS = 3.0
WORDS_MIN_EXPERIENCE = 5
NAMES_MIN_DAYS = 7.0
NAMES_MIN_EXPERIENCE = 10
SENTENCES_MIN_DAYS = 30.0
SENTENCES_MIN_EXPERIENCE = 28
WORD_MIN_EXPOSURES = 3
NAME_MIN_EXPOSURES = 4
REPEAT_PROBABILITY = 0.25
BABBLE_MIN_SYLLABLES = 1
BABBLE_MAX_SYLLABLES = 4
SERIALIZATION_VERSION = 1

CATEGORIES = ('word', 'game', 'colour', 'gesture', 'sign', 'name')
# spoken (French voice)
GAME_WORDS = {'inspect': 'cube', 'tap': 'tape', 'feu_vert': 'feu vert',
              'pounce': 'attrape', 'push': 'pousse', 'carry': 'porte', 'roll': 'roule'}
COLOURS = ('rouge', 'vert', 'bleu', 'jaune', 'orange', 'violet', 'blanc', 'noir', 'rose')
SITUATION_WORDS = {'greeting': 'bonjour', 'game_won': 'bravo',
                   'game_lost': 'encore', 'tired': 'dormir', 'hungry_for_play': 'jouer'}
EMOTIONS = {'greeting': 'joie', 'game_won': 'joie', 'game_lost': 'tristesse',
            'colour_found': 'curiosité', 'tired': 'fatigue',
            'hungry_for_play': 'joie', 'surprised': 'surprise',
            'scared': 'peur', 'angry': 'colère'}


def _time(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError(_('Invalid date'))
    return float(value)


def _lexeme(value: str) -> str:
    # Accept labels, not arbitrary sentences or instructions to the speech engine.
    if not isinstance(value, str):
        raise ValueError(_('Invalid word'))
    value = unicodedata.normalize('NFC', value.strip().replace("'", '’'))
    if not value or len(value) > 60 or not all(c.isalpha() or c in '’- ' for c in value):
        raise ValueError(_('Invalid word'))
    if ' ' in value or not value[0].isalpha() or not value[-1].isalpha():
        raise ValueError(_('A single word is expected'))
    return value


def _person_name(value: str) -> str:
    # Names may contain several lexemes; keep markup and control characters out.
    if not isinstance(value, str):
        raise ValueError(_('Invalid first name'))
    value = unicodedata.normalize('NFC', value.strip().replace("'", '’'))
    if not value or len(value) > 60:
        raise ValueError(_('Invalid first name'))
    for part in value.split(' '):
        _lexeme(part)
    return value


def speech_stage(life_stage: str, age_days: float, experience: Experience = Experience()) -> str:
    """Gate language by life stage AND age AND visits/games/learned skills.

    age_days is effective age (the caller excludes holidays using vie).
    Unknown life stages conservatively remain at babbling.
    """
    age_days = _time(age_days)
    points = sum(max(0, count) for count in (experience.visits, experience.games, experience.skills))
    if life_stage not in ('enfant', 'adulte') or age_days < WORDS_MIN_DAYS or points < WORDS_MIN_EXPERIENCE:
        return SPEECH_BABILLAGE
    if age_days < NAMES_MIN_DAYS or points < NAMES_MIN_EXPERIENCE:
        return SPEECH_MOTS_SIMPLES
    if life_stage == 'adulte' and age_days >= SENTENCES_MIN_DAYS and points >= SENTENCES_MIN_EXPERIENCE:
        return SPEECH_PHRASES_COURTES
    return SPEECH_PRENOMS


@dataclass(frozen=True)
class Word:
    text: str
    category: str = 'word'
    person_id: str | None = None
    exposures: int = 0
    first_use: float | None = None
    last_use: float | None = None
    repeated: bool = False

    @property
    def key(self) -> str:
        return f'{self.category}:{self.person_id if self.category == "name" else self.text.casefold()}'

    @property
    def sayable(self) -> bool:
        return self.exposures >= (NAME_MIN_EXPOSURES if self.category == 'name' else WORD_MIN_EXPOSURES)


@dataclass(frozen=True)
class Vocabulary:
    words: tuple[Word, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {'version': SERIALIZATION_VERSION, 'words': [asdict(word) for word in self.words]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Vocabulary:
        """Read only the supported version; reject corrupt memory explicitly."""
        if not isinstance(data, Mapping):
            raise ValueError(_('Invalid vocabulary'))
        if type(data.get('version')) is not int or data['version'] != SERIALIZATION_VERSION:
            raise ValueError(_('Unknown vocabulary version'))
        if 'words' not in data or not isinstance(data['words'], list):
            raise ValueError(_('Word list missing or invalid'))
        words = []
        word_fields = {field.name for field in fields(Word)}
        for row in data['words']:
            if not isinstance(row, Mapping) or set(row) != word_fields:
                raise ValueError(_('Invalid word fields'))
            word = Word(**row)
            if word.category != 'name' and isinstance(word.text, str):
                word = replace(word, text=word.text.casefold())
            _validate_word(word)
            if word.key in {item.key for item in words}:
                raise ValueError(_('Duplicate word'))
            words.append(word)
        return cls(tuple(words))


def _validate_word(word: Word) -> None:
    if word.category not in CATEGORIES:
        raise ValueError(_('Unknown category'))
    if word.category == 'name':
        _person_name(word.text)
    elif not (word.category == 'game' and word.text in GAME_WORDS.values()):
        _lexeme(word.text)
    if word.text != unicodedata.normalize('NFC', word.text.strip().replace("'", '’')):
        raise ValueError(_('Word not normalized'))
    if word.category == 'name':
        if not isinstance(word.person_id, str) or not word.person_id.strip():
            raise ValueError(_('Person missing'))
    elif word.person_id is not None:
        raise ValueError(_('Unexpected person'))
    if type(word.exposures) is not int or word.exposures < 0 or type(word.repeated) is not bool:
        raise ValueError(_('Invalid counter'))
    if (word.first_use is None) != (word.last_use is None):
        raise ValueError(_('Usage dates incomplete'))
    if word.first_use is not None:
        if _time(word.first_use) > _time(word.last_use) or not word.sayable:
            raise ValueError(_('Invalid usage dates'))
    if word.repeated and word.first_use is None:
        raise ValueError(_('Repetition without use'))


def expose_word(vocabulary: Vocabulary, text: str, *, category: str = 'word',
                person_id: str | None = None) -> Vocabulary:
    """One observed occurrence; counters measure exposures, never elapsed time.

    Multiword labels are limited to the authored game catalogue. Custom words,
    gestures and signs are single lexemes. Names may contain several lexemes,
    hyphens and apostrophes.
    """
    if category == 'name':
        text = _person_name(text)
    elif not (category == 'game' and text in GAME_WORDS.values()):
        text = _lexeme(text)
    if category != 'name':
        text = text.casefold()
    candidate = Word(text, category, person_id, exposures=1)
    _validate_word(candidate)
    words = list(vocabulary.words)
    for index, word in enumerate(words):
        if word.key == candidate.key:
            # A renamed person must learn the new name afresh.
            words[index] = replace(word, exposures=word.exposures + 1) if word.text == text else candidate
            break
    else:
        words.append(candidate)
    return Vocabulary(tuple(words))


def observe_event(vocabulary: Vocabulary, event: Mapping[str, Any]) -> Vocabulary:
    """Learn only explicit facts: person_met, game_played, colour_learned,
    gesture_learned, sign_learned, or one of SITUATION_WORDS.

    Fields are respectively person_id/name, game (catalogue ID), colour,
    gesture, sign. Unknown events/colours/games leave the snapshot unchanged.
    Replay deduplication belongs to the caller, which owns event IDs.
    """
    if not isinstance(event, Mapping) or not isinstance(event.get('type'), str):
        raise ValueError(_('Invalid event'))
    kind = event['type']
    required = {'person_met': ('person_id', 'name'), 'game_played': ('game',),
                'colour_learned': ('colour',), 'gesture_learned': ('gesture',),
                'sign_learned': ('sign',)}.get(kind, ())
    if (required or kind in SITUATION_WORDS) and set(event) != {'type', *required}:
        raise ValueError(_('Invalid event fields'))
    if any(not isinstance(event.get(key), str) or not event[key].strip() for key in required):
        raise ValueError(_('Invalid event fields'))
    if kind == 'person_met':
        return expose_word(vocabulary, event['name'], category='name', person_id=event['person_id'])
    if kind == 'game_played' and event['game'] in GAME_WORDS:
        return expose_word(vocabulary, GAME_WORDS[event['game']], category='game')
    if kind == 'colour_learned':
        colour = unicodedata.normalize('NFC', event['colour'].strip()).casefold()
        if colour in COLOURS:
            return expose_word(vocabulary, colour, category='colour')
    for category in ('gesture', 'sign'):
        if kind == f'{category}_learned':
            return expose_word(vocabulary, event[category], category=category)
    if kind in SITUATION_WORDS:
        return expose_word(vocabulary, SITUATION_WORDS[kind])
    return vocabulary


@dataclass(frozen=True)
class Utterance:
    kind: str  # silence, vocalization, babbling, word, name, sentence
    text: str = ''
    emotion: str | None = None
    syllables: int = 0
    question_tone: bool = False
    tentative: bool = False
    word_keys: tuple[str, ...] = ()
    repetition: bool = False


def plan_utterance(vocabulary: Vocabulary, situation: str, stage: str, *,
                   rng: random.Random, person_id: str | None = None,
                   known_people: Iterable[str] = (), colour: str | None = None,
                   new_word_key: str | None = None, stopped: bool = False,
                   game: str | None = None, gesture: str | None = None, sign: str | None = None) -> Utterance:
    """Plan from supplied facts, with no input mutation or implicit learning.

    new_word_key permits a single tentative echo after a word becomes sayable;
    record_use consumes it. No open text or assertion of understanding is used.
    Stop produces silence before any RNG draw. A later Stop still belongs to
    the playback layer, which must cancel audio and skip record_use.
    """
    if stopped or situation == 'stop':
        return Utterance('silence')
    level = SPEECH_STAGES.index(stage) if stage in SPEECH_STAGES else 0
    emotion = EMOTIONS.get(situation, 'curiosité')
    people = frozenset(known_people)
    eligible = [w for w in vocabulary.words if w.sayable and
                (w.category != 'name' or (level >= 2 and w.person_id in people))]
    if level and new_word_key:
        word = next((w for w in eligible if w.key == new_word_key and w.first_use is None and not w.repeated), None)
        if (word and (word.category != 'game' or GAME_WORDS.get(game) == word.text)
                and rng.random() < REPEAT_PROBABILITY):
            return Utterance('name' if word.category == 'name' else 'word', word.text + ' ?',
                             question_tone=True, tentative=True, word_keys=(word.key,), repetition=True)
    if level:
        word = None
        if situation == 'greeting' and level >= 2 and person_id in people:
            word = next((w for w in eligible if w.category == 'name' and w.person_id == person_id), None)
        if situation == 'colour_found':
            word = next((w for w in eligible if w.category == 'colour' and w.text == colour), None)
        if word is None and situation in SITUATION_WORDS:
            word = next((w for w in eligible if w.category in ('word', 'gesture', 'sign') and w.text == SITUATION_WORDS[situation]), None)
        if word is None:
            related = {'game': GAME_WORDS.get(game), 'gesture': gesture, 'sign': sign}
            word = next((w for w in eligible if w.category in related
                         and related[w.category] is not None
                         and w.text == related[w.category].casefold()), None)
        if word is None and game is None and situation in ('game_played', 'hungry_for_play'):
            word = next((w for w in eligible if w.category == 'game'), None)
        if word:
            text = word.text
            kind = 'name' if word.category == 'name' else 'word'
            if level >= 3 and (word.category == 'name' or situation == 'colour_found'
                               or word.category == 'word' and situation in SITUATION_WORDS):
                if word.category == 'name':
                    text = f'Bonjour {word.text} !'
                elif situation == 'colour_found':
                    text = f'Oh, {word.text} !'
                else:
                    text = {'greeting': 'Bonjour, c’est moi !', 'game_won': 'Bravo, c’est gagné !',
                            'game_lost': 'On essaie encore ?', 'tired': 'J’ai envie de dormir.',
                            'hungry_for_play': 'On va jouer ?'}[situation]
                kind = 'sentence'
            return Utterance(kind, text, word_keys=(word.key,))
    if level == 0 and situation in SITUATION_WORDS:
        return Utterance('babbling', emotion=emotion,
                         syllables=rng.randint(BABBLE_MIN_SYLLABLES, BABBLE_MAX_SYLLABLES))
    return Utterance('vocalization', emotion=emotion)


def record_use(vocabulary: Vocabulary, utterance: Utterance, now: float) -> Vocabulary:
    """Mark successfully played content. Exposures never increase from own speech."""
    now = _time(now)
    words = []
    for word in vocabulary.words:
        if word.key in utterance.word_keys and word.sayable:
            word = replace(word, first_use=now if word.first_use is None else min(now, word.first_use),
                           last_use=now if word.last_use is None else max(now, word.last_use),
                           repeated=word.repeated or utterance.repetition)
        words.append(word)
    return Vocabulary(tuple(words))
