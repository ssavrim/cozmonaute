import argparse
import html
import json
import mimetypes
import os
import re
import signal
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import i18n, resource_install
from .access import AccessKey, is_this_computer, locked_page, offered_key
from .instance_lock import InstanceAlreadyRunning, InstanceLock
from .realtime import MAX_CONNECTIONS, LiveChannel, handshake_problem, accept_key
from .robot import RobotError, RobotSession
from .programs import compile_program
from .llm import SequencePlanner
from .settings import ConnectionSettings
from .i18n import _

STATIC = Path(__file__).parent / 'static'
STATIC_FILES = ('/', '/settings', '/i18n.js', '/app.js', '/settings.js', '/voices.js', '/memory.js', '/studio.js', '/editor.js', '/media.js', '/brand.js', '/style.css', '/console-mark.svg',
                '/fonts/nunito.woff2', '/fonts/inter.woff2', '/icons/icon-192.png', '/icons/icon-512.png',
                '/icons/maskable-512.png', '/icons/apple-touch-icon.png')
# Browsers fetch these without cookies to install the app; they say nothing about the robot.
PUBLIC_PATHS = frozenset({'/manifest.webmanifest', '/console-mark.svg', '/icons/icon-192.png',
                          '/icons/icon-512.png', '/icons/maskable-512.png', '/icons/apple-touch-icon.png'})


def web_manifest():
    """Installable-app manifest; the name comes from the meta tags of index.html."""
    page = (STATIC / 'index.html').read_text(encoding='utf-8')

    def meta(name):
        match = re.search(r'<meta name="%s" content="([^"]*)"' % re.escape(name), page)
        return html.unescape(match[1]).strip() if match else ''
    name = meta('application-name') or 'Cozmo'
    tagline = meta('app-tagline')
    icons = [{'src': '/icons/icon-192.png', 'sizes': '192x192', 'type': 'image/png'},
             {'src': '/icons/icon-512.png', 'sizes': '512x512', 'type': 'image/png'},
             {'src': '/icons/maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'}]
    return {'name': f'{name} · {tagline}' if tagline else name, 'short_name': name, 'lang': 'en',
            'start_url': '/', 'scope': '/', 'display': 'standalone',
            'background_color': '#f7f5f0', 'theme_color': '#0f1419', 'icons': icons}
LOOPBACK_NAMES = frozenset({'127.0.0.1', 'localhost'})
# Light status pushed over the WebSocket: heavy fields the page does not read continuously are left out.
LIVE_STATUS_DROPPED = ('memory', 'world', 'saved_cubes', 'cube_diagnostics')
LIVE_STATUS_EVENTS = 12


def host_name(header):
    """Host header without its port, lower-cased ('[::1]:80' -> '::1')."""
    header = (header or '').strip().lower()
    if header.startswith('['):
        return header[1:header.find(']')] if ']' in header else ''
    return header.rsplit(':', 1)[0] if header.count(':') == 1 else header


def host_port(header):
    header = (header or '').strip()
    tail = header.rsplit(']', 1)[-1] if header.startswith('[') else header
    return tail.rsplit(':', 1)[1] if ':' in tail else ''


def local_names(bind):
    """Names this machine answers to when listening beyond the loopback.

    Requests must still name one of them in their Host header, which keeps the
    protection against DNS rebinding: a foreign page cannot reach the console
    through a domain name it controls.
    """
    import socket
    names = set(LOOPBACK_NAMES)
    hostname = socket.gethostname().lower()
    names.update({hostname, hostname + '.local', hostname + '.lan'})
    if bind not in ('0.0.0.0', '::', ''):
        names.add(bind.lower())
    try:
        # Address used for outgoing traffic, i.e. the one the LAN sees.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('192.0.2.1', 9))
            names.add(probe.getsockname()[0])
    except OSError:
        pass
    try:
        names.update(info[4][0] for info in socket.getaddrinfo(hostname, None, socket.AF_INET))
    except OSError:
        pass
    return names


def network_names(names):
    """The names other devices can use, addresses first: they work without name resolution."""
    return sorted(names - LOOPBACK_NAMES, key=lambda name: (not re.fullmatch(r'[0-9.]+', name),
                                                            name.startswith('127.'), name))


