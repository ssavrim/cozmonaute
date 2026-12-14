"""Console-owned, local game progress; no original profile or robot NV data.

Updates change RAM immediately. One worker writes bounded snapshots outside
the robot lock, keeping stop commands independent of disk latency.
"""
from . import i18n
from .i18n import N_
from .paths import app_data_path

from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile
import threading


LEVELS = ((N_('Discovery'), 3.2), (N_('Relaxed'), 2.4), (N_('Lively'), 1.7), (N_('Fast'), 1.2))
MAX_COUNT = 2**31 - 1
MAX_BYTES = 32768


def default_path():
    return app_data_path('progress.json', historical_first=True)


def fresh_progress():
    return {'format': 'cozmo-rea.progress', 'version': 1, 'level': 0,
            'up_streak': 0, 'down_streak': 0, 'played': 0,
            'levels': [{'played': 0, 'best_score': None, 'best_ms': None} for _ in LEVELS],
            'recent': []}


class UnsupportedProfile(ValueError):
    pass


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _time(value):
    return value is None or (type(value) in (int, float) and 0 <= value <= 3200 and math.isfinite(value))


def validate_progress(value):
    """Strict, versioned data only; no type names, arbitrary fields or imports."""
    if not isinstance(value, dict) or value.get('format') != 'cozmo-rea.progress':
        raise ValueError('Unknown profile format')
    if type(value.get('version')) is not int or value['version'] != 1:
        raise UnsupportedProfile('Unsupported profile version')
    if set(value) != set(fresh_progress()):
        raise ValueError('Unexpected profile fields')
    if not _integer(value['level'], 0, 3) or any(not _integer(value[k], 0, 1) for k in ('up_streak', 'down_streak')):
        raise ValueError('Invalid progression level or streak')
    if value['up_streak'] and value['down_streak']:
        raise ValueError('Conflicting streaks')
    if not _integer(value['played'], 0, MAX_COUNT):
        raise ValueError('Invalid play count')
    levels = value['levels']
    if not isinstance(levels, list) or len(levels) != len(LEVELS):
        raise ValueError('Invalid level records')
    for record in levels:
        if not isinstance(record, dict) or set(record) != {'played', 'best_score', 'best_ms'}:
            raise ValueError('Invalid level record')
        if not _integer(record['played'], 0, MAX_COUNT) or not _time(record['best_ms']):
            raise ValueError('Invalid record values')
        if record['played'] == 0:
            if record['best_score'] is not None or record['best_ms'] is not None:
                raise ValueError('Unplayed level has a record')
        elif not _integer(record['best_score'], 0, 6) or (record['best_score'] == 0) != (record['best_ms'] is None):
            raise ValueError('Invalid score record')
    if sum(record['played'] for record in levels) != value['played']:
        raise ValueError('Inconsistent play counts')
    recent = value['recent']
    if not isinstance(recent, list) or len(recent) != min(value['played'], 30):
        raise ValueError('Invalid recent history size')
    for record in recent:
        if not isinstance(record, dict) or set(record) != {'level', 'score', 'best_ms', 'automatic'}:
            raise ValueError('Invalid recent game')
        if not _integer(record['level'], 0, 3) or not _integer(record['score'], 0, 6) or type(record['automatic']) is not bool:
            raise ValueError('Invalid recent game values')
        if not _time(record['best_ms']) or (record['score'] == 0) != (record['best_ms'] is None):
            raise ValueError('Invalid recent game time')
        best = levels[record['level']]
        if not best['played'] or record['score'] > best['best_score'] or (record['best_ms'] is not None and record['best_ms'] < best['best_ms']):
            raise ValueError('History contradicts level records')
    return deepcopy(value)


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _read(path):
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Profile too large')
    return validate_progress(json.loads(raw, object_pairs_hook=_pairs))


def _atomic_write(path, data):
    """Replace within the same directory after syncing the complete temp file."""
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.progress-', delete=False) as stream:
            name = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        if hasattr(os, 'O_DIRECTORY'):
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if name is not None and os.path.exists(name):
            os.unlink(name)


