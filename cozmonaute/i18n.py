"""Interface and message language. English is the source language.

Every user-facing message in the code is an English string passed through ``_()``;
other languages translate the English text itself, so no message identifiers exist.
Catalogs are JSON objects ``{"English text": "translation"}``:

* ``locales/<code>/ui.json`` holds the strings of the web interface (served to the browser);
* every other ``locales/<code>/*.json`` holds server-side messages (errors, events, reasons);
  one file per area, so that areas can be translated independently.

Placeholders use ``str.format`` names: ``_('Battery at {percent} %', percent=40)``. A message
without a translation is shown in English. Packaged sequence labels are also English source
strings in JSON; they are translated at output and checked by ``scripts/check_locales.py``.
Never build a translatable message by concatenation or with an f-string: the English text must stay one literal so that it can be looked up.
"""
import json
import os
from pathlib import Path
import tempfile
import threading

SUPPORTED = (('en', 'English'), ('fr', 'Français'))
DEFAULT_LANGUAGE = 'en'
LOCALES = Path(__file__).with_name('locales')

_lock = threading.RLock()
_language = DEFAULT_LANGUAGE
_catalogs = {}


def _codes():
    return [code for code, _name in SUPPORTED]


def normalize(code):
    """Return a supported language code, or ``None``."""
    if not isinstance(code, str):
        return None
    base = code.strip().lower().replace('_', '-').split('-')[0]
    return base if base in _codes() else None


def negotiate(accept_language):
    """Pick the best supported language of an ``Accept-Language`` header, else the default."""
    ranked = []
    for index, part in enumerate(str(accept_language or '').split(',')):
        name, _sep, params = part.partition(';')
        quality = 1.0
        if params.strip().startswith('q='):
            try:
                quality = float(params.strip()[2:])
            except ValueError:
                quality = 0.0
        code = normalize(name)
        if code and quality > 0:
            ranked.append((-quality, index, code))
    return sorted(ranked)[0][2] if ranked else DEFAULT_LANGUAGE


def language():
    with _lock:
        return _language


def set_language(code):
    """Switch the process language. Raises ``ValueError`` for an unsupported code."""
    global _language
    normalized = normalize(code)
    if normalized is None:
        raise ValueError(_('Unsupported language.'))
    with _lock:
        _language = normalized
    return normalized


def _load(code, ui):
    key = (code, ui)
    with _lock:
        if key not in _catalogs:
            merged = {}
            folder = LOCALES / code
            for path in sorted(folder.glob('*.json')) if folder.is_dir() else []:
                if (path.name == 'ui.json') != ui:
                    continue
                data = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(data, dict):
                    raise ValueError(f'{path}: a catalog is a JSON object')
                merged.update({k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)})
            _catalogs[key] = merged
        return _catalogs[key]


def reload():
    """Forget the loaded catalogs (tests and development)."""
    with _lock:
        _catalogs.clear()


def ui_catalog(code):
    """The interface catalog of a language, for the browser. English needs none."""
    normalized = normalize(code)
    if normalized is None:
        raise ValueError(_('Unsupported language.'))
    return {} if normalized == DEFAULT_LANGUAGE else dict(_load(normalized, True))


def server_catalog(code):
    normalized = normalize(code)
    return {} if normalized in (None, DEFAULT_LANGUAGE) else dict(_load(normalized, False))


def _(message, **params):
    """Translate an English message into the current language, then fill its placeholders."""
    current = language()
    text = server_catalog(current).get(message, message) if current != DEFAULT_LANGUAGE else message
    return text.format(**params) if params else text


def N_(message):
    """Mark a message for translation without translating it now (module-level constants)."""
    return message


class LanguagePreference:
    """The chosen language, kept in the user's configuration directory."""

    def __init__(self, path=None):
        root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
        self.path = Path(path) if path is not None else root / 'cozmonaute/language.json'

    def load(self, accept_language=None):
        """The saved language, else the browser's, else English."""
        try:
            saved = normalize(json.loads(self.path.read_text(encoding='utf-8')).get('language'))
        except (OSError, ValueError, AttributeError):
            saved = None
        return saved or (negotiate(accept_language) if accept_language else DEFAULT_LANGUAGE)

    def save(self, code):
        normalized = normalize(code)
        if normalized is None:
            raise ValueError(_('Unsupported language.'))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix='.language-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump({'language': normalized}, stream)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return set_language(normalized)