def make_handler(robot, allowed_hosts=LOOPBACK_NAMES, auto=None, planner=None, settings=None, language_preference=None,
                 access=None):
    allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
    planner = planner if planner is not None else SequencePlanner()
    robot.stop_callback = planner.cancel
    settings = settings if settings is not None else ConnectionSettings()
    language_preference = language_preference if language_preference is not None else i18n.LanguagePreference()

    def language_view():
        return {'language': i18n.language(), 'supported': [{'code': code, 'name': name} for code, name in i18n.SUPPORTED]}

    def memory_view(view=None):
        return {**(robot.memory_view() if view is None else view), 'rythme': robot.status().get('vie')}

    def voice_view(status):
        """Enrich the local voice status with dated, sayable vocabulary."""
        if status is None or not hasattr(robot, 'vocabulary'):
            return status
        from .memory import MemoryClosed
        with robot.lock:
            words = tuple(robot.vocabulary.words)
            memory = robot.memoire
            dates = {}
            if memory.is_open:
                try:
                    for subject in {'voix', *(w.person_id for w in words if w.person_id)}:
                        for fact in memory.facts(subject):
                            if fact['predicat'].startswith('vocabulaire_vocal:'):
                                value = fact['valeur']
                                if not isinstance(value, dict):
                                    continue
                                category = 'name' if subject != 'voix' else value.get('category', 'word')
                                text = subject.removeprefix('personne:') if subject != 'voix' else value.get('text')
                                dates[(subject, category, text)] = fact['cree_a']
                except MemoryClosed:
                    pass
            return {**status, 'mots': [{'texte': w.text,
                    'depuis': dates.get((w.person_id or 'voix', w.category, w.text)),
                    'premiere_parole': w.first_use} for w in words if w.sayable]}

    def status_view():
        status = robot.status()
        status['voix'] = voice_view(status.get('voix'))
        status['auto_connect'] = auto.snapshot() if auto else {'enabled': False}
        status['llm'] = {'running': planner.running}
        status['language'] = i18n.language()
        return status

    def live_status_view():
        # Light status for the WebSocket push: see docs/specs/realtime-channel.md. GET /api/status stays complete.
        status = status_view()
        for key in LIVE_STATUS_DROPPED:
            status.pop(key, None)
        if isinstance(status.get('events'), list):
            status['events'] = status['events'][-LIVE_STATUS_EVENTS:]
        return status

    def camera_frame():
        with robot.lock:
            robot.camera_viewed_at = time.monotonic()
            return robot.image

    def live_drive(left, right):
        robot.command('drive', {'left': left, 'right': right})

    def live_stop():
        # Same two steps as POST /api/command/stop.
        planner.cancel()
        robot.command('stop', {}, _stop_source='interface_live')

    live_slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
    live_channels = set()
    live_channels_lock = threading.Lock()
    live_closing = threading.Event()

    def close_live():
        """Close every live channel with 1001 (going away) and refuse new ones; called before the server closes."""
        live_closing.set()
        for channel in open_channels():
            channel.shutdown(1001, 'server stopping')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, code, data, content_type='application/json', headers=None):
            if isinstance(data, (dict, list)):
                data = json.dumps(data, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            try:
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if not self.valid_host():
                return self.reply(403, {'error': _('Host refused.')})
            url = urlparse(self.path)
            path = url.path
            offered = offered_key(url.query) if access and not path.startswith('/api/') else None
            if offered is not None and access.matches(offered):
                port = self.server.server_address[1]
                # Redirect so that the key does not stay in the address bar or the history.
                return self.reply(303, b'', 'text/plain', {'Location': '/', 'Set-Cookie': access.cookie(port)})
            if path not in PUBLIC_PATHS and not self.admitted():
                if path.startswith('/api/'):
                    return self.reply(401, {'error': _('Access key required.')})
                return self.reply(401, locked_page(offered is not None), 'text/html; charset=utf-8')
            if path == '/api/access':
                # Only the computer itself may show the key.
                links = []
                if access and is_this_computer(self.client_address[0]):
                    port = self.server.server_address[1]
                    links = [access.link(name, port) for name in network_names(allowed_hosts)
                             if not name.startswith('127.')]
                self.reply(200, {'links': links})
            elif path == '/api/status':
                self.reply(200, status_view())
            elif path == '/api/live':
                self.live()
            elif path == '/api/language':
                self.reply(200, language_view())
            elif path.startswith('/api/locale/'):
                try:
                    self.reply(200, i18n.ui_catalog(path.rsplit('/', 1)[-1]))
                except ValueError:
                    self.reply(404, {'error': i18n._('Unsupported language.')})
            elif path == '/api/meeting':
                self.reply(200, robot.status().get('rencontre', {}))
            elif path == '/api/diagnostics':
                self.reply(200, robot.diagnostics())
            elif path == '/api/llm':
                self.reply(200, planner.snapshot())
            elif path == '/api/settings':
                self.reply(200, settings.snapshot())
            elif path == '/api/memory':
                self.reply(200, memory_view())
            elif path == '/api/settings/wifi/networks':
                self.reply(200, settings.wifi_networks())
            elif path == '/api/resources':
                try:
                    self.reply(200, resource_install.status(robot.media))
                except OSError:
                    self.reply(500, {'error': _('Could not update resources. Check disk space and permissions.')})
            elif path == '/api/voices':
                self.reply(200, robot.media.voice_settings())
            elif path == '/api/catalog':
                try:
                    self.reply(200, {'voices': robot.media.voices(), 'animations': robot.media.animation_catalog(),
                                     'speech_available': robot.media.speech_available()})
                except Exception as exc:
                    self.reply(500, {'error': str(exc)})
            elif path in ('/api/cube-symbol/1.png', '/api/cube-symbol/2.png', '/api/cube-symbol/3.png'):
                try:
                    self.reply(200, robot.media.cube_symbol(int(path[-5])), 'image/png')
                except ValueError as exc:
                    self.reply(404, {'error': str(exc)})
            elif path == '/api/studio/creations' or path.startswith('/api/studio/creations/'):
                try:
                    if path == '/api/studio/creations':
                        self.reply(200, robot.media.studio_creations.list())
                    else:
                        ident = path.removeprefix('/api/studio/creations/').removesuffix('.json')
                        document = robot.media.studio_creations.get(ident)
                        self.reply(200, json.dumps(document, ensure_ascii=False).encode('utf-8'),
                                   'application/json', headers={'Content-Disposition': 'attachment; filename="creation-' + ident + '.json"'})
                except ValueError as exc:
                    self.reply(400, {'error': str(exc)})
            elif path == '/api/creations':
                try:
                    self.reply(200, robot.media.creations.list())
                except Exception as exc:
                    self.reply(500, {'error': str(exc)})
            elif path.startswith('/api/creations/'):
                self.download_creation(path)
            elif path == '/api/camera':
                with robot.lock:
                    image = robot.image
                    robot.camera_viewed_at = time.monotonic()
                self.reply(200 if image else 404, image or b'', 'image/jpeg')
            elif path == '/manifest.webmanifest':
                self.reply(200, json.dumps(web_manifest(), ensure_ascii=False).encode(), 'application/manifest+json')
            elif path in ('/cubes', '/jeux'):
                self.reply(302, b'', headers={'Location': '/#jeux'})
            elif path in STATIC_FILES:
                name = 'index.html' if path in ('/', '/settings') else path[1:]
                try:
                    data = (STATIC / name).read_bytes()
                except FileNotFoundError:     # the review bundle ships without the app icons
                    return self.reply(404, {'error': _('Not found.')})
                kind = 'font/woff2' if name.endswith('.woff2') else mimetypes.guess_type(name)[0]
                self.reply(200, data, kind or 'application/octet-stream')
            else:
                self.reply(404, {'error': _('Not found.')})

        def live(self):
            """Upgrade to the realtime channel. Host and access key were checked by do_GET; the Origin is checked here.

            A browser always names the page's origin in a WebSocket handshake and cookies do not protect it
            (the console has none on this computer), so a page of another origin is refused. A client that
            sends no Origin is not a browser page and has passed the same access check as the HTTP API.
            """
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host', '').lower():
                return self.reply(403, {'error': _('Origin refused.')})
            problem = handshake_problem(self.headers)
            if problem:
                return self.reply(problem[0], {'error': problem[1]})
            if not live_slots.acquire(blocking=False):
                return self.reply(503, {'error': _('Too many live connections.')})
            try:
                self.send_response(101)
                self.send_header('Upgrade', 'websocket')
                self.send_header('Connection', 'Upgrade')
                self.send_header('Sec-WebSocket-Accept', accept_key(self.headers['Sec-WebSocket-Key']))
                self.end_headers()
                self.close_connection = True
                channel = LiveChannel(self.connection, status_view=live_status_view, camera_frame=camera_frame,
                                      drive=live_drive, stop=live_stop)
                with live_channels_lock:
                    live_channels.add(channel)
                if live_closing.is_set():       # the server began stopping while this page was upgrading
                    channel.shutdown(1001, 'server stopping')
                try:
                    channel.run()
                finally:
                    with live_channels_lock:
                        live_channels.discard(channel)
            finally:
                live_slots.release()

        def download_creation(self, path):
            from .creations import NAME_RE, CreationError
            parts = path[len('/api/creations/'):].split('/')
            stem, _dot, fmt = parts[-1].rpartition('.')
            if len(parts) != 2 or parts[0] not in ('sound', 'animation') or NAME_RE.fullmatch(stem) is None \
                    or fmt not in ('bin', 'wav', 'json') or (parts[0] == 'sound' and fmt == 'bin'):
                return self.reply(400, {'error': _('Invalid export.')})
            media = robot.media
            document = media.creations.get(parts[0], stem)
            if document is None:
                return self.reply(404, {'error': _('Unknown creation.')})
            if fmt == 'json':
                return self.reply(200, document, headers={'Content-Disposition': f'attachment; filename="{stem}.json"'})
            try:
                data, filename, content_type = media.export_creation(parts[0], stem, fmt)
            except CreationError as exc:
                return self.reply(400, {'error': str(exc)})
            except (ValueError, OSError) as exc:
                return self.reply(500, {'error': str(exc) or _('Internal error.')})
            self.reply(200, data, content_type, {'Content-Disposition': f'attachment; filename="{filename}"'})

        def change_resources(self, upload=None, unverified=False):
            try:
                result = resource_install.change(robot, upload, unverified)
            except resource_install.Busy as exc:
                return self.reply(409, {'error': str(exc)})
            except resource_install.UploadTooLarge as exc:
                return self.reply(413, {'error': str(exc)})
            except ValueError as exc:
                return self.reply(400, {'error': str(exc)})
            except OSError:
                return self.reply(500, {'error': _('Could not update resources. Check disk space and permissions.')})
            self.reply(200, result)

        def do_POST(self):
            if not self.valid_host():
                return self.reply(403, {'error': _('Host refused.')})
            if not self.admitted():
                return self.reply(401, {'error': _('Access key required.')})
            origin = self.headers.get('Origin')
            host = self.headers.get('Host', '')
            url = urlparse(self.path)
            requires_origin = url.path in ('/api/resources/install', '/api/resources/remove')
            if (requires_origin or origin) and origin != 'http://' + host:
                return self.reply(403, {'error': _('Origin refused.')})
            if url.path == '/api/resources/install':
                if self.headers.get_content_type() != 'multipart/form-data':
                    return self.reply(415, {'error': _('Multipart upload required.')})
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    size = 0
                if size > resource_install.MAX_UPLOAD:
                    return self.reply(413, {'error': _('Resource upload too large.')})
                if size <= 0 or self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length')) != 1:
                    return self.reply(400, {'error': _('Invalid upload length.')})
                if hasattr(self.connection, 'settimeout'):
                    self.connection.settimeout(60)
                return self.change_resources((self.rfile, size, self.headers.get_boundary()),
                                             parse_qs(url.query).get('unverified') == ['1'])
            if self.headers.get_content_type() != 'application/json':
                return self.reply(415, {'error': _('JSON required.')})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                path = urlparse(self.path).path
                from .creations import MAX_DOCUMENT_BYTES
                creation_routes = ('/api/creations', '/api/creations/preview', '/api/creations/load',
                                   '/api/creations/save', '/api/creations/play', '/api/creations/sound')
                limit = MAX_DOCUMENT_BYTES if path in creation_routes else 16384 if path in ('/api/program/validate', '/api/command/program_start', '/api/command/navigate', '/api/llm', '/api/studio/run', '/api/studio/plan') else 4096
                if path in ('/api/studio/creations/save', '/api/studio/creations/import'):
                    # JSON strings can escape every byte of an imported file.
                    from .programs import MAX_DOCUMENT_BYTES as STUDIO_BYTES
                    limit = STUDIO_BYTES * 6 + 1024
                if size < 0 or size > limit:
                    raise ValueError(_('Request too large.'))
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError(_('JSON object required.'))
                if path == '/api/resources/remove':
                    return self.change_resources()
                if path == '/api/program/validate':
                    return self.reply(200, compile_program(data.get('program')).summary())
                elif path in ('/api/creations/preview', '/api/creations/load', '/api/creations/save', '/api/creations/play'):
                    action = 'creation_' + path.rsplit('/', 1)[-1]
                    result = robot.command(action, data)
                    if action == 'creation_preview':
                        import base64
                        from io import BytesIO
                        from .sequences import procedural_image
                        for frame in result['frames']:
                            stream = BytesIO()
                            procedural_image(parameters=frame['parameters']).save(stream, format='PNG')
                            frame['image'] = base64.b64encode(stream.getvalue()).decode('ascii')
                    return self.reply(200, result if result is not None else {'ok': True})
                elif path == '/api/creations/sound':
                    from io import BytesIO
                    import wave
                    from .animation_editor import parse_timeline
                    from .vocalizations import Personality, synthesize
                    timeline = parse_timeline({'version': 2, 'kind': 'animation', 'name': 'listen',
                        'duration_ms': 3000, 'tracks': {'sound': [{'at_ms': 0, 'voice': data}]}})
                    voice = dict(timeline.tracks['sound'][0].value['voice'])
                    pitch = voice.pop('pitch_hz')
                    clip = synthesize(personality=Personality(base_pitch=pitch), **voice)
                    stream = BytesIO()
                    with wave.open(stream, 'wb') as audio:
                        audio.setnchannels(1)
                        audio.setsampwidth(2)
                        audio.setframerate(clip.sample_rate)
                        audio.writeframes((clip.samples * .6).astype('<i2').tobytes())
                    return self.reply(200, stream.getvalue(), 'audio/wav')
                elif path == '/api/creations':
                    recipe = robot.media.parse_creation(data)
                    robot.media.creations.save(data)
                    return self.reply(200, {'saved': recipe.name})
                elif path == '/api/creations/delete':
                    return self.reply(200, {'deleted': robot.media.creations.delete(data.get('kind'), data.get('name'))})
                elif path == '/api/language':
                    language_preference.save(data.get('language'))
                    return self.reply(200, language_view())
                elif path == '/api/llm':
                    return self.reply(200, planner.configure(data))
                elif path == '/api/settings':
                    result = settings.save(data)
                    if auto:
                        auto.set_ip(settings.robot_ip)
                    return self.reply(200, result)
                elif path.startswith('/api/meeting/'):
                    operation = path.rsplit('/', 1)[-1]
                    if operation not in ('settings', 'interface', 'code', 'pair', 'seen'):
                        return self.reply(404, {'error': _('Unknown meeting command.')})
                    result = robot.command('rencontre_' + operation, data)
                    return self.reply(200, result)
                elif path == '/api/memory/erase':
                    return self.reply(200, memory_view(robot.memory_erase(data)))
                elif path == '/api/memory/sharing':
                    return self.reply(200, memory_view(robot.memory_share(data)))
                elif path == '/api/memory/holidays':
                    if type(data.get('enabled')) is not bool:
                        raise ValueError(_('Say whether holiday mode is on.'))
                    if data['enabled']:
                        robot.start_holidays()
                    else:
                        robot.stop_holidays()
                    return self.reply(200, memory_view())
                elif path == '/api/memory/praise':
                    return self.reply(200, {'renforcement': robot.praise()})
                elif path == '/api/memory/maintenance':
                    return self.reply(200, robot.declare_maintenance('nettoyage'))
                elif path == '/api/memory/name':
                    return self.reply(200, memory_view(robot.memory_name(data)))
                elif path == '/api/settings/wifi/connect':
                    if robot.status().get('phase') in ('connected', 'connecting', 'disconnecting'):
                        raise ValueError(_('Disconnect Cozmo before changing the Wi-Fi network.'))
                    resume = auto is not None and not auto.paused
                    if auto:
                        auto.user_disconnected()
                    try:
                        if robot.status().get('phase') in ('connected', 'connecting', 'disconnecting'):
                            raise ValueError(_('Disconnect Cozmo before changing the Wi-Fi network.'))
                        result = settings.connect_wifi(on_finish=auto.user_connected if resume else None)
                    except Exception:
                        if resume:
                            auto.user_connected()
                        raise
                    return self.reply(200, result)
                elif path == '/api/voices/select':
                    robot.select_voice(data.get('voice'))
                    return self.reply(200, {'voice': robot.voice_variant})
                elif path == '/api/voices/delete':
                    robot.delete_voice(data.get('voice'))
                    return self.reply(200, {'voice': robot.voice_variant})
                elif path == '/api/voices/install':
                    robot.media.speech.downloads.start(data.get('voice'))
                    return self.reply(200, {'started': data.get('voice')})
                elif path == '/api/studio/asset':
                    from .sequence_catalog import CATALOG
                    from .sequences import ANIMATIONS, SOUNDS
                    from .animation_editor import parse_timeline
                    name = data.get('name')
                    kind = data.get('op', 'face')
                    if not isinstance(name, str) or kind not in ('face', 'sound') or name not in (SOUNDS if kind == 'sound' else ANIMATIONS):
                        raise ValueError(_('Unknown animation or sound.'))
                    source = CATALOG.sound(name) if kind == 'sound' else CATALOG.sequence(name)
                    tracks = {'face': [], 'head': [], 'lift': [], 'lights': [], 'sound': []}
                    if kind == 'sound':
                        tracks['sound'] = [{'at_ms': 0, 'ease': 'step', 'sound': name, 'volume': .6}]
                    else:
                        for key in source['tracks'].get('face', []):
                            params = key['params']
                            if source['face_renderer'] == 'rectangles':
                                params = {'height': max(.05, params.get('openness', 1)),
                                          'look': params.get('offset', 0) / 16}
                            tracks['face'].append({'at_ms': key['at_ms'], 'ease': 'linear', 'params': params})
                        for track, field in (('head', 'angle_deg'), ('lift', 'height_mm')):
                            tracks[track] = [{'at_ms': k['at_ms'], 'ease': 'linear', field: k[field]}
                                             for k in source['tracks'].get(track, [])]
                        tracks['lights'] = [{'at_ms': k['at_ms'], 'ease': 'step',
                                             'color': [0, min(255, k['level'] * 40), min(255, k['level'] * 40)]}
                                            for k in source['tracks'].get('lights', [])]
                        if source['tracks'].get('sound') and name in SOUNDS:
                            tracks['sound'] = [{'at_ms': 0, 'ease': 'step', 'sound': name, 'volume': .6}]
                    end = max((k['at_ms'] for keys in tracks.values() for k in keys), default=1000)
                    # Each copy gets its own free name, so saving never overwrites another creation.
                    base = ('copie_' + re.sub(r'[^a-z0-9_]+', '_', name.lower().split(':')[-1]).strip('_'))[:33] or 'copie'
                    copy_name, suffix = base, 1
                    while robot.media.creations.get('animation', copy_name) is not None:
                        suffix += 1
                        copy_name = base[:40 - len(str(suffix)) - 1] + '_' + str(suffix)
                    document = {'version': 2, 'kind': 'animation', 'name': copy_name,
                                'label': source['label'], 'duration_ms': min(30000, end + 1000), 'tracks': tracks}
                    return self.reply(200, parse_timeline(document, known_sound=lambda value: value in SOUNDS).to_document())
                elif path in ('/api/studio/creations/save', '/api/studio/creations/import'):
                    expected = 'json' if path.endswith('/import') else 'program'
                    if set(data) != {expected}:
                        raise ValueError(_('Invalid creation fields.'))
                    raw = data['json'] if expected == 'json' else json.dumps(data['program'], ensure_ascii=False)
                    return self.reply(200, robot.media.studio_creations.save(raw))
                elif path in ('/api/studio/creations/delete', '/api/studio/creations/play'):
                    if set(data) != {'id'}:
                        raise ValueError(_('Creation identifier required.'))
                    if path.endswith('/delete'):
                        return self.reply(200, {'deleted': robot.media.studio_creations.delete(data['id'])})
                    document = robot.media.studio_creations.get(data['id'])
                    robot.command('program_start', {'program': document})
                    return self.reply(200, {'ok': True})
                elif path == '/api/studio/plan':
                    return self.reply(200, planner.run(robot, data, launch=False))
                elif path == '/api/studio/run':
                    return self.reply(200, planner.run(robot, data))
                elif path == '/api/connect':
                    if settings.snapshot()['wifi']['state'] == 'connecting':
                        raise ValueError(_('Wait for the Wi-Fi connection to finish before connecting Cozmo.'))
                    if auto:
                        auto.connect(data.get('ip') or settings.robot_ip)
                    else:
                        robot.connect(data.get('ip') or settings.robot_ip)
                elif path == '/api/disconnect':
                    planner.cancel()
                    if auto:
                        auto.disconnect()
                    else:
                        robot.disconnect()
                elif path in ('/api/cubes/color', '/api/games/start', '/api/games/stop',
                              '/api/games/ready', '/api/games/color'):
                    action = {'/api/cubes/color': 'cube_color', '/api/games/start': 'game_start',
                              '/api/games/stop': 'game_stop', '/api/games/ready': 'game_ready',
                              '/api/games/color': 'game_color'}[path]
                    if action == 'game_stop':
                        planner.cancel()
                    robot.command(action, data)
                elif path.startswith('/api/hands/'):
                    action = path.rsplit('/', 1)[-1]
                    if action not in ('gesture_enroll_start', 'gesture_enroll_sample', 'gesture_enroll_finish',
                                      'gesture_delete', 'sign_enroll_start', 'sign_enroll_sample',
                                      'sign_enroll_finish', 'sign_delete', 'sign_confirm',
                                      'colour_learn', 'colour_delete'):
                        return self.reply(404, {'error': _('Unknown hands command.')})
                    robot.command(action, data)
                elif path == '/api/command/called_by_name':
                    robot.command('called_by_name', {})
                elif path.startswith('/api/command/'):
                    if path.rsplit('/', 1)[-1] in ('stop', 'program_stop'):
                        planner.cancel()
                    result = robot.command(path.rsplit('/', 1)[-1], data)
                    # The moon tap needs the wording: already resting, already on the way…
                    if path == '/api/command/return_to_charger' and isinstance(result, dict) and result.get('message'):
                        return self.reply(200, {'ok': True, 'message': result['message']})
                else:
                    return self.reply(404, {'error': _('Not found.')})
                self.reply(200, {'ok': True})
            except (ValueError, TypeError, RecursionError, RobotError) as exc:
                self.reply(400, {'error': str(exc)})
            except Exception as exc:
                self.reply(500, {'error': str(exc) or _('Internal error.')})

        def admitted(self):
            """Without a key every client is admitted; with one, this computer and the devices that know it."""
            return (access is None or is_this_computer(self.client_address[0])
                    or access.in_cookies(self.headers.get('Cookie'), self.server.server_address[1]))

        def valid_host(self):
            port = str(self.server.server_address[1])
            header = self.headers.get('Host', '')
            return host_port(header) == port and host_name(header) in allowed_hosts
    def open_channels():
        with live_channels_lock:
            return list(live_channels)

    Handler.close_live = staticmethod(close_live)
    Handler.open_channels = staticmethod(open_channels)
    return Handler


def interrupt_on_signals():
    """Make SIGINT and SIGTERM raise KeyboardInterrupt, so that the console puts the robot to sleep and closes.

    Python leaves SIGINT ignored in a process started in the background by a shell, and does not handle SIGTERM.
    Further signals are ignored while the console closes.
    """
    def interrupt(*_):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)


