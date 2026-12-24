"""Synthetic local packages and in-memory HTTP requests. No robot or Anki files."""
import errno
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from pycozmo import resources, util
from pycozmo.protocol_encoder import OutputAudio
from pycozmo.tools import resources as resource_tool
from cozmonaute import resource_install as installer
from cozmonaute.__main__ import make_handler
from cozmonaute.media import MediaLibrary
from support.original_media import build_catalog


def archive(entries):
    data = io.BytesIO()
    with ZipFile(data, 'w') as output:
        for name, content in entries:
            output.writestr(name, content)
    return data.getvalue()


def multipart(apk, obb):
    body = bytearray()
    for key, filename, payload in [('apk', 'app.apk', apk), ('obb', 'main.1204.com.anki.cozmo.obb', obb)]:
        body.extend(f'--test\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'
                    'Content-Type: application/octet-stream\r\n\r\n'.encode())
        body.extend(payload + b'\r\n')
    return bytes(body + b'--test--\r\n')


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=tmp.name, COZMO_RESOURCES='',
                                     PYCOZMO_DIR=str(self.home / 'pycozmo')))
        # Offline: no test reaches the network for the Wwise Vorbis codebooks.
        self.download = self.enterContext(patch.object(resource_tool, 'download_codebooks', return_value=False))
        # Synthetic archives are tiny; the real free-space preflight would
        # otherwise depend on the test machine's tmpfs size.
        self.enterContext(patch.object(installer.shutil, 'disk_usage',
                                       return_value=SimpleNamespace(free=1 << 40)))
        self.media = MediaLibrary(creations_root=self.home / 'mine')
        self.root = self.media.install_root
        self.robot = SimpleNamespace(media=self.media, client=SimpleNamespace())
        build_catalog(self.home)
        prefix = 'assets/cozmo_resources/'
        banks = self.home / 'obb/assets/cozmo_resources/sound/AudioAssets'
        audio = archive([('SoundbanksInfo.xml', b'<SoundBanksInfo><File Id="11" Language="SFX">'
                          b'<ShortName>Robot_VO__Hello.wav</ShortName><Path>SFX\\11.wem</Path>'
                          b'</File></SoundBanksInfo>'), ('SFX/11.wem', b'RIFF'),
                         ('Cozmo.bnk', (banks / 'Cozmo.bnk').read_bytes()), ('12.wem', (banks / '12.wem').read_bytes())])
        self.entries = [('assets/resources.txt', b'x' * 70000),
                        (prefix + 'config/cozmo_anim.fbs', b''),
                        (prefix + 'assets/animations/test.bin',
                         (self.home / 'obb' / prefix / 'assets/animations/test.bin').read_bytes()),
                        (prefix + 'sound/AudioAssets.zip', audio)]
        self.apk = archive([('AndroidManifest.xml', b'')])

    def upload(self, entries=None):
        data = multipart(self.apk, archive(self.entries if entries is None else entries))
        return io.BytesIO(data), len(data), 'test'

    def test_activation_restart_and_removal(self):
        self.media.animation_details()
        with self.assertRaises(ValueError):
            installer.change(self.robot, self.upload())
        self.assertFalse(self.root.exists())
        result = installer.change(self.robot, self.upload(), True)
        self.assertEqual(result['version'], '3.4.0')
        self.assertFalse(result['verified'])
        self.assertFalse(resources.verify(self.root))
        name = 'anim_energy_wakeup_01'
        self.assertTrue(self.media.animation_details()[name]['sound'])
        entry = next(item for item in self.media.animation_catalog() if item['id'] == name)
        self.assertFalse(entry['sound'])        # offline install: no Vorbis codebooks
        self.assertTrue(self.media.originals().has_sound_banks())
        # The installed sound banks are enough for PyCozmo to render the sound of the clips.
        sound = 'anim_gotosleep_getin_01'
        self.assertTrue(any(isinstance(p, OutputAudio) for ps in self.media.build_animation(sound).keyframes.values()
                            for p in ps))
        self.assertTrue(self.media.build_animation(name).keyframes)
        self.assertIn(name, self.robot.client._clip_metadata)
        self.assertTrue(self.media.originals().has(name))
        self.assertEqual(self.media.media['11'][0], 'Robot_VO__Hello.wav')
        self.assertEqual(self.media.media['11'][1].read_bytes(), b'RIFF')
        self.assertIn(name, MediaLibrary().animation_names())
        self.robot.client._clips[name] = object()
        installer.change(self.robot)
        self.assertFalse(self.robot.client._clips)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.media.external_enabled)
        self.assertIsNone(self.media.originals())
        self.assertFalse(self.media.media)
        self.assertFalse(self.robot.client._clip_metadata)
        self.assertNotIn(name, self.media.animation_details())

    def test_install_fetches_the_codebooks_once(self):
        def download(path):
            path.parent.mkdir(parents=True)
            path.write_bytes(b'codebooks')
            return True
        self.download.side_effect = download
        installer.change(self.robot, self.upload(), True)
        self.download.assert_called_once_with(util.get_wwise_codebooks_path())
        installer.change(self.robot, self.upload(), True)
        self.download.assert_called_once()

    def test_install_succeeds_offline_without_codebooks(self):
        result = installer.change(self.robot, self.upload(), True)
        self.assertTrue(result['installed'])
        self.download.assert_called_once()
        self.assertFalse(util.get_wwise_codebooks_path().exists())

    def test_reference_hashes_required_even_with_certificate(self):
        with patch.object(resources, '_apk_signer_sha256', return_value=resources.ANKI_SIGNER_SHA256):
            with self.assertRaisesRegex(ValueError, 'checksum'):
                installer.change(self.robot, self.upload())
        self.assertFalse(self.root.exists())

    def test_replacement_at_explicit_root_without_usable_audio(self):
        self.robot.media = MediaLibrary(self.home / 'chosen')
        installer.change(self.robot, self.upload(), True)
        old = self.robot.media.originals()
        audio = archive([('SoundbanksInfo.xml', b'<SoundBanksInfo/>')])
        entries = self.entries[:-1] + [(self.entries[-1][0], audio)]
        installer.change(self.robot, self.upload(entries), True)
        self.assertFalse(self.root.exists())
        self.assertTrue(installer.managed(self.home / 'chosen'))
        self.assertIsNot(self.robot.media.originals(), old)
        self.assertFalse(self.robot.media.media)
        self.assertIn('anim_energy_wakeup_01', self.robot.media.animation_names())

    def test_reject_bad_members_and_preserve_active_tree(self):
        installer.change(self.robot, self.upload(), True)
        old = self.media.originals()
        link = ZipInfo('assets/cozmo_resources/link')
        link.external_attr = 0o120777 << 16
        for entries in [self.entries[:-1], self.entries + [(link, b'outside')],
                        self.entries + [('assets/cozmo_resources/../../escape', b'x')]]:
            with self.assertRaises(ValueError):
                installer.change(self.robot, self.upload(entries), True)
            self.assertIs(old, self.media.originals())
            self.assertFalse(resources.verify(self.root))
        with patch.object(self.media, 'reload_resources', side_effect=OSError), self.assertRaises(OSError):
            installer.change(self.robot, self.upload(), True)
        self.assertEqual(list(self.root.parent.iterdir()), [self.root])
        self.assertFalse(resources.verify(self.root))

    def test_manual_folder_protected(self):
        self.robot.media = MediaLibrary(self.home)
        for upload in [None, self.upload()]:
            with self.assertRaises(ValueError):
                installer.change(self.robot, upload, True)
        self.assertTrue((self.home / 'audio-index.csv').exists())

    def test_upload_limits_and_truncation(self):
        stream, size, boundary = self.upload()
        with self.assertRaises(ValueError):
            installer.change(self.robot, (stream, size - 4, boundary), True)
        with patch.dict(installer.LIMITS, obb=1024), self.assertRaises(installer.UploadTooLarge):
            installer.change(self.robot, self.upload(), True)
        for body in (multipart(b'bad', archive(self.entries)), self.upload()[0].getvalue().replace(b'app.apk', b'app.zip')):
            with self.assertRaises(ValueError):
                installer.change(self.robot, (io.BytesIO(body), len(body), 'test'), True)
        self.assertFalse(list(self.root.parent.iterdir()))

    def test_deadline_and_timeout(self):
        upload = self.upload()
        with patch.object(installer.time, 'monotonic', side_effect=[0, 1, 1800]):
            with self.assertRaisesRegex(ValueError, '30 minutes'):
                installer.receive(*upload, self.home)
        with patch.object(upload[0], 'read1', side_effect=TimeoutError):
            with self.assertRaisesRegex(ValueError, 'interrupted'):
                installer.change(self.robot, upload, True)

    def test_space_before_upload(self):
        installer.change(self.robot, self.upload(), True)
        upload = self.upload()
        space = SimpleNamespace(free=upload[1] + resources.MAX_EXTRACTED_BYTES)
        with patch.object(installer.shutil, 'disk_usage', return_value=space) as usage:
            with self.assertRaisesRegex(ValueError, 'free disk space'):
                installer.change(self.robot, upload, True)
            usage.assert_called_once_with(self.root.parent)
            self.assertEqual(upload[0].tell(), 0)
            installer.change(self.robot)

    def test_audio_depth(self):
        xml = installer.assets_root(self.home) / 'sound/AudioAssets/SoundbanksInfo.xml'
        xml.parent.mkdir(parents=True, exist_ok=True)
        xml.write_bytes(b'<a>' * 129 + b'</a>' * 129)
        with self.assertRaises(installer.UploadTooLarge):
            installer.audio_index(self.home)

    def test_cleanup_failure_still_refreshes(self):
        self.robot._trigger_library = object()
        original = installer.shutil.rmtree

        def cleanup(path, *args, **kwargs):
            if Path(path).name.startswith('.cozmonaute-backup-'):
                if not kwargs.get('ignore_errors'):
                    raise PermissionError
                return
            return original(path, *args, **kwargs)

        with patch.object(installer.shutil, 'rmtree', cleanup):
            installer.change(self.robot, self.upload(), True)
        self.assertIsNone(self.robot._trigger_library)
        self.assertTrue(self.robot.client._clip_metadata)

    def test_http_access_limits_conflict_and_install(self):
        handler = make_handler(self.robot, access=SimpleNamespace(in_cookies=lambda cookie, port: cookie == 'ok'))
        body = self.upload()[0].getvalue()

        def post(cookie='ok', origin='http://localhost:41000', size=len(body), remove=False):
            request = SimpleNamespace(output=bytearray())
            path = 'remove' if remove else 'install?unverified=1'
            content = 'application/json' if remove else 'multipart/form-data; boundary=test'
            origin_header = '' if origin is None else f'Origin: {origin}\r\n'
            headers = (f'POST /api/resources/{path} HTTP/1.0\r\nHost: localhost:41000\r\n'
                       f'{origin_header}Cookie: {cookie}\r\nContent-Length: {2 if remove else size}\r\n'
                       f'Content-Type: {content}\r\n\r\n')
            request.makefile = lambda *args: io.BytesIO(headers.encode() + (b'{}' if remove else body))
            request.sendall = request.output.extend
            handler(request, ('192.0.2.3', 45000), SimpleNamespace(server_address=('127.0.0.1', 41000)))
            return int(request.output.split()[1])

        self.assertEqual(post(cookie=''), 401)
        for remove in (False, True):
            for origin in (None, '', 'http://elsewhere'):
                self.assertEqual(post(origin=origin, remove=remove), 403)
        self.assertEqual(post(size=len(body) + 1), 400)
        for code, expected in [(errno.ENAMETOOLONG, 400), (errno.ENOSPC, 500), (errno.EACCES, 500)]:
            with patch.object(resources, 'prepare', side_effect=OSError(code, 'extraction')):
                self.assertEqual(post(), expected)
        self.assertEqual(post(size=installer.MAX_UPLOAD + 1), 413)
        with installer._change:
            self.assertEqual(post(), 409)
        self.assertEqual(post(), 200)
        self.assertTrue(self.media.external_enabled)
        self.assertEqual(post(remove=True), 200)
