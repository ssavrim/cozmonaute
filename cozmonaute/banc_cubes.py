"""Measurement bench of the cube radio signals (docs/specs/protocoles-evaluation.md, « Banc des cubes »).

The person picks a gesture, starts a trial, does the gesture and stops the trial. While a trial runs, every cube radio
message the robot sends is kept with the host monotonic time of its dispatch by PyCozmo and all its fields. Finished
trials are appended to a session file, one JSON object per line, in a private folder; the export gathers them into one
JSON document. When no trial runs, `record` returns at once and nothing else happens.

Memory is bounded: the samples of one trial (beyond the cap, messages are only counted), the trials of a session and
the samples of a session. Past trials stay in memory as summaries only.
"""
from datetime import datetime, timezone
import enum
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time


FORMAT = 'cozmonaute.banc-cubes'
VERSION = 1
PROTOCOL = 'docs/specs/protocoles-evaluation.md#banc-des-cubes-étape-0'
# Gestures of the protocol, plus a reference trial with the cube left alone.
GESTURES = (
    ('immobile', 'immobile'),
    ('tape', 'tapé'),
    ('secoue', 'secoué'),
    ('retourne', 'retourné sur une autre face'),
    ('glisse', 'glissé sans le lever'),
    ('souleve', 'soulevé de 5 cm puis reposé'),
    ('lache', 'lâché de 2 cm'),
    ('manipulation', 'manipulation ordinaire'),
)
GESTURE_LABELS = dict(GESTURES)
# Cube radio messages of PyCozmo's protocol (third_party/pycozmo/pycozmo/protocol_encoder.py).
SIGNALS = ('ObjectMoved', 'ObjectStoppedMoving', 'ObjectUpAxisChanged', 'ObjectAccel', 'ObjectTapped',
           'ObjectTapFiltered', 'ObjectConnectionState')
END_REASONS = {'termine': 'terminé', 'arret': 'bouton Arrêt', 'deconnexion': 'robot déconnecté',
               'duree_max': 'durée maximale atteinte'}

MAX_SAMPLES = 30000             # per trial: 15 min of accelerometer stream for one cube (≈ 33 per second)
MAX_TRIALS = 400                # per session: the protocol asks for 2 × 20 trials of 6 gestures, plus references
MAX_SESSION_SAMPLES = 400000
MAX_TRIAL_S = 900.0             # longer than the 10 min of ordinary manipulation of the protocol
MAX_AXES = 20                   # up-axis sequence kept in a summary
TEXT_MAX = 40                   # person and note fields
RECENT = 30                     # trial summaries returned to the interface


def default_root():
    """The folder of the bench sessions, private to the user."""
    data_home = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    return data_home / 'cozmo-console' / 'bancs'


def code_version():
    """Short commit of the running checkout, or None."""
    try:
        result = subprocess.run(['git', 'describe', '--always', '--dirty'], cwd=Path(__file__).resolve().parent,
                                capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()[:40] or None


def iso(wall):
    return datetime.fromtimestamp(wall, timezone.utc).isoformat(timespec='milliseconds')


def _value(value):
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value, 5) if math.isfinite(value) else None
    return str(value)[:40]


def fields(packet):
    """The fields of a PyCozmo packet, as JSON values (enums by name)."""
    names = []
    for cls in type(packet).__mro__:
        names.extend(name.lstrip('_') for name in getattr(cls, '__slots__', ()) if name.startswith('_'))
    result = {}
    for name in names:
        if name in result or name in ('type', 'id', 'data'):
            continue
        try:
            result[name] = _value(getattr(packet, name))
        except AttributeError:
            continue
    return result


def _text(value):
    if value is None:
        return ''
    if not isinstance(value, str):
        raise BenchError('Texte invalide.')
    return ' '.join(value.split())[:TEXT_MAX]


class BenchError(Exception):
    pass