def main():
    parser = argparse.ArgumentParser(description='Local Cozmo control console')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--host', default='127.0.0.1',
                        help='Listening address. 0.0.0.0 opens the console to the local network; other devices then need '
                             'the access key.')
    parser.add_argument('--no-access-key', action='store_true',
                        help='With --host, ask no key: anyone on the network can then drive the robot, see its camera, '
                             'read and erase its memory, and change settings and API keys.')
    parser.add_argument('--auto-connect', action='store_true',
                        help='Connect to the robot as soon as it answers on its network, and after a lost link. '
                             '"Disconnect" suspends this behaviour until the next manual connection.')
    parser.add_argument('--robot-ip', help='Robot address (takes precedence over the address saved in Settings).')
    parser.add_argument('--no-companion-wheels', action='store_true',
                        default=os.getenv('COZMONAUTE_NO_COMPANION_WHEELS') == '1',
                        help='Disable Companion wheels and exploration while keeping manual driving available. '
                             'Same as COZMONAUTE_NO_COMPANION_WHEELS=1.')
    parser.add_argument('--companion', action='store_true',
                        help='Legacy option, ignored: the companion always starts automatically.')
    parser.add_argument('--allow-host', action='append', default=[], metavar='NOM',
                        help='Additional name or address accepted in the Host header (repeatable).')
    parser.add_argument('--resources', nargs='?', const=str(Path(__file__).resolve().parents[1] / 'resources'),
                        metavar='DOSSIER',
                        help='Local catalog of original animations and sounds (the resources/ folder of the project by default). '
                             'Same as COZMO_RESOURCES; waking and sleeping then use the original animations.')
    args = parser.parse_args()
    if args.resources:
        os.environ['COZMO_RESOURCES'] = args.resources
    # Before importing PyCozmo or creating the session: a refused launch never touches the robot.
    try:
        lock = InstanceLock({'pid': os.getpid(), 'host': args.host, 'port': args.port})
    except InstanceAlreadyRunning as exc:
        host = exc.owner.get('host')
        host = '127.0.0.1' if host in (None, '', '0.0.0.0', '::') else host
        where = f" at {host}:{exc.owner['port']}" if exc.owner.get('port') else ''
        pid = f" (pid {exc.owner['pid']})" if exc.owner.get('pid') else ''
        print(f'Another Cozmonaute console is already running{where}{pid}. Stop it first.', file=sys.stderr)
        raise SystemExit(2) from None
    robot = server = auto = handler = None
    try:
        # Initialize PyCozmo before concurrent HTTP requests can import different
        # parts of its circular module graph at the same time.
        import pycozmo  # noqa: F401
        if not os.environ.get('COZMO_RESOURCES'):
            # Once, under the instance lock: Settings installations now live in PyCozmo's resource directory.
            resource_install.migrate()
        from .memory import Memoire, default_root
        from .progress import LocalProgress, default_path
        from .paths import app_cache_path
        RobotSession.CARRIED_HOME_FILE = str(app_cache_path('carried-home.json', historical_first=True))
        robot = RobotSession(progress=LocalProgress(default_path()), memoire=Memoire(default_root()),
                             companion_wheels=not args.no_companion_wheels)
        loopback = args.host in LOOPBACK_NAMES or args.host.startswith('127.')
        allowed = (LOOPBACK_NAMES if loopback else local_names(args.host)) | {h.lower() for h in args.allow_host}
        access = None if loopback or args.no_access_key else AccessKey()
        settings = ConnectionSettings(robot_ip=args.robot_ip)
        language_preference = i18n.LanguagePreference()
        i18n.set_language(language_preference.load())
        if args.auto_connect:
            from .autoconnect import AutoConnector
            auto = AutoConnector(robot, settings.robot_ip)
        handler = make_handler(robot, allowed, auto, settings=settings, language_preference=language_preference,
                               access=access)
        server = ThreadingHTTPServer((args.host, args.port), handler)
        port = server.server_address[1]    # the real port when --port 0 asked for any
        lock.write_info({'pid': os.getpid(), 'host': args.host, 'port': port})
        if auto:
            auto.start()    # only once the port is ours: a failed launch never starts connecting
        print(f'Console: http://127.0.0.1:{port}', flush=True)
        if access:
            print('Other devices open this link once (also in Settings, Information):', flush=True)
            for name in network_names(allowed):
                if not name.startswith('127.'):
                    print(f'          {access.link(name, port)}', flush=True)
        elif not loopback:
            for name in network_names(allowed):
                print(f'          http://{name}:{port}', flush=True)
            print('Warning: the console is open to the network, without authentication. Anyone on the network can '
                  'drive the robot, see its camera, read and erase its memory, and change settings and API keys.',
                  flush=True)
        interrupt_on_signals()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        # Also reached when startup fails (e.g. the port is taken): nothing half-started is left running.
        # The lock goes last, so the robot is free before another console may start.
        for stop in (auto and auto.stop, handler and handler.close_live, server and server.server_close,
                     robot and robot.close, lock.close):
            if stop:
                try:
                    stop()
                except Exception:
                    traceback.print_exc()


if __name__ == '__main__':
    main()