class LocalProgress:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else None
        self.condition = threading.Condition()
        self.data = fresh_progress()
        self.state = 'memory'
        self.recovered = False
        self._last_good = None
        self._lock_file = None
        self._thread = None
        self._pending = None
        self._revision = self._attempted = self._saved = 0
        self._stopping = False
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(str(self.path) + '.lock', os.O_RDWR | os.O_CREAT, 0o600)
            self._lock_file = os.fdopen(fd, 'r+b')
            if os.name == 'nt':
                import msvcrt
                if not self._lock_file.read(1):
                    self._lock_file.write(b'0'); self._lock_file.flush()
                self._lock_file.seek(0)
                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._load()
        except (OSError, ValueError, RecursionError):
            self.state = 'blocked'
            self._release_lock()
            return
        self.state = 'saved'
        self._thread = threading.Thread(target=self._worker, name='ConsoleProgress', daemon=True)
        self._thread.start()

    def _release_lock(self):
        if self._lock_file:
            self._lock_file.close()
            self._lock_file = None

    def _load(self):
        backup = Path(str(self.path) + '.bak')
        try:
            self.data = _read(self.path)
        except UnsupportedProfile:
            # Never replace a newer primary with an older backup.
            raise
        except (OSError, ValueError, RecursionError) as error:
            try:
                self.data = _read(backup)
                self.recovered = True
            except FileNotFoundError:
                if not isinstance(error, FileNotFoundError):
                    raise error
                return
        self._last_good = self._serialize(self.data)

    @staticmethod
    def _serialize(data):
        return (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n').encode()

    def record(self, level, results, automatic):
        """Only complete six-round games count; interruptions never adjust skill."""
        if not _integer(level, 0, 3) or type(automatic) is not bool or len(results) != 6:
            raise ValueError('A complete game and valid level are required')
        for index, result in enumerate(results, 1):
            if result.get('round') != index or result.get('outcome') not in ('hit', 'early', 'miss'):
                raise ValueError('Invalid game result')
            elapsed = result.get('elapsed_ms')
            if not _time(elapsed) or (result['outcome'] == 'hit') != (elapsed is not None):
                raise ValueError('Invalid game timing')
        times = [r['elapsed_ms'] for r in results if r['outcome'] == 'hit']
        score, best = len(times), min(times) if times else None
        with self.condition:
            if self._stopping:
                raise ValueError('Profile is closed')
            data = self.data
            if data['played'] >= MAX_COUNT:
                return
            data['played'] += 1
            record = data['levels'][level]
            record['played'] += 1
            record['best_score'] = max(score, record['best_score'] or 0)
            if best is not None:
                record['best_ms'] = min(best, record['best_ms']) if record['best_ms'] is not None else best
            data['recent'].append({'level': level, 'score': score, 'best_ms': best, 'automatic': automatic})
            data['recent'] = data['recent'][-30:]
            # Own rules: two consecutive high/low automatic scores, one step.
            if automatic:
                data['up_streak'] = data['up_streak'] + 1 if score >= 5 else 0
                data['down_streak'] = data['down_streak'] + 1 if score <= 2 else 0
                if data['up_streak'] == 2 or data['down_streak'] == 2:
                    data['level'] = max(0, min(3, level + (1 if data['up_streak'] == 2 else -1)))
                    data['up_streak'] = data['down_streak'] = 0
            else:
                data['up_streak'] = data['down_streak'] = 0
            if self._thread is not None:
                self._revision += 1
                self._pending = (self._revision, self._serialize(data))
                self.state = 'pending'
                self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return {**deepcopy(self.data), 'storage': self.state, 'recovered': self.recovered,
                    'level_options': [{'level': i, 'label': i18n._(label), 'response_s': seconds}
                                      for i, (label, seconds) in enumerate(LEVELS)]}

    def _worker(self):
        try:
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self._pending is not None or self._stopping)
                    if self._pending is None:
                        return
                    revision, payload = self._pending
                    self._pending = None
                try:
                    if self._last_good is not None:
                        _atomic_write(Path(str(self.path) + '.bak'), self._last_good)
                    _atomic_write(self.path, payload)
                except OSError:
                    successful = False
                else:
                    successful = True
                    self._last_good = payload
                with self.condition:
                    self._attempted = revision
                    if successful:
                        self._saved = revision
                    self.state = 'pending' if self._pending else 'saved' if successful else 'error'
                    self.condition.notify_all()
        finally:
            self._release_lock()

    def flush(self, timeout=2):
        """Wait for the current revision and report whether it was saved.

        False can indicate a failed write or expiry while the worker remains
        pending. The snapshot's storage field distinguishes those states.
        """
        with self.condition:
            if self._thread is None:
                return self.path is None
            revision = self._revision
            self.condition.wait_for(lambda: self._attempted >= revision, timeout)
            return self._saved >= revision

    def close(self):
        with self.condition:
            self._stopping = True
            self.condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2)
