"""Birth, reunions and the name of Cozmo (docs/use-cases/a-birth-daily-life.md, A1 and A3; I3)."""
import unittest

from cozmonaute.robot import RobotSession

class BirthClipTests(unittest.TestCase):
    def test_each_birth_story_is_distinct_bounded_and_has_no_treads(self):
        from pycozmo import protocol_encoder as p
        from pycozmo.image_encoder import ImageDecoder
        from cozmonaute.media import MediaLibrary
        from cozmonaute.sequences import BIRTH_VARIANTS
        from cozmonaute.original_media import frame_index, frame_time
        library, signatures = MediaLibrary(), set()
        allowed = (p.DisplayImage, p.AnimHead, p.AnimLift, p.AnimBackpackLights, p.OutputAudio)
        for ident, (name, _label) in BIRTH_VARIANTS.items():
            with self.subTest(story=ident):
                kind = 'birth:' + ident
                clip = library.lifecycle_clip(kind)
                packets = [packet for frame in clip.keyframes.values() for packet in frame]
                self.assertTrue(all(isinstance(packet, allowed) for packet in packets))
                self.assertTrue(all(-12 <= packet.angle_deg <= 18 for packet in packets if isinstance(packet, p.AnimHead)))
                self.assertTrue(all(32 <= packet.height_mm <= 48 for packet in packets if isinstance(packet, p.AnimLift)))
                self.assertTrue(any(isinstance(packet, p.OutputAudio) for packet in packets))
                self.assertTrue(18000 <= max(clip.keyframes) < RobotSession.LIFECYCLE_MAX['birth'] * 1000 - 1000)
                self.assertTrue(all(at == frame_time(frame_index(at)) for at in clip.keyframes))
                frames = tuple(packet.image for packet in packets if isinstance(packet, p.DisplayImage))
                self.assertEqual(sum(ImageDecoder(frames[0]).decode()), 0)
                signatures.add(frames)
                self.assertIs(library.lifecycle_clip(kind), clip, 'cache each story separately')
                self.assertEqual(library.lifecycle_audio(kind), [])
                self.assertNotIn(name, library.animation_names(), 'births belong to the lifecycle')
        self.assertEqual(len(signatures), 4)

    def test_the_lone_eye_and_the_spark_are_visible(self):
        from cozmonaute.sequences import procedural_image
        image = procedural_image(hide_right=True)
        self.assertIsNotNone(image.crop((0, 0, 64, 32)).getbbox())
        self.assertIsNone(image.crop((64, 0, 128, 32)).getbbox())
        self.assertIsNotNone(procedural_image(sparks=((60, 18, 0),)).getbbox())
        image = procedural_image(left={'height': 1.2}, right={'height': .3})
        self.assertGreater(sum(image.crop((0, 0, 64, 32)).convert('L').tobytes()),
                           sum(image.crop((64, 0, 128, 32)).convert('L').tobytes()))

    def test_the_birth_opens_from_a_dark_screen_then_tries_the_head_then_the_lift(self):
        from pycozmo import protocol_encoder as p
        from pycozmo.image_encoder import ImageDecoder
        from cozmonaute.sequences import expressive
        clip = expressive('rea:naissance')
        frames = sorted(clip.keyframes.items())
        images = [sum(ImageDecoder(pkt.image).decode()) for _, frame in frames for pkt in frame
                  if isinstance(pkt, p.DisplayImage)]
        self.assertEqual(images[0], 0, 'dark screen first')
        self.assertGreater(max(images), 0)
        first = lambda kind: min(at for at, frame in frames if any(isinstance(pkt, kind) for pkt in frame))
        self.assertLess(first(p.AnimHead), first(p.AnimLift))
        self.assertTrue(10000 < max(clip.keyframes) < RobotSession.LIFECYCLE_MAX['birth'] * 1000 - 1000)

    def test_the_slow_wake_is_slower_than_the_wake(self):
        from cozmonaute.sequences import expressive
        self.assertGreater(max(expressive('rea:reveil_lent').keyframes), 1.5 * max(expressive('rea:reveil').keyframes))

    def test_life_reactions_keep_still_near_an_edge(self):
        from pycozmo import protocol_encoder as p
        from cozmonaute.sequences import animation
        for name in ('rea:sursaut', 'rea:joie', 'rea:joie_forte'):
            moving = [pkt for frame in animation(name).keyframes.values() for pkt in frame]
            still = [pkt for frame in animation(name, still=True).keyframes.values() for pkt in frame]
            self.assertTrue(any(isinstance(pkt, p.AnimLift) for pkt in moving), name)
            self.assertFalse(any(isinstance(pkt, (p.AnimLift, p.AnimHead)) for pkt in still), name)


if __name__ == '__main__':
    unittest.main()
