"""Bounded local event journal with independent filtering and upload policy.

Severity order, category separator and reason-mask operations follow the
robot protocol. Storage, synchronization and record format are designed for
this console using Python's standard library.
"""
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
from enum import IntEnum
import math
import threading
import time


class Level(IntEnum):
    DEBUG = 0
    INFO = 1
    EVENT = 2
    WARN = 3
    ERROR = 4
    OFF = 5


@dataclass
class _Category:
    minimum: Level
    children: dict = field(default_factory=dict)


def _level(value, *, threshold=True):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('Integer severity required')
    result = Level(value)
    if not threshold and result == Level.OFF:
        raise ValueError('Event severity must be DEBUG through ERROR')
    return result


def _text(value, maximum, name):
    if not isinstance(value, str) or '\0' in value or len(value.encode('utf-8')) > maximum:
        raise ValueError(name + ' must be bounded UTF-8 text without NUL')
    return value


def _parts(category):
    parts = category.split('.')
    if parts[-1] == '':
        parts.pop()
    return parts


class EventJournal:
    MAX_CATEGORY_BYTES = 128
    MAX_CATEGORY_NODES = 512
    MAX_GLOBALS = 32
    MAX_GLOBAL_VALUE_BYTES = 512
    MAX_MESSAGE_BYTES = 4096

    def __init__(self, *, capacity=40, local_minimum=Level.EVENT,
                 remote_minimum=Level.OFF, game_minimum=Level.OFF, events=None, clock=time.time):
        if type(capacity) is not int or not 1 <= capacity <= 1000:
            raise ValueError('Capacity must be between 1 and 1000')
        if events is not None and (not isinstance(events, deque) or events.maxlen != capacity):
            raise ValueError('Existing event deque must have the requested capacity')
        self.events = events if events is not None else deque(maxlen=capacity)
        self._lock = threading.RLock()
        self._root = _Category(_level(local_minimum))
        self._nodes = 1
        self._remote = _level(remote_minimum)
        self._game = _level(game_minimum)
        self._network_mask = 0
        self._globals = {}
        self._closed = False
        self._clock = clock

    def _category(self, category):
        return _text(category, self.MAX_CATEGORY_BYTES, 'Category')

    def _require_open(self):
        if self._closed:
            raise ValueError('Journal is closed')

    def set_level(self, category, minimum):
        parts = _parts(self._category(category))
        minimum = _level(minimum)
        with self._lock:
            self._require_open()
            node = self._root
            first_missing = len(parts)
            for index, part in enumerate(parts):
                if part not in node.children:
                    first_missing = index
                    break
                node = node.children[part]
            needed = len(parts) - first_missing
            if self._nodes + needed > self.MAX_CATEGORY_NODES:
                raise ValueError('Category tree limit reached')
            for part in parts[first_missing:]:
                child = _Category(node.minimum)
                node.children[part] = child
                node = child
            self._nodes += needed
            node.minimum = minimum

    def _get_level(self, category):
        node = self._root
        for part in _parts(category):
            if part not in node.children:
                break
            node = node.children[part]
        return node.minimum

    def get_level(self, category):
        category = self._category(category)
        with self._lock:
            return self._get_level(category)

    def clear_levels(self):
        with self._lock:
            self._require_open()
            self._root = _Category(Level.OFF)
            self._nodes = 1

    def configure_routes(self, *, remote_minimum, game_minimum):
        remote, game = _level(remote_minimum), _level(game_minimum)
        with self._lock:
            self._require_open()
            self._remote, self._game = remote, game

    def _enabled(self, category, level):
        return not self._closed and level >= min(self._remote, self._game, self._get_level(category))

    def enabled(self, category, level):
        category, level = self._category(category), _level(level, threshold=False)
        with self._lock:
            return self._enabled(category, level)

    def set_global(self, key, value):
        key = _text(key, 128, 'Global key')
        if not key:
            raise ValueError('Global key must be nonempty')
        if value is not None:
            value = _text(value, self.MAX_GLOBAL_VALUE_BYTES, 'Global value')
        with self._lock:
            self._require_open()
            if value is None or value == '':
                self._globals.pop(key, None)
            else:
                if key not in self._globals and len(self._globals) >= self.MAX_GLOBALS:
                    raise ValueError('Global metadata limit reached')
                self._globals[key] = value

    def get_globals(self):
        with self._lock:
            return dict(self._globals)

    @staticmethod
    def _reason_mask(reason):
        if type(reason) is not int or not 0 <= reason <= 0xffffffff:
            raise ValueError('Unsigned 32-bit reason mask required')
        return reason

    def disable_network(self, reason):
        reason = self._reason_mask(reason)
        with self._lock:
            self._require_open()
            self._network_mask |= reason

    def enable_network(self, reason):
        reason = self._reason_mask(reason)
        with self._lock:
            self._require_open()
            self._network_mask &= ~reason & 0xffffffff

    @property
    def networking_disabled(self):
        with self._lock:
            return self._network_mask

    def emit(self, category, level, message, *args):
        category, level = self._category(category), _level(level, threshold=False)
        if not isinstance(message, str):
            raise ValueError('Message template must be text')
        with self._lock:
            if not self._enabled(category, level):
                return False
        message = message % args if args else message
        raw = message.encode('utf-8')
        truncated = len(raw) > self.MAX_MESSAGE_BYTES
        if truncated:
            message = raw[:self.MAX_MESSAGE_BYTES].decode('utf-8', errors='ignore')
        timestamp = self._clock()
        try:
            finite = type(timestamp) in (int, float) and math.isfinite(timestamp)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError('Finite timestamp required')
        with self._lock:
            if not self._enabled(category, level):
                return False
            record = {'message': message, 'at': timestamp, 'category': category,
                      'level': int(level), 'globals': dict(self._globals)}
            if truncated:
                record['truncated'] = True
            self.events.append(record)
            return True

    def debug(self, category, message, *args):
        return self.emit(category, Level.DEBUG, message, *args)

    def info(self, category, message, *args):
        return self.emit(category, Level.INFO, message, *args)

    def event(self, category, message, *args):
        return self.emit(category, Level.EVENT, message, *args)

    def warn(self, category, message, *args):
        return self.emit(category, Level.WARN, message, *args)

    def error(self, category, message, *args):
        return self.emit(category, Level.ERROR, message, *args)

    def records(self):
        with self._lock:
            return deepcopy(list(self.events))

    def close(self):
        with self._lock:
            self._closed = True
            self._network_mask = 0xffffffff