class _Trial:
    def __init__(self, number, gesture, person, note, accel, cubes, now, wall):
        self.number, self.gesture, self.person, self.note, self.accel = number, gesture, person, note, accel
        self.cubes = {str(k): v for k, v in cubes.items()}
        self.start, self.wall, self.end = now, wall, None
        self.samples, self.dropped = [], 0
        self.counts = {name: 0 for name in SIGNALS}
        self.accel_max = self.accel_min = self.moved_max = None
        self.first_accel = None
        self.axes, self.axis_changes, self.taps = [], 0, 0
        self.streamed = set()           # object ids asked to stream ObjectAccel
        self.reason = None

    def add(self, kind, data, now):
        self.counts[kind] += 1
        if kind == 'ObjectAccel':
            norm = _norm(data, 'accel_')
            if norm is not None:
                self.accel_max = norm if self.accel_max is None else max(self.accel_max, norm)
                self.accel_min = norm if self.accel_min is None else min(self.accel_min, norm)
            if self.first_accel is None:
                self.first_accel = now - self.start
        elif kind == 'ObjectMoved':
            norm = _norm(data, 'active_accel_')
            if norm is not None:
                self.moved_max = norm if self.moved_max is None else max(self.moved_max, norm)
        elif kind == 'ObjectUpAxisChanged':
            self.axis_changes += 1
            if len(self.axes) < MAX_AXES:
                self.axes.append(data.get('axis'))
        elif kind == 'ObjectTapped':
            self.taps += int(data.get('num_taps') or 0)
        elif kind == 'ObjectConnectionState' and data.get('object_id') is not None:
            self.cubes[str(data['object_id'])] = {'type': data.get('object_type'),
                                                  'factory_id': data.get('factory_id'),
                                                  'connected': data.get('connected')}
        if len(self.samples) < MAX_SAMPLES:
            self.samples.append({'t': round(now - self.start, 4), 'type': kind, **data})
        else:
            self.dropped += 1

    def duration(self, now=None):
        end = self.end if self.end is not None else now
        return max(0.0, end - self.start)

    def summary(self, now=None):
        duration = self.duration(now)
        rates = {name: round(n / duration, 2) if duration > 0 else None for name, n in self.counts.items()}

        def r(value):
            return round(value, 4) if value is not None else None
        return {'numero': self.number, 'geste': self.gesture, 'libelle': GESTURE_LABELS[self.gesture],
                'personne': self.person, 'note': self.note, 'debut': iso(self.wall),
                'duree_s': round(duration, 3), 'fin': self.reason,
                'flux_accel': self.accel, 'comptes': dict(self.counts), 'debits': rates,
                'echantillons': len(self.samples), 'ignores': self.dropped,
                'accel_max': r(self.accel_max), 'accel_min': r(self.accel_min), 'mouvement_max': r(self.moved_max),
                'premier_accel_s': r(self.first_accel), 'changements_face': self.axis_changes,
                'faces': list(self.axes), 'tapes': self.taps}

    def document(self):
        return {'type': 'essai', **self.summary(), 'debut_hote_s': round(self.start, 4),
                'cubes': self.cubes, 'signaux': self.samples}


def _norm(data, prefix):
    try:
        values = [float(data[prefix + axis]) for axis in 'xyz']
    except (KeyError, TypeError, ValueError):
        return None
    return math.sqrt(sum(v * v for v in values)) if all(math.isfinite(v) for v in values) else None


