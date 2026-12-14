"""Pure, disposable views of episodic evidence; never a second memory store.

All public queries take the *remaining* event rows and an injected Unix ``now``.
They accept both Memoire.events()'s id/type/sujet/donnees/a keys and the
id/kind/subject/data/at spelling. Missing nature means observation, as in SQLite;
explicit deductions and interpretations are never used as observations.

``segment_episodes`` returns JSON-able dictionaries, including source event ids.
``recall_person`` returns evidence for decisions, not a decision or a preference
asserted as fact. ``daily_reflection`` is a deterministic French interpretation,
masked by default. Display natures are accented; ``as_fact`` translates them to
the existing SQLite codes for Memoire.set_fact(**as_fact(...), predicate=...).
Persisted values never contain names or prose, even with display consent. Bind
person views to their subject; supply subject explicitly for reflections.
After ANY erasure/retention, remove affected_view_facts(facts, erased_ids), then
recompute from remaining events before reuse. SQLite does not cascade evidence
references: the wiring owns that invalidation, including period erasure. Capture
facts BEFORE every retention pass too: retention rewrites evidence lists in place.

Episode and recall dictionaries are INTERNAL decision views with raw person
subjects. Never expose them to an assistant or UI without consent-aware masking.
Reflection prose is masked by default; its private binding is internal metadata
for as_fact, not a public identifier or an anonymization boundary.

Memoire.events defaults to 20 rows and caps at 100. Callers must pass complete=False
or total_count=memory.count(**the_same_filters) when reading a bounded slice.
The default complete=True assumes complete input in the caller's query scope;
it is not automatic detection. Counts describe the supplied evidence only.

Each completed game is one episode, even during a visit. Visits and learning
sessions join related evidence within a gap. Sleep requires explicit
sommeil_debut/sommeil_fin events (not currently written by RobotSession); neither
charging nor silence is evidence of sleep. Learning accepts competence and the
explicit apprentissage_debut/apprentissage/apprentissage_fin vocabulary. Like
sommeil_*, these apprentissage* kinds are synthetic-only until Memoire.EVENT_TYPES
accepts them; competence is the currently recordable learning evidence.
Production cube games have no person subject: person recall cannot attribute them.
Feeling is dormant for production spectacle/sequence-only humeur rows; numeric
mood values must be recorded before a feeling can be derived.
"""

from cozmonaute.i18n import _, N_
from cozmonaute import i18n
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timezone
import math
import hashlib
import json
import re

from .memoire import MAX_DATA_BYTES


# Provisional association windows, to calibrate against visits on the robot.
PROVISIONAL_EPISODE_GAP_S = 15 * 60
PROVISIONAL_SLEEP_GAP_S = 18 * 3600
PROVISIONAL_MOOD_GAP_S = 60
PROVISIONAL_FEELING_THRESHOLD = .2
# Provisional behavioural window, pending measurements on the robot.
PROVISIONAL_RECENT_LOSS_S = 7 * 86400
# Evidence heuristics, not calibrated probabilities.
CONFIDENCE_DERIVED = .8
CONFIDENCE_EXPLICIT_RESULT = .95
CONFIDENCE_VISIT = .9
CONFIDENCE_FEELING = .5
CONFIDENCE_INCOMPLETE_CAP = .5
CONFIDENCE_FREQUENCY_CAP = .75
CONFIDENCE_FREQUENCY_BASE = .25
CONFIDENCE_FREQUENCY_WEIGHT = .5
PERSON_PREFIX = 'personne:'
DEDUCTION = 'déduction'
INTERPRETATION = 'interprétation'
_GAMES = {'feu_vert': N_('Green Light'), 'cache_cache': N_('Hide and Seek'),
          'reveille_moi': N_('Wake Me Up'), 'suite_couleurs': N_('Color Sequence'), 'memoire_cubes': N_('Memory'),
          'inspect': N_('cube inspection'), 'tap': N_('tap the cube'),
          'pounce': N_('arm swing'), 'push': N_('push the cube'),
          'carry': N_('carry the cube'), 'roll': N_('roll the cube')}
