import argparse
import html
import json
import mimetypes
import re
import signal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .robot import RobotError, RobotSession
from .programs import compile_program
from .llm import SequencePlanner
from .settings import ConnectionSettings

STATIC = Path(__file__).parent / 'static'
STATIC_FILES = ('/', '/settings', '/app.js', '/settings.js', '/voices.js', '/memory.js', '/bench.js', '/studio.js', '/media.js', '/brand.js', '/style.css', '/console-mark.svg',
                '/fonts/nunito.woff2', '/fonts/inter.woff2', '/icons/icon-192.png', '/icons/icon-512.png',
                '/icons/maskable-512.png', '/icons/apple-touch-icon.png')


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
    return {'name': f'{name} · {tagline}' if tagline else name, 'short_name': name, 'lang': 'fr',
            'start_url': '/', 'scope': '/', 'display': 'standalone',
            'background_color': '#f7f5f0', 'theme_color': '#0f1419', 'icons': icons}
LOOPBACK_NAMES = frozenset({'127.0.0.1', 'localhost'})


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


def make_handler(robot, allowed_hosts=LOOPBACK_NAMES, auto=None, planner=None, settings=None):
    allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
    planner = planner if planner is not None else SequencePlanner()
    settings = settings if settings is not None else ConnectionSettings()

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
            self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            try:
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if not self.valid_host():
                return self.reply(403, {'error': 'Hôte refusé.'})
            path = urlparse(self.path).path
            if path == '/api/status':
                status = robot.status()
                status['auto_connect'] = auto.snapshot() if auto else {'enabled': False}
                status['llm'] = {'running': planner.running}
                self.reply(200, status)
            elif path == '/api/diagnostics':
                self.reply(200, robot.diagnostics())
            elif path == '/api/llm':
                self.reply(200, planner.snapshot())
            elif path == '/api/settings':
                self.reply(200, settings.snapshot())
            elif path == '/api/memory':
                self.reply(200, robot.memory_view())
            elif path == '/api/cube-bench':
                self.reply(200, robot.bench_view())
            elif path == '/api/cube-bench/export':
                try:
                    document, filename = robot.bench_export()
                except RobotError as exc:
                    return self.reply(500, {'error': str(exc)})
                self.reply(200, json.dumps(document, ensure_ascii=False, allow_nan=False).encode(),
                           'application/json', {'Content-Disposition': f'attachment; filename="{filename}"'})
            elif path == '/api/settings/wifi/networks':
                self.reply(200, settings.wifi_networks())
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
                self.reply(200 if image else 404, image or b'', 'image/jpeg')
            elif path == '/manifest.webmanifest':
                self.reply(200, json.dumps(web_manifest(), ensure_ascii=False).encode(), 'application/manifest+json')
            elif path in STATIC_FILES:
                name = 'index.html' if path in ('/', '/settings') else path[1:]
                try:
                    data = (STATIC / name).read_bytes()
                except FileNotFoundError:     # the review bundle ships without the app icons
                    return self.reply(404, {'error': 'Introuvable.'})
                kind = 'font/woff2' if name.endswith('.woff2') else mimetypes.guess_type(name)[0]
                self.reply(200, data, kind or 'application/octet-stream')
            else:
                self.reply(404, {'error': 'Introuvable.'})

        def download_creation(self, path):
            from .creations import NAME_RE, CreationError
            parts = path[len('/api/creations/'):].split('/')
            stem, _, fmt = parts[-1].rpartition('.')
            if len(parts) != 2 or parts[0] not in ('sound', 'animation') or NAME_RE.fullmatch(stem) is None \
                    or fmt not in ('bin', 'wav') or (parts[0] == 'sound' and fmt == 'bin'):
                return self.reply(400, {'error': 'Export invalide.'})
            media = robot.media
            if media.creations.get(parts[0], stem) is None:
                return self.reply(404, {'error': 'Création inconnue.'})
            try:
                data, filename, content_type = media.export_creation(parts[0], stem, fmt)
            except CreationError as exc:
                return self.reply(400, {'error': str(exc)})
            except (ValueError, OSError) as exc:
                return self.reply(500, {'error': str(exc) or 'Erreur interne.'})
            self.reply(200, data, content_type, {'Content-Disposition': f'attachment; filename="{filename}"'})

        def do_POST(self):
            if not self.valid_host():
                return self.reply(403, {'error': 'Hôte refusé.'})
            origin = self.headers.get('Origin')
            host = self.headers.get('Host', '')
            if origin and origin != 'http://' + host:
                return self.reply(403, {'error': 'Origine refusée.'})
            if self.headers.get_content_type() != 'application/json':
                return self.reply(415, {'error': 'JSON requis.'})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                path = urlparse(self.path).path
                limit = 16384 if path in ('/api/program/validate', '/api/command/program_start', '/api/command/navigate', '/api/llm', '/api/studio/run') else 65536 if path == '/api/creations' else 4096
                if size < 0 or size > limit:
                    raise ValueError('Requête trop volumineuse.')
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError('Objet JSON requis.')
                if path == '/api/program/validate':
                    return self.reply(200, compile_program(data.get('program')).summary())
                elif path == '/api/creations':
                    recipe = robot.media.parse_creation(data)
                    robot.media.creations.save(data)
                    return self.reply(200, {'saved': recipe.name})
                elif path == '/api/creations/delete':
                    return self.reply(200, {'deleted': robot.media.creations.delete(data.get('kind'), data.get('name'))})
                elif path == '/api/llm':
                    return self.reply(200, planner.configure(data))
                elif path == '/api/settings':
                    result = settings.save(data)
                    if auto:
                        auto.set_ip(settings.robot_ip)
                    return self.reply(200, result)
                elif path == '/api/cube-bench/start':
                    return self.reply(200, robot.bench_start(data))
                elif path == '/api/cube-bench/stop':
                    return self.reply(200, robot.bench_stop())
                elif path == '/api/cube-bench/reject':
                    return self.reply(200, robot.bench_reject())
                elif path == '/api/cube-bench/new':
                    return self.reply(200, robot.bench_new_session())
                elif path == '/api/memory/erase':
                    return self.reply(200, robot.memory_erase(data))
                elif path == '/api/memory/sharing':
                    return self.reply(200, robot.memory_share(data))
                elif path == '/api/memory/name':
                    return self.reply(200, robot.memory_name(data))
                elif path == '/api/settings/wifi/connect':
                    if robot.status().get('phase') in ('connected', 'connecting', 'disconnecting'):
                        raise ValueError('Déconnecte Cozmo avant de changer de réseau Wi-Fi.')
                    resume = auto is not None and not auto.paused
                    if auto:
                        auto.user_disconnected()
                    try:
                        if robot.status().get('phase') in ('connected', 'connecting', 'disconnecting'):
                            raise ValueError('Déconnecte Cozmo avant de changer de réseau Wi-Fi.')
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
                elif path == '/api/studio/run':
                    return self.reply(200, planner.run(robot, data))
                elif path == '/api/connect':
                    if settings.snapshot()['wifi']['state'] == 'connecting':
                        raise ValueError('Attends la fin de la connexion Wi-Fi avant de connecter Cozmo.')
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
                elif path.startswith('/api/command/'):
                    if path.rsplit('/', 1)[-1] in ('stop', 'program_stop'):
                        planner.cancel()
                    robot.command(path.rsplit('/', 1)[-1], data)
                else:
                    return self.reply(404, {'error': 'Introuvable.'})
                self.reply(200, {'ok': True})
            except (ValueError, TypeError, RecursionError, RobotError) as exc:
                self.reply(400, {'error': str(exc)})
            except Exception as exc:
                self.reply(500, {'error': str(exc) or 'Erreur interne.'})

        def valid_host(self):
            port = str(self.server.server_address[1])
            header = self.headers.get('Host', '')
            return host_port(header) == port and host_name(header) in allowed_hosts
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
    parser = argparse.ArgumentParser(description='Console locale de contrôle Cozmo')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--host', default='127.0.0.1',
                        help='Adresse d’écoute. 0.0.0.0 ouvre la console au réseau local, sans authentification : '
                             'toute personne du réseau peut alors piloter le robot.')
    parser.add_argument('--auto-connect', action='store_true',
                        help='Se connecter au robot dès qu’il répond sur son réseau, et après une perte de liaison. '
                             '« Déconnecter » suspend ce comportement jusqu’à la prochaine connexion manuelle.')
    parser.add_argument('--robot-ip', help='Adresse du robot (prioritaire sur l’adresse enregistrée dans Réglages).')
    parser.add_argument('--companion', action='store_true',
                        help='Activer le mode compagnon dès que le robot est connecté et réveillé.')
    parser.add_argument('--allow-host', action='append', default=[], metavar='NOM',
                        help='Nom ou adresse supplémentaire accepté dans l’en-tête Host (répétable).')
    parser.add_argument('--resources', nargs='?', const=str(Path(__file__).resolve().parents[1] / 'resources'),
                        metavar='DOSSIER',
                        help='Catalogue local d’animations et sons d’origine (par défaut le dossier resources/ du projet). '
                             'Équivaut à COZMO_RESOURCES ; réveil et sommeil utilisent alors les animations d’origine.')
    args = parser.parse_args()
    if args.resources:
        import os
        os.environ['COZMO_RESOURCES'] = args.resources
    # Initialize PyCozmo before concurrent HTTP requests can import different
    # parts of its circular module graph at the same time.
    import pycozmo  # noqa: F401
    from .memoire import Memoire, default_root
    from .progress import LocalProgress, default_path
    import os
    RobotSession.CARRIED_HOME_FILE = os.path.join(os.path.expanduser('~'), '.cache', 'cozmo-console',
                                                  'carried-home.json')
    robot = RobotSession(progress=LocalProgress(default_path()), memoire=Memoire(default_root()))
    robot.companion_wanted = args.companion
    loopback = args.host in LOOPBACK_NAMES or args.host.startswith('127.')
    allowed = (LOOPBACK_NAMES if loopback else local_names(args.host)) | {h.lower() for h in args.allow_host}
    auto = None
    settings = ConnectionSettings(robot_ip=args.robot_ip)
    if args.auto_connect:
        from .autoconnect import AutoConnector
        auto = AutoConnector(robot, settings.robot_ip)
        auto.start()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(robot, allowed, auto, settings=settings))
    print(f'Console : http://127.0.0.1:{args.port}', flush=True)
    if not loopback:
        for name in sorted(allowed - LOOPBACK_NAMES):
            print(f'          http://{name}:{args.port}', flush=True)
        print('Attention : console ouverte au réseau, sans authentification.', flush=True)
    try:
        interrupt_on_signals()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if auto:
            auto.stop()
        server.server_close()
        robot.close()


if __name__ == '__main__':
    main()
