"""Persistent robot connection settings and explicit NetworkManager activation."""
import getpass
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import uuid


class ConnectionSettings:
    def __init__(self, path=None, robot_ip=None):
        root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
        self.path = Path(path) if path is not None else root / 'cozmonaute/connection.json'
        self.lock = threading.RLock()
        self.config = {'robot_ip': '172.31.1.1', 'wifi_ssid': '', 'wifi_password': ''}
        self.storage_error = None
        self.wifi_state, self.wifi_message = 'idle', ''
        self.worker = None
        try:
            self.config = self.validate({**self.config, **json.loads(self.path.read_text())})
        except FileNotFoundError:
            pass
        except (ValueError, TypeError, OSError):
            self.storage_error = 'Réglages de connexion illisibles. Enregistre de nouveau les paramètres.'
        if robot_ip is not None:
            self.config = self.validate({**self.config, 'robot_ip': robot_ip})

    @staticmethod
    def validate(data):
        config = {key: data.get(key, '') for key in ('robot_ip', 'wifi_ssid', 'wifi_password')}
        if any(not isinstance(value, str) for value in config.values()):
            raise ValueError('Les paramètres de connexion doivent être du texte.')
        config['robot_ip'] = config['robot_ip'].strip()
        try:
            ipaddress.IPv4Address(config['robot_ip'])
        except ValueError as exc:
            raise ValueError('Adresse du robot : indique une adresse IPv4, par exemple 172.31.1.1.') from exc
        if len(config['wifi_ssid'].encode('utf-8')) > 32 or any(ord(c) < 32 or ord(c) == 127 for c in config['wifi_ssid']):
            raise ValueError('Nom du réseau Wi-Fi : 32 octets au maximum, sans caractère de contrôle.')
        password = config['wifi_password']
        if password and (not (8 <= len(password) <= 63 or re.fullmatch('[0-9a-fA-F]{64}', password))
                         or any(ord(c) < 32 or ord(c) > 126 for c in password)):
            raise ValueError('Mot de passe Wi-Fi : 8 à 63 caractères ASCII, ou 64 chiffres hexadécimaux.')
        return config

    @property
    def robot_ip(self):
        with self.lock:
            return self.config['robot_ip']

    def snapshot(self):
        with self.lock:
            return {'robot_ip': self.config['robot_ip'], 'wifi_ssid': self.config['wifi_ssid'],
                    'has_wifi_password': bool(self.config['wifi_password']), 'error': self.storage_error,
                    'wifi': {'available': bool(shutil.which('nmcli')), 'state': self.wifi_state,
                             'message': self.wifi_message}}

    def save(self, data):
        with self.lock:
            if self.wifi_state == 'connecting':
                raise ValueError('Attends la fin de la connexion Wi-Fi avant de modifier les réglages.')
            updated = self.validate({**self.config, **{k: v for k, v in data.items() if k in self.config}})
            if updated['wifi_ssid'] != self.config['wifi_ssid'] and 'wifi_password' not in data:
                updated['wifi_password'] = ''  # Never reuse another network's secret implicitly.
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix='.connection-')
            try:
                with os.fdopen(fd, 'w') as stream:
                    json.dump(updated, stream)
                os.replace(temporary, self.path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            self.config = updated
            self.storage_error = None
            self.wifi_state, self.wifi_message = 'idle', ''
            return self.snapshot()

    def wifi_networks(self):
        executable = shutil.which('nmcli')
        if not executable:
            return {'available': False, 'networks': [], 'error': 'Détection Wi-Fi indisponible : NetworkManager (nmcli) est absent.'}
        try:
            # Read NetworkManager's cached access points; do not scan or change the active link.
            result = subprocess.run([executable, '--terse', '--escape', 'no', '--fields', 'ACTIVE,SIGNAL,SSID',
                                     'device', 'wifi', 'list', '--rescan', 'no'],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                    env={**os.environ, 'LC_ALL': 'C'}, timeout=8, check=False)
            if result.returncode:
                raise ValueError('NetworkManager indisponible.')
        except (OSError, subprocess.SubprocessError, ValueError):
            return {'available': True, 'networks': [], 'error': 'Impossible de lire les réseaux Wi-Fi. Vérifie NetworkManager puis actualise la liste.'}
        networks = {}
        for line in result.stdout.splitlines():
            parts = line.split(':', 2)  # SSID is last and may contain colons or backslashes.
            if len(parts) != 3:
                continue
            active, signal_strength, ssid = parts
            if not ssid.lower().startswith('cozmo_') or len(ssid.encode('utf-8')) > 32 or any(ord(c) < 32 or ord(c) == 127 for c in ssid):
                continue
            try:
                strength = max(0, min(100, int(signal_strength)))
            except ValueError:
                continue
            previous = networks.get(ssid, {})
            networks[ssid] = {'ssid': ssid, 'active': active == 'yes' or previous.get('active', False),
                              'signal': max(strength, previous.get('signal', 0))}
        return {'available': True, 'networks': sorted(networks.values(), key=lambda n: (not n['active'], -n['signal'], n['ssid'])),
                'error': None}

    @staticmethod
    def _nmcli(executable, *args, check=True):
        try:
            result = subprocess.run([executable, '--wait', '30', *args], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=35, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError('NetworkManager ne répond pas. Vérifie le service réseau sur cet ordinateur.') from exc
        if check and result.returncode:
            raise ValueError('Connexion Wi-Fi impossible. Vérifie le nom du réseau, le mot de passe et les autorisations NetworkManager de ce compte.')
        return result.returncode

    def connect_wifi(self, on_finish=None):
        with self.lock:
            if self.wifi_state == 'connecting':
                raise ValueError('Une connexion Wi-Fi est déjà en cours.')
            executable = shutil.which('nmcli')
            if not executable:
                raise ValueError('La connexion Wi-Fi depuis cette page nécessite NetworkManager (nmcli) sur cet ordinateur.')
            config = self.config.copy()
            if not config['wifi_ssid'] or not config['wifi_password']:
                raise ValueError('Enregistre le nom du réseau et son mot de passe avant de te connecter.')
            self.wifi_state, self.wifi_message = 'connecting', 'Connexion au Wi-Fi du robot…'
            self.worker = threading.Thread(target=self._connect_worker, args=(executable, config, on_finish), daemon=True)
            try:
                self.worker.start()
            except Exception:
                self.wifi_state, self.wifi_message = 'error', 'La connexion Wi-Fi n’a pas pu démarrer.'
                raise
            return self.snapshot()

    def _connect_worker(self, executable, config, on_finish):
        try:
            # Touch only our own profile, never an existing user-managed connection.
            ident = str(uuid.uuid5(uuid.NAMESPACE_URL, f'cozmonaute:{os.getuid()}:{config["wifi_ssid"]}'))
            exists = self._nmcli(executable, 'connection', 'show', 'uuid', ident, check=False) == 0
            properties = ['connection.autoconnect', 'no', '802-11-wireless.mtu', '1500',
                          '802-11-wireless-security.key-mgmt', 'wpa-psk',
                          '802-11-wireless-security.psk-flags', '2']
            if exists:
                self._nmcli(executable, 'connection', 'modify', 'uuid', ident, *properties)
            else:
                self._nmcli(executable, 'connection', 'add', 'type', 'wifi', 'ifname', '*',
                            'con-name', 'Cozmonaute · ' + config['wifi_ssid'], 'ssid', config['wifi_ssid'],
                            'connection.uuid', ident, 'connection.permissions', 'user:' + getpass.getuser(), *properties)
            # nmcli supports a secret file: the password never appears in process arguments.
            with tempfile.NamedTemporaryFile(mode='w', prefix='cozmonaute-wifi-', encoding='utf-8') as secret:
                secret.write('802-11-wireless-security.psk:' + config['wifi_password'] + '\n')
                secret.flush()
                self._nmcli(executable, 'connection', 'up', 'uuid', ident, 'passwd-file', secret.name)
            with self.lock:
                self.wifi_state, self.wifi_message = 'connected', 'Connexion Wi-Fi établie. Tu peux connecter Cozmo.'
        except Exception as exc:
            with self.lock:
                self.wifi_state = 'error'
                self.wifi_message = str(exc) if isinstance(exc, ValueError) else 'La connexion Wi-Fi a échoué. Réessaie depuis les réglages réseau de cet ordinateur.'
        finally:
            if on_finish:
                on_finish()
