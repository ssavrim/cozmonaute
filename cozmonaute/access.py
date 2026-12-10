"""Access key asked of other devices when the console listens on the network.

The computer running the console needs no key. Another device opens a link that
carries it once, and then keeps it in a cookie. The connection is not encrypted:
the key keeps out the other devices of a trusted network, not someone who can
read its traffic.
"""
import hmac
import html
import ipaddress
import os
from pathlib import Path
import re
import secrets
from urllib.parse import parse_qs

from .i18n import _

PARAMETER = 'access'
COOKIE_DAYS = 365
KEY_RE = re.compile(r'[A-Za-z0-9_-]{16,128}')


def default_path():
    root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return root / 'cozmonaute/access-key'


def is_this_computer(address):
    try:
        ip = ipaddress.ip_address(address.split('%', 1)[0])
    except ValueError:
        return False
    mapped = getattr(ip, 'ipv4_mapped', None)
    return (mapped or ip).is_loopback


class AccessKey:
    """The key of this installation, created on first use. Delete the file to replace it."""

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_path()
        self.value = self._load() or self._create()

    def _load(self):
        try:
            value = self.path.read_text(encoding='ascii').strip()
        except (FileNotFoundError, UnicodeDecodeError):
            return None
        return value if KEY_RE.fullmatch(value) else None

    def _create(self):
        value = secrets.token_urlsafe(18)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + '.new')
        temporary.unlink(missing_ok=True)
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
            stream.write(value + '\n')
        os.replace(temporary, self.path)
        return value

    def matches(self, candidate):
        return bool(candidate) and hmac.compare_digest(candidate.encode(), self.value.encode())

    def link(self, host, port):
        return f'http://{host}:{port}/?{PARAMETER}={self.value}'

    @staticmethod
    def cookie_name(port):
        # Browsers share cookies between the ports of a host.
        return f'cozmonaute_access_{port}'

    def cookie(self, port):
        return (f'{self.cookie_name(port)}={self.value}; Path=/; Max-Age={COOKIE_DAYS * 86400}; '
                'HttpOnly; SameSite=Lax')

    def in_cookies(self, header, port):
        name = self.cookie_name(port)
        for part in (header or '').split(';'):
            key, _separator, value = part.strip().partition('=')
            if key == name and self.matches(value):
                return True
        return False


def offered_key(query):
    """The key in a query string, also accepted as a whole pasted link; None without one."""
    values = parse_qs(query).get(PARAMETER)
    if not values:
        return None
    value = values[0].strip()
    return value.rsplit(PARAMETER + '=', 1)[-1]


def locked_page(wrong):
    """What another device sees without the key. No script or style: the page stands alone."""
    message = _('This key is not correct.') if wrong else ''
    return ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Cozmonaute</title></head><body><h1>{html.escape(_("This console is protected"))}</h1>'
            f'<p>{html.escape(_("On the computer that runs it, open Settings, then Information, and open the link shown there on this device."))}</p>'
            f'<p role="alert">{html.escape(message)}</p>'
            f'<form method="get" action="/"><label>{html.escape(_("Or paste the link here:"))} '
            f'<input name="{PARAMETER}" autocomplete="off" required></label> '
            f'<button>{html.escape(_("Open"))}</button></form></body></html>').encode()
