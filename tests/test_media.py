import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from cozmonaute.media import MediaLibrary


class IndependentMediaTests(unittest.TestCase):
    def test_default_ignores_extracted_resources(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, 'open', side_effect=AssertionError('No asset reads')):
            library = MediaLibrary()
            self.assertFalse(library.external_enabled)
            self.assertEqual(len(library.animation_names()), 4)
            self.assertEqual(len(library.voices()), 3)
            self.assertTrue(library.lifecycle_clip('sleep').keyframes)

    def test_builtins_work_with_empty_resource_directory(self):
        from pycozmo.protocol_encoder import AnimBackpackLights, DisplayImage, OutputAudio
        from pycozmo.image_encoder import ImageDecoder
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            client = Mock()
            from pycozmo.protocol_encoder import AnimHead, AnimLift
            for name in library.animation_names():
                library.play_animation(client, name)
                clip = client.play_anim_ppclip.call_args.args[0]
                allowed = (DisplayImage, AnimBackpackLights) + (
                    (AnimHead, AnimLift, OutputAudio) if name in ('rea:reveil', 'rea:sommeil') else ())
                self.assertTrue(all(isinstance(packet, allowed)
                                    for frame in clip.keyframes.values() for packet in frame))
                self.assertLessEqual(max(clip.keyframes), 5000)
            client.play_anim.assert_not_called()
            for item in library.voices():
                packets = library.decode_voice(item['id'])
                self.assertTrue(0 < len(packets) < 30)
                self.assertTrue(all(isinstance(packet, OutputAudio) and len(packet.samples) == 744
                                    for packet in packets))
            # Decode the actual wire image to verify closing/opening of the eyes.
            counts = []
            for kind in ('wake', 'sleep'):
                clip = library.lifecycle_clip(kind)
                images = [p.image for at in sorted(clip.keyframes) for p in clip.keyframes[at]
                          if isinstance(p, DisplayImage)]
                counts.append([sum(ImageDecoder(data).decode()) for data in images])
            self.assertLess(counts[0][0], counts[0][-1])
            self.assertGreater(counts[1][0], counts[1][-1])

    def test_external_resources_require_explicit_selection(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            (path / '1.wem').write_bytes(b'local test fixture')
            (path / 'audio-index.csv').write_text('media_id,nom_source,fichier_wem\n1,robot_vo_fixture,1.wem\n', encoding='utf-8')
            library = MediaLibrary(path)
            self.assertTrue(library.external_enabled)
            self.assertIn('1', [item['id'] for item in library.voices()])
            with patch.dict(os.environ, {'COZMO_RESOURCES': root}):
                self.assertTrue(MediaLibrary().external_enabled)

    def test_unknown_media_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            for ident in ('missing', None, {}):
                with self.assertRaises(ValueError):
                    library.decode_voice(ident)
            with self.assertRaises(ValueError):
                library.lifecycle_clip('other')
            with self.assertRaises(ValueError):
                library.play_animation(Mock(), 'missing')

    def test_speech_availability_respects_prefix_and_does_not_launch_a_process(self):
        with tempfile.TemporaryDirectory() as root:
            library = MediaLibrary(root)
            prefix = str(Path(root) / 'speech')
            with patch.dict(os.environ, {'COZMO_ESPEAK_PREFIX':prefix}), patch('cozmonaute.media.shutil.which', return_value=None) as which, patch('cozmonaute.media.subprocess.run') as run:
                self.assertFalse(library.speech_available())
                which.assert_called_once_with(str(Path(prefix) / 'usr/bin/espeak-ng'))
                run.assert_not_called()
            with patch.dict(os.environ, {'COZMO_ESPEAK_PREFIX':prefix}), patch('cozmonaute.media.shutil.which', return_value='/fixture/espeak-ng'):
                self.assertTrue(library.speech_available())