_LOSS_PHRASES = {'feu_vert': N_('at Green Light'), 'cache_cache': N_('at Hide and Seek'),
                 'reveille_moi': N_('at Wake Me Up'), 'suite_couleurs': N_('at Color Sequence'), 'memoire_cubes': N_('at Memory')}
_MOODS = {'calme': (N_('restless'), N_('calm')), 'confiance': (N_('hesitant'), N_('confident')),
          'envie_de_jouer': (N_('not inclined to play'), N_('playful')),
          'sociabilite': (N_('not sociable'), N_('sociable'))}
_KINDS = {'visage_vu', 'retrouvailles', 'personne_partie', 'jeu_fini', 'jeu_solo',
          'competence', 'apprentissage_debut', 'apprentissage', 'apprentissage_fin',
          'sommeil_debut', 'sommeil_fin', 'humeur', 'cube_retrouve', 'cube_perdu',
          'touche', 'souleve', 'retourne', 'retour_chargeur'}


def public_view(view, *, share_names=False, people=(), aliases=None):
    """Copy a view at an output boundary, removing private keys and masking names.

    Supply all known person subjects to also redact prose and nested payloads.
    Schema exemptions apply only at the root of a view (or each root-list row).
    The private reflection binding must only ever reach as_fact, never a client.
    """
    aliases = {} if aliases is None else aliases
    subjects = set(people)

    def collect(value, field=None):
        if isinstance(value, Mapping):
            for key, item in value.items():
                if not str(key).startswith('_'):
                    collect(item, key)
        elif isinstance(value, (list, tuple)):
            for item in value:
                collect(item, field)
        elif field in ('person', 'personne', 'subject', 'sujet', 'participants') and _person(value):
            subjects.add(value)

    collect(view)
    replacements = {}
    if not share_names:
        for subject in sorted(subjects):
            if not _person(subject):
                continue
            alias = aliases.setdefault(subject, PERSON_PREFIX + str(len(aliases) + 1))
            replacements[subject] = alias
            replacements[subject[len(PERSON_PREFIX):]] = alias
    # Named alternatives retain the canonical lookup even when IGNORECASE
    # matches characters whose casefold differs (for example Turkish dotted I).
    alternatives = sorted(replacements, key=len, reverse=True)
    pattern = (re.compile(r'(?<!\w)(?:' + '|'.join(
        '(?P<n{}>{})'.format(i, re.escape(s)) for i, s in enumerate(alternatives))
        + r')(?!\w)', re.IGNORECASE) if alternatives else None)
    by_group = {'n' + str(i): replacements[s] for i, s in enumerate(alternatives)}
    controlled = {'source', 'type', 'kind', 'nature', 'libelle', 'date', 'id', 'ids',
                  'sources', 'preuves', 'at', 'a', 'day', 'started_at', 'ended_at',
                  'cree_a', 'confirme_a', 'expire_a', 'robot', 'predicat'}

    def mask(value):
        if not isinstance(value, str) or not pattern:
            return value
        if value in replacements:
            return replacements[value]
        return pattern.sub(lambda m: by_group[m.lastgroup], value)

    def copy(value, *, top=True, exempt=False):
        if isinstance(value, Mapping):
            return {(key if top and key in controlled else mask(key)):
                    copy(item, top=False, exempt=top and key in controlled)
                    for key, item in value.items() if not str(key).startswith('_')}
        if isinstance(value, (list, tuple)):
            return [copy(item, top=top, exempt=exempt) for item in value]
        return value if exempt else mask(value)

    return copy(view)


def _seconds(value):
    if isinstance(value, datetime):
        value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
        return value.timestamp()
    if isinstance(value, str):
        return _seconds(datetime.fromisoformat(value.replace('Z', '+00:00')))
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(_('Invalid date.'))
    return float(value)