class CubeBench:
    def __init__(self, root=None, clock=time.monotonic, wall=time.time):
        self.root = Path(root) if root is not None else None
        self.clock, self.wall = clock, wall
        self.lock = threading.Lock()
        self.file_lock = threading.Lock()
        self.recording = False          # read without the lock by the radio handlers: the fast path
        self.trial = None
        self.pending = []               # finished trial documents not yet written
        self.message = None
        self._new_session()

    def _new_session(self):
        wall = self.wall()
        stamp = datetime.fromtimestamp(wall, timezone.utc).strftime('%Y%m%d-%H%M%S')
        self.session = {'id': stamp + '-' + secrets.token_hex(2),
                        'debut': iso(wall), 'essais': [], 'echantillons': 0, 'rejets': [], 'fichier': None}
        self.header = None

    @property
    def folder(self):
        return self.root if self.root is not None else default_root()

    # Recording

    def start(self, gesture, person='', note='', accel=True, cubes=None, context=None):
        if gesture not in GESTURE_LABELS:
            raise BenchError('Geste inconnu.')
        if type(accel) is not bool:
            raise BenchError('Valeur invalide pour l’accéléromètre.')
        person, note = _text(person), _text(note)
        with self.lock:
            if self.trial is not None:
                raise BenchError('Un essai est déjà en cours.')
            if len(self.session['essais']) >= MAX_TRIALS or self.session['echantillons'] >= MAX_SESSION_SAMPLES:
                raise BenchError('Séance pleine : commence une nouvelle séance.')
            if self.header is None:
                self.header = {'type': 'seance', 'format': FORMAT, 'version': VERSION, 'id': self.session['id'],
                               'debut': self.session['debut'], 'protocole': PROTOCOL,
                               'gestes': [{'id': k, 'libelle': v} for k, v in GESTURES],
                               'limites': {'echantillons_par_essai': MAX_SAMPLES, 'essais': MAX_TRIALS,
                                           'duree_max_s': MAX_TRIAL_S},
                               'horloge': 'temps monotone du PC à la distribution du message par PyCozmo',
                               **(context or {})}
            number = len(self.session['essais']) + 1
            self.trial = _Trial(number, gesture, person, note, accel, cubes or {}, self.clock(), self.wall())
            self.message = None
            self.recording = True
            return number

    def record(self, packet, now=None):
        if not self.recording:
            return
        kind = type(packet).__name__
        if kind not in SIGNALS:
            return
        data = fields(packet)
        with self.lock:
            if self.trial is not None:
                self.trial.add(kind, data, self.clock() if now is None else now)

    def streaming(self, object_id):
        """Note that the cube was asked to stream its accelerometer; True when the trial wants the stream."""
        with self.lock:
            if self.trial is None or not self.trial.accel:
                return False
            self.trial.streamed.add(int(object_id))
            return True

    def streamed(self):
        with self.lock:
            return set(self.trial.streamed) if self.trial is not None else set()

    def overdue(self, now):
        trial = self.trial
        return trial is not None and now - trial.start >= MAX_TRIAL_S

    def end(self, reason):
        """Close the running trial; returns the object ids that streamed, or None when no trial ran. Quick: the
        writing is left to `save`."""
        if reason not in END_REASONS:
            raise BenchError('Fin d’essai inconnue.')
        with self.lock:
            trial = self.trial
            if trial is None:
                return None
            self.recording = False
            self.trial = None
            trial.end, trial.reason = self.clock(), reason
            summary = trial.summary()
            self.session['essais'].append(summary)
            self.session['echantillons'] += len(trial.samples)
            self.pending.append(trial.document())
            if reason != 'termine':
                self.message = 'Essai {} arrêté : {}.'.format(trial.number, END_REASONS[reason])
            if trial.accel and not trial.counts['ObjectAccel']:
                self.message = ((self.message + ' ') if self.message else '') + \
                    'Aucune mesure brute de l’accéléromètre reçue pendant l’essai {}.'.format(trial.number)
            return trial.streamed

    def reject_last(self):
        with self.lock:
            if self.trial is not None:
                raise BenchError('Arrête l’essai en cours d’abord.')
            kept = [t for t in self.session['essais'] if not t.get('rejete')]
            if not kept:
                raise BenchError('Aucun essai à écarter.')
            kept[-1]['rejete'] = True
            self.session['rejets'].append(kept[-1]['numero'])
            self.pending.append({'type': 'rejet', 'numero': kept[-1]['numero'], 'a': iso(self.wall())})
            return kept[-1]['numero']

    def new_session(self):
        with self.lock:
            if self.trial is not None:
                raise BenchError('Arrête l’essai en cours avant une nouvelle séance.')
        self.save()
        with self.lock:
            if self.pending:
                raise BenchError('Les essais de cette séance n’ont pas pu être enregistrés sur le disque.')
            self._new_session()
            self.message = None

    # Files

    def _path(self):
        return self.folder / 'banc-cubes-{}.jsonl'.format(self.session['id'])

    def save(self):
        """Append the finished trials to the session file (private folder and file)."""
        with self.file_lock:
            with self.lock:
                lines, header, path = list(self.pending), self.header, self._path()
                self.pending.clear()
            if not lines:
                return None
            try:
                folder = path.parent
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.chmod(folder, 0o700)
                fresh = not path.exists()
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    if fresh:
                        stream.write(json.dumps(header, ensure_ascii=False, allow_nan=False) + '\n')
                    for line in lines:
                        stream.write(json.dumps(line, ensure_ascii=False, allow_nan=False) + '\n')
            except OSError as exc:
                with self.lock:
                    self.pending[:0] = lines
                    self.message = 'Essais non enregistrés sur le disque : {}.'.format(exc.strerror or exc)
                return None
            with self.lock:
                self.session['fichier'] = str(path)
            return path

    def export(self):
        """The whole session as one JSON document, with its file name."""
        self.save()
        with self.lock:
            path, session_id = self._path(), self.session['id']
            if self.session['essais'] and self.pending:
                raise BenchError('Les essais n’ont pas pu être enregistrés sur le disque.')
        document = read_session(path) if path.exists() else {'format': FORMAT, 'version': VERSION,
                                                              'seance': None, 'essais': []}
        return document, 'banc-cubes-{}.json'.format(session_id)

    # Interface

    def snapshot(self):
        now = self.clock()
        with self.lock:
            trial = self.trial
            live = None
            if trial is not None:
                live = trial.summary(now)
                live['restant_s'] = round(max(0.0, MAX_TRIAL_S - (now - trial.start)), 1)
            trials = self.session['essais']
            per_gesture = {}
            for t in trials:
                if not t.get('rejete') and t['fin'] == 'termine':
                    per_gesture[t['geste']] = per_gesture.get(t['geste'], 0) + 1
            totals = {name: sum(t['comptes'][name] for t in trials) for name in SIGNALS}
            return {'enregistrement': trial is not None, 'gestes': [{'id': k, 'libelle': v} for k, v in GESTURES],
                    'essai': live, 'message': self.message,
                    'seance': {'id': self.session['id'], 'debut': self.session['debut'],
                               'fichier': self.session['fichier'], 'total_essais': len(trials),
                               'par_geste': per_gesture, 'comptes': totals,
                               'pleine': len(trials) >= MAX_TRIALS
                               or self.session['echantillons'] >= MAX_SESSION_SAMPLES,
                               'essais': [dict(t) for t in trials[-RECENT:]][::-1]},
                    'limites': {'echantillons_par_essai': MAX_SAMPLES, 'essais': MAX_TRIALS,
                                'duree_max_s': MAX_TRIAL_S}}


def read_session(path):
    """Read a session file (JSON Lines) or an exported session (JSON) into one document."""
    with open(path, encoding='utf-8') as stream:
        text = stream.read()
    try:
        document = json.loads(text)
    except ValueError:
        document = None
    if isinstance(document, dict) and document.get('format') == FORMAT and 'essais' in document:
        return document
    header, trials, rejected = None, [], set()
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue                    # a line cut by a crash
        if not isinstance(item, dict):
            continue
        if item.get('type') == 'seance':
            header = item
        elif item.get('type') == 'essai':
            trials.append(item)
        elif item.get('type') == 'rejet':
            rejected.add(item.get('numero'))
    for trial in trials:
        if trial.get('numero') in rejected:
            trial['rejete'] = True
    return {'format': FORMAT, 'version': VERSION, 'seance': header, 'essais': trials}