def _iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _duration(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(_('Invalid duration.'))
    return value


def _person(value):
    return value if isinstance(value, str) and value.startswith(PERSON_PREFIX) and value[len(PERSON_PREFIX):] else None


def _rows(events, now):
    """Normalize without mutating input; reject ambiguous ids rather than count twice."""
    now = _seconds(now)
    found, conflicts = {}, set()
    for row in events:
        if not isinstance(row, Mapping):
            continue
        ident = row.get('id')
        kind = row.get('kind', row.get('type'))
        if (type(ident) is not int or ident <= 0 or not isinstance(kind, str) or kind not in _KINDS
                or row.get('nature', 'observation') != 'observation'
                or row.get('source', 'robot') not in ('robot', 'interface')):
            continue
        try:
            at = _seconds(row.get('at', row.get('a')))
            _iso(at)
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        if at > now:
            continue
        data = row.get('data', row.get('donnees', {}))
        event = {'id': ident, 'kind': kind, 'subject': _person(row.get('subject', row.get('sujet'))),
                 'at': at, 'data': dict(data) if isinstance(data, Mapping) else {},
                 'source': row.get('source', 'robot')}
        if ident in found and found[ident] != event:
            conflicts.add(ident)
        found[ident] = event
    return sorted((e for i, e in found.items() if i not in conflicts), key=lambda e: (e['at'], e['id']))


def _new(kind, event, activity=None):
    return {'id': '{}:{}'.format(kind, event['id']), 'kind': kind,
            'participants': [event['subject']] if event['subject'] else [],
            'activities': [activity] if activity else [], 'outcome': None, 'shared': False,
            'feeling': None, 'nature': DEDUCTION, 'source': 'cozmonaute',
            'confidence': CONFIDENCE_DERIVED, '_events': [event]}


def _add(episode, event, activity=None):
    if event not in episode['_events']:
        episode['_events'].append(event)
    if activity and activity not in episode['activities']:
        episode['activities'].append(activity)


def _feeling(events):
    latest = {}
    for event in events:
        if event['kind'] != 'humeur':
            continue
        data = event['data']
        values = {k: data[k] for k in _MOODS if k in data}
        if isinstance(data.get('humeur'), str) and data['humeur'] in _MOODS:
            values[data['humeur']] = data.get('valeur')
        for key, value in values.items():
            if type(value) in (float, int) and math.isfinite(value) and -1 <= value <= 1:
                latest[key] = (value, event['id'])
    if not latest:
        return None
    key = max(sorted(latest), key=lambda k: abs(latest[k][0]))
    value, ident = latest[key]
    return {'label': (i18n._(_MOODS[key][value >= 0]) if abs(value) >= PROVISIONAL_FEELING_THRESHOLD else _('neutral')),
            'mood': key, 'value': value, 'nature': DEDUCTION,
            'confidence': CONFIDENCE_FEELING, 'sources': [ident]}


def _evidence_scope(events, complete, total_count):
    rows = list(events)
    if type(complete) is not bool:
        raise ValueError(_('Invalid completeness.'))
    if total_count is not None:
        if type(total_count) is not int or total_count < len(rows):
            raise ValueError(_('Invalid total count.'))
        complete = complete and total_count == len(rows)
    return rows, complete


def segment_episodes(events, *, now, gap_seconds=PROVISIONAL_EPISODE_GAP_S,
                     sleep_gap_seconds=PROVISIONAL_SLEEP_GAP_S, complete=True, total_count=None):
    """Chronological episodes; dates bound recorded evidence, not inferred duration.

    No identity is inherited from nearby events. Games with no person subject
    stay anonymous, including group games. Explicit departures close a visit;
    an anonymous departure closes all current visits without naming anyone.
    Mood and notable events may enrich the nearest compatible episode, but
    never create one or infer a game result. Unknown/malformed rows are ignored.
    """
    events, complete = _evidence_scope(events, complete, total_count)
    gap, sleep_gap = _duration(gap_seconds), _duration(sleep_gap_seconds)
    rows = _rows(events, now)
    episodes, active, extras = [], {}, []
    for event in rows:
        at, kind, person = event['at'], event['kind'], event['subject']
        active = {k: ep for k, ep in active.items()
                  if at - ep['_events'][-1]['at'] <= (sleep_gap if k[0] == 'sommeil' else gap)}
        if kind in ('visage_vu', 'retrouvailles'):
            key = ('visite', person)
            if key not in active:
                active[key] = _new('visite', event, 'visite')
                episodes.append(active[key])
            else:
                _add(active[key], event)
        elif kind == 'personne_partie':
            keys = [('visite', person)] if person else [k for k in active if k[0] == 'visite']
            for key in keys:
                if key in active:
                    _add(active.pop(key), event)
        elif kind in ('jeu_fini', 'jeu_solo'):
            game = event['data'].get('jeu')
            game = game if isinstance(game, str) and game else None
            ep = _new('jeu', event, game)
            ep['game'] = game
            ep['shared'] = kind == 'jeu_fini'
            won = event['data'].get('gagne')
            ep['outcome'] = ('won' if won else 'lost') if type(won) is bool else ('shared' if ep['shared'] else None)
            ep['confidence'] = CONFIDENCE_EXPLICIT_RESULT if type(won) is bool else CONFIDENCE_DERIVED
            episodes.append(ep)
            if person and ('visite', person) in active:
                _add(active[('visite', person)], event, game)
        elif kind.startswith('apprentissage') or kind == 'competence':
            key = ('apprentissage', person)
            if key not in active or kind == 'apprentissage_debut':
                active[key] = _new('apprentissage', event, 'apprentissage')
                episodes.append(active[key])
            else:
                _add(active[key], event)
            if kind == 'apprentissage_fin':
                active.pop(key)
        elif kind in ('sommeil_debut', 'sommeil_fin'):
            key = ('sommeil', None)
            if key not in active or kind == 'sommeil_debut':
                active[key] = _new('sommeil', event, 'sommeil')
                # Sleeping next to someone is not evidence that they slept.
                active[key]['participants'] = []
                episodes.append(active[key])
            else:
                _add(active[key], event)
            if kind == 'sommeil_fin':
                active.pop(key)
        else:
            extras.append(event)

    # Associate against core evidence only; extra events cannot extend a visit.
    bounds = [(ep, min(e['at'] for e in ep['_events']), max(e['at'] for e in ep['_events']))
              for ep in episodes]
    for event in extras:
        candidates = []
        for ep, start, end in bounds:
            if event['subject'] and event['subject'] not in ep['participants']:
                continue
            distance = max(start - event['at'], event['at'] - end, 0)
            if distance <= min(gap, PROVISIONAL_MOOD_GAP_S):
                candidates.append((distance, ep['kind'] != 'jeu', start, ep['id'], ep))
        if candidates:
            _add(min(candidates, key=lambda c: c[:4])[-1], event)

    for ep in episodes:
        evidence = sorted(ep.pop('_events'), key=lambda e: (e['at'], e['id']))
        ep['started_at'], ep['ended_at'] = _iso(evidence[0]['at']), _iso(evidence[-1]['at'])
        ep['sources'] = [e['id'] for e in evidence]
        ep['complete'] = complete
        if not complete:
            ep['confidence'] = min(ep['confidence'], CONFIDENCE_INCOMPLETE_CAP)
        ep['feeling'] = _feeling(evidence)
        # Deliberately do not duplicate arbitrary event data or names in prose.
        ep['notable_moments'] = [{'id': e['id'], 'kind': e['kind'], 'at': _iso(e['at']),
                                  'source': e['source']} for e in evidence]
    return sorted(episodes, key=lambda ep: (_seconds(ep['started_at']), ep['id']))


def _answer(value, sources, confidence, **fields):
    return {'value': value, 'sources': list(dict.fromkeys(sources)), 'confidence': confidence,
            'nature': DEDUCTION, 'source': 'cozmonaute', **fields}


def recall_person(events, person, *, now, recent_seconds=PROVISIONAL_RECENT_LOSS_S,
                  complete=True, total_count=None):
    """Evidence for I1, recomputed on every call; accepts a label or person subject.

    Favourite means the uniquely most frequent *recorded* shared activity, with
    at least two occurrences. It is a weak frequency proxy, never proof of a
    person's preference. Unknowns return None (or []), confidence zero. Visit
    age is since the last face/reunion evidence, not a guessed departure time.
    """
    events, complete = _evidence_scope(events, complete, total_count)
    now, window = _seconds(now), _duration(recent_seconds)
    if not isinstance(person, str) or not person.strip():
        raise ValueError(_('Invalid person.'))
    person = person if _person(person) else PERSON_PREFIX + person.strip()
    episodes = segment_episodes(events, now=now)
    games = [ep for ep in episodes if ep['kind'] == 'jeu' and ep['shared'] and person in ep['participants']]
    # Use the game event time, not an associated mood's date.
    def game_moment(ep):
        return next(m for m in ep['notable_moments'] if m['kind'] == 'jeu_fini')
    games.sort(key=lambda ep: (_seconds(game_moment(ep)['at']), game_moment(ep)['id']))
    last = _answer(None, [], 0.)
    if games:
        ep, moment = games[-1], game_moment(games[-1])
        last = _answer({'game': ep['game'], 'outcome': ep['outcome'], 'at': moment['at']},
                       [moment['id']], ep['confidence'])
    lost = [ep for ep in games if ep['game'] in _LOSS_PHRASES and ep['outcome'] == 'lost'
            and now - window <= _seconds(game_moment(ep)['at']) <= now]
    losses = _answer([{'game': ep['game'], 'at': game_moment(ep)['at'],
                      'sources': [game_moment(ep)['id']]} for ep in reversed(lost)],
                     [game_moment(ep)['id'] for ep in reversed(lost)], CONFIDENCE_EXPLICIT_RESULT if lost else 0.)
    counts = Counter(ep['game'] for ep in games if ep['game'])
    favourite = _answer(None, [], 0., basis='recorded_frequency')
    if counts and complete:
        highest = max(counts.values())
        winners = [game for game, count in counts.items() if count == highest]
        if highest >= 2 and len(winners) == 1:
            # Include competing evidence, not just the winning activity.
            favourite = _answer(winners[0], [game_moment(ep)['id'] for ep in games if ep['game']],
                                min(CONFIDENCE_FREQUENCY_CAP, CONFIDENCE_FREQUENCY_WEIGHT * highest / sum(counts.values())
                                    + CONFIDENCE_FREQUENCY_BASE),
                                basis='recorded_frequency', count=highest, total=sum(counts.values()))
    visits = [m for ep in episodes if ep['kind'] == 'visite' and person in ep['participants']
              for m in ep['notable_moments'] if m['kind'] in ('visage_vu', 'retrouvailles')]
    visit = _answer(None, [], 0.)
    if visits:
        moment = max(visits, key=lambda m: (_seconds(m['at']), m['id']))
        visit = _answer({'at': moment['at'], 'ago_seconds': now - _seconds(moment['at'])}, [moment['id']], CONFIDENCE_VISIT)
    answers = {'last_shared_game': last, 'recently_lost_games': losses,
               'favourite_activity': favourite, 'last_visit': visit}
    for answer in answers.values():
        answer['complete'] = complete
        if not complete:
            answer['confidence'] = min(answer['confidence'], CONFIDENCE_INCOMPLETE_CAP)
    return {'person': person, 'complete': complete, 'nature': DEDUCTION,
            'source': 'cozmonaute', 'confidence': max(a['confidence'] for a in answers.values()),
            'sources': sorted({i for a in answers.values() for i in a['sources']}
                              | {game_moment(ep)['id'] for ep in games if ep['game']}), **answers}


def _times(count):
    return {1: _('once'), 2: _('twice'), 3: _('three times')}.get(count, _('{count} times', count=count))


def daily_reflection(events, *, now, day=None, share_names=False, tz=timezone.utc,
                     complete=True, total_count=None):
    """Summarize only evidence on a civil day in an explicitly supplied timezone.

    UTC is the deterministic default; pass ZoneInfo for the robot's local day.
    Only known game labels enter prose; arbitrary data cannot smuggle a name
    into a masked summary. A lack of evidence is not a claim of inactivity.
    """
    events, complete = _evidence_scope(events, complete, total_count)
    now = _seconds(now)
    today = datetime.fromtimestamp(now, tz).date()
    day = today if day is None else date.fromisoformat(day) if isinstance(day, str) else day
    if type(day) is not date:
        raise ValueError(_('Invalid day.'))
    episodes = segment_episodes(events, now=now)
    def on_day(moment):
        return datetime.fromtimestamp(_seconds(moment['at']), tz).date() == day
    games, other = [], []
    for ep in episodes:
        moments = [m for m in ep['notable_moments'] if on_day(m)]
        if ep['kind'] == 'jeu':
            core = next((m for m in moments if m['kind'] in ('jeu_fini', 'jeu_solo')), None)
            if core:
                games.append((ep, core))
        elif moments:
            other.append((ep, moments))
    clauses, sources = [], []
    groups = {}
    for ep, moment in games:
        key = (tuple(ep['participants']) if ep['shared'] else (), ep['shared'])
        groups.setdefault(key, []).append((ep, moment))
    people_seen = sorted({person for people, _unused in groups for person in people})
    for (people, shared), group in groups.items():
        phrase = _('I played {times}', times=_times(len(group))) if complete else _('I played at least {times}', times=_times(len(group)))
        if people:
            masked = _('someone') if len(people_seen) == 1 else _('person {number}', number=people_seen.index(people[0]) + 1)
            phrase = _('{play} with {person}', play=phrase, person=(people[0][len(PERSON_PREFIX):] if share_names is True else masked))
        elif shared:
            phrase = _('{play} at a shared game', play=phrase)
        else:
            phrase = _('{play} on my own', play=phrase)
        clauses.append(phrase)
        sources.extend(m['id'] for _unused, m in group)
    losses = sorted({ep['game'] for ep, _unused in games if ep['outcome'] == 'lost' and ep['game'] in _LOSS_PHRASES})
    for game in losses:
        clauses.append(_('I lost {game}', game=i18n._(_LOSS_PHRASES[game])))
    # When games exist, they are enough for a short reflection. Other evidence
    # is summarized only when it actually supports the selected clause.
    if not games:
        for ep, moments in other:
            if ep['kind'] == 'visite':
                seen = [m for m in moments if m['kind'] in ('visage_vu', 'retrouvailles')]
                if not seen:
                    continue
                name = ep['participants'][0][len(PERSON_PREFIX):] if ep['participants'] and share_names is True else _('someone')
                clauses.append(_('I saw {person}', person=name))
                sources.extend(m['id'] for m in seen)
            elif ep['kind'] == 'apprentissage':
                core = [m for m in moments if m['kind'].startswith('apprentissage') or m['kind'] == 'competence']
                if not core:
                    continue
                clauses.append(_('a learning session was recorded'))
                sources.extend(m['id'] for m in core)
            elif ep['kind'] == 'sommeil':
                for kind in ('sommeil_debut', 'sommeil_fin'):
                    explicit = [m for m in moments if m['kind'] == kind]
                    if explicit:
                        clauses.append(_('a sleep ending was recorded') if kind == 'sommeil_fin' else _('a sleep beginning was recorded'))
                        sources.extend(m['id'] for m in explicit)
    prefix = _('Today, ') if day == today else _('On {date}, ', date=day.isoformat())
    if not complete:
        prefix = _('From my incomplete memories, ')
    # Repeated sightings do not need repeated clauses, but keep all evidence.
    clauses = list(dict.fromkeys(clauses))
    text = _('{prefix}{summary}.', prefix=prefix, summary=_(' and ').join(clauses) if clauses else _("I don't have enough memories to summarize this day"))
    people = sorted({p for ep, _unused in (games if games else other) for p in ep['participants']})
    return {'_person_binding': _person_binding(people[0]) if len(people) == 1 else None,
            'day': day.isoformat(), 'text': text, 'nature': INTERPRETATION, 'source': 'cozmonaute',
            'confidence': (CONFIDENCE_DERIVED if complete else CONFIDENCE_INCOMPLETE_CAP) if clauses else 0.,
            'complete': complete, 'game_count': len(games),
            'person_count': len(people),
            'loss_counts': dict(sorted(Counter(ep['game'] for ep, _unused in games
                                              if ep['outcome'] == 'lost' and ep['game'] in _LOSS_PHRASES).items())),
            'sources': sorted(set(sources))}


def _person_binding(person):
    # Private integrity binding only; never persist or expose this digest.
    return hashlib.sha256(person.encode('utf-8')).hexdigest()


def as_fact(view, *, subject=None):
    """Compact, nameless set_fact kwargs; display consent never affects storage.

    Person identity lives ONLY in the fact subject (masked by MCP). A reflection
    needs an explicit subject matching the person in its input scope; cross-person
    reflections are rejected and must stay transient or be recomputed per person.
    Anonymous views can use e.g. 'episodes'.
    Unknown activity labels and free text are omitted, since they may hold names.
    Oversized evidence is rejected rather than silently losing erasure links;
    callers must split the input into smaller views in that exceptional case.
    """
    nature = {DEDUCTION: 'deduction', INTERPRETATION: 'interpretation'}.get(view.get('nature'))
    if nature is None:
        raise ValueError(_('Derived nature expected.'))
    people = view.get('participants', []) or ([view['person']] if view.get('person') else [])
    if len(people) > 1:
        raise ValueError(_('A persisted view must belong to a single subject.'))
    if people:
        if subject is not None and subject != people[0]:
            raise ValueError(_('View subject differs from personal evidence.'))
        subject = people[0]
    if not isinstance(subject, str) or not subject:
        raise ValueError(_('A subject is required for a persisted view.'))
    if 'day' in view and view.get('person_count', 0):
        if (view['person_count'] > 1 or not _person(subject)
                or view.get('_person_binding') != _person_binding(subject)):
            raise ValueError(_('Personal reflection requires a single matching person subject.'))
    elif not people and _person(subject):
        raise ValueError(_('An anonymous view cannot be attributed to a person.'))
    sources = list(dict.fromkeys(view['sources']))
    value = {'view_version': 1, 'nature': view['nature'], 'sources': sources,
             'complete': view.get('complete', True)}
    if people or view.get('person_count', 0):
        value['participants'] = ['subject']
    if 'kind' in view:
        value['kind'] = view['kind'] if view['kind'] in ('jeu', 'visite', 'apprentissage', 'sommeil') else None
        value['activities'] = [a for a in view['activities'] if a in _GAMES or a in ('visite', 'apprentissage', 'sommeil')]
        value['outcome'] = view.get('outcome')
        value['event_count'] = len(sources)
    elif 'day' in view:
        value['day'] = date.fromisoformat(view['day']).isoformat()
        value['game_count'] = view['game_count']
        value['loss_counts'] = {k: v for k, v in view['loss_counts'].items() if k in _LOSS_PHRASES}
    elif 'person' in view:
        last = view['last_shared_game']['value']
        value['last_shared_game'] = ({'game': last['game'] if last['game'] in _GAMES else None,
                                      'outcome': last['outcome']} if last else None)
        favourite = view['favourite_activity']
        value['favourite_activity'] = favourite['value'] if favourite['value'] in _GAMES else None
        value['activity_count'] = favourite.get('count', 0)
        value['loss_count'] = len(view['recently_lost_games']['value'])
    else:
        raise ValueError(_('Unknown view.'))
    for payload in (value, sources):
        if len(json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()) > MAX_DATA_BYTES:
            raise ValueError(_('View too large; split the evidence.'))
    return {'subject': subject, 'value': value, 'nature': nature, 'source': 'cozmonaute',
            'confidence': view['confidence'], 'evidence': sources.copy()}


def affected_view_facts(facts, erased_event_ids):
    """List stored view fact rows to delete/recompute before serving after erasure.

    Pass facts captured before erasure and the ids actually removed (including
    retention). Snapshot facts BEFORE EVERY retention pass as well as erase():
    retention rewrites preuves in place, so post-retention facts lose those links.
    Alternatively recompute all stored views on every retention run. This is pure:
    it neither deletes facts nor changes input rows.
    Compare before/after event ids using complete evidence, never a 100-row slice.
    Person-bound facts are also removed directly by Memoire.erase('personne').
    """
    erased = set(erased_event_ids)
    return [fact for fact in facts
            if isinstance(fact.get('valeur', fact.get('value')), Mapping)
            and fact.get('valeur', fact.get('value')).get('view_version') == 1
            and erased.intersection(fact.get('preuves', fact.get('evidence', [])))]
