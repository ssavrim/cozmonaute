"""Deterministic acceptance vectors for the single-engine companion episodes."""

import unittest
from unittest.mock import patch

from cozmonaute.engine.episodes import (
    EpisodeDriver, FaceSeen, FaceStreak, FistBumpObjectives, PeekabooEvidence, SearchRest,
)


class EpisodeDriverTests(unittest.TestCase):
    def test_admission_commits_once_and_journal_is_bounded(self):
        now = [100.0]
        driver = EpisodeDriver(lambda: now[0])
        key = ('peekaboo', 'face')
        refused = driver.propose('peekaboo', reason='test', commit=((key, 30),))
        driver.reserve(refused)
        self.assertEqual(driver.refused_step(refused.token, 'busy'), 'retry')
        self.assertEqual(driver.refused_step(refused.token, 'busy'), 'refused')
        self.assertEqual(driver.ledger, {})
        accepted = driver.propose('peekaboo', reason='test', commit=((key, 30),))
        driver.reserve(accepted)
        driver.accepted(accepted.token)
        now[0] += 1
        driver.accepted(accepted.token)
        self.assertEqual(driver.ledger[key], 130)
        for _ in range(300):
            driver.progress(accepted)
        self.assertEqual(len(driver.log), 256)
        driver.finish(accepted, 'succeeded', 'returned')
        self.assertIsNone(driver.resolve(accepted.token))
        self.assertEqual(driver.counters['stale_callbacks'], 1)

    def test_stop_revokes_every_live_state_and_reconnect_drops_tokens(self):
        for state in ('proposed', 'preparing', 'running', 'waiting'):
            with self.subTest(state=state):
                driver = EpisodeDriver(lambda: 100)
                episode = driver.propose('peekaboo', reason='test')
                if state != 'proposed':
                    driver.reserve(episode)
                if state in ('running', 'waiting'):
                    driver.accepted(episode.token)
                if state == 'waiting':
                    driver.wait(episode, 'await_hide', 6)
                self.assertEqual(episode.state, state)
                driver.cancel('stop')
                self.assertEqual(driver.snapshot()['reason'], 'stop')
                self.assertEqual(driver.epoch, 1)
                self.assertIsNone(driver.accepted(episode.token))
                driver.set_generation(2)
                next_episode = driver.propose('peekaboo', reason='test')
                self.assertNotEqual(next_episode.token, episode.token)

    def test_face_track_and_peekaboo_require_fresh_hide_and_return(self):
        partner = FaceSeen('partner', .5, .3)
        other = FaceSeen('other', .5, .3)
        streak = FaceStreak()
        for at, face in ((0, partner), (.25, other), (.5, partner)):
            streak.frame(at, [face])
        self.assertFalse(streak.stable(.5))
        for at in (.75, 1):
            streak.frame(at, [partner])
        self.assertTrue(streak.stable(1))
        evidence = PeekabooEvidence(streak.track())
        evidence.occlude_until(2)
        for at, faces in ((1.25, []), (1.75, []), (2, [partner]), (2.5, [partner]),
                          (3, []), (4, []), (4.25, [other]), (4.75, []), (4.75, [])):
            self.assertIsNone(evidence.frame(at, faces))
        self.assertEqual(evidence.frame(5.25, []), 'hidden')
        for at, faces in ((5.5, [other]), (5.75, [partner]), (5.75, [partner]), (6, [partner]), (6.25, [])):
            self.assertIsNone(evidence.frame(at, faces))
        # The hide stays acquired: another person only restarted the return chain.
        self.assertEqual(evidence.stage, 'return')
        self.assertIsNone(evidence.frame(6.75, []))
        self.assertIsNone(evidence.frame(7, [partner]))
        self.assertEqual(evidence.frame(7.5, [partner]), 'returned')
        self.assertIsNone(evidence.frame(7.75, [partner]))

    def test_fist_bump_requires_a_unique_fresh_safe_objective(self):
        objectives = FistBumpObjectives()
        goal = 'social_confirmed'
        self.assertEqual(objectives.check(goal, None, 0, 1), 'invalid_objective_token')
        self.assertEqual(objectives.check(goal, 'a', 0, 9), 'stale_success')
        self.assertEqual(objectives.check(goal, 'a', 0, 1, carrying=True), 'carried_load')
        self.assertEqual(objectives.check(goal, 'a', 0, 1, unsafe=True), 'unsafe_posture')
        self.assertEqual(objectives.check(goal, 'a', 0, 1, partner=False), 'partner_absent')
        self.assertIsNone(objectives.check(goal, 'a', 0, 1))
        self.assertIsNone(objectives.check(goal, 'a', 0, 1))   # checking alone burns nothing
        objectives.record(goal, 'a', 1)
        self.assertEqual(objectives.check(goal, 'a', 0, 2), 'duplicate_objective')

    def test_search_rest_requires_new_evidence_or_time(self):
        rest = SearchRest()
        key = ('LIGHTCUBE2', 1)
        rest.failed(key, 2)
        self.assertTrue(rest.allowed(key, 3))
        rest.failed(key, 5)
        self.assertFalse(rest.allowed(key, 49.9))
        self.assertTrue(rest.allowed(('LIGHTCUBE2', 6), 7))
        self.assertTrue(rest.allowed(key, 50))


class ReviewEvidenceRuleTests(unittest.TestCase):
    """Pure rules from the Epic #92 cross review (classification, tracks, objectives)."""

    def test_classify_look_keeps_non_consuming_codes_apart(self):
        from cozmonaute.engine.episodes import NON_CONSUMING_LOOKS, classify_look

        self.assertEqual(classify_look('seen', True), 'found')
        self.assertEqual(classify_look('seen_top', False), 'other_cube')
        self.assertEqual(classify_look('stale_after_move', False), 'stale_after_move')
        self.assertEqual(classify_look('head_too_high', False), 'bad_pitch')
        self.assertEqual(classify_look('matched_not_cube', False), 'no_marker')
        for code in ('pose_mismatch', 'camera_paused', 'stale_image', 'no_image'):
            self.assertEqual(classify_look(code, False), 'no_frame')
        self.assertEqual(classify_look('camera_off', False), 'unavailable')
        self.assertEqual(classify_look('catalog_unavailable', False), 'unavailable')
        for evidence in ('stale_after_move', 'bad_pitch', 'no_frame'):
            self.assertIn(evidence, NON_CONSUMING_LOOKS)
        self.assertNotIn('other_cube', NON_CONSUMING_LOOKS)

    def test_anonymous_track_survives_recognition_and_labels_must_agree(self):
        from cozmonaute.engine.episodes import FaceTrack

        anonymous = FaceTrack(1, None, .5, .3)
        self.assertTrue(anonymous.matches(FaceSeen('partner', .55, .3)))
        self.assertFalse(anonymous.matches(FaceSeen('partner', .95, .3)))
        named = FaceTrack(1, 'partner', .5, .3)
        self.assertTrue(named.matches(FaceSeen(None, .5, .3)))
        self.assertFalse(named.matches(FaceSeen('other', .5, .3)))
        streak = FaceStreak()
        for at, label in ((0, None), (.25, None), (.5, 'partner'), (.75, 'partner')):
            streak.frame(at, [FaceSeen(label, .5, .3)])
        self.assertTrue(streak.stable(.75))
        self.assertEqual(streak.frames, 4)

    def test_acquired_hide_survives_other_person_and_camera_gap(self):
        from cozmonaute.engine.episodes import FaceTrack

        evidence = PeekabooEvidence(FaceTrack(1, None, .5, .3))
        self.assertIsNone(evidence.frame(1, []))
        self.assertEqual(evidence.frame(1.5, []), 'hidden')
        self.assertIsNone(evidence.frame(1.7, [FaceSeen('other', .1, .3)]))
        self.assertIsNone(evidence.frame(3, []))          # camera gap of 1.3 s
        self.assertEqual(evidence.stage, 'return')
        self.assertIsNone(evidence.frame(3.2, [FaceSeen('partner', .5, .3)]))
        self.assertEqual(evidence.frame(3.7, [FaceSeen('partner', .5, .3)]), 'returned')

    def test_prompt_refused_after_admission_is_unanswered(self):
        driver = EpisodeDriver(lambda: 100)
        episode = driver.propose('peekaboo', reason='test')
        driver.reserve(episode)
        driver.accepted(episode.token, phase='cue')
        self.assertEqual(driver.refused_step(episode.token, 'clip_unavailable'), 'unanswered')
        self.assertEqual(driver.last.result, 'unanswered')

    def test_fist_bump_probability_refusal_does_not_burn_the_objective(self):
        import random

        from cozmonaute.engine.policy import Policy

        policy = Policy(lambda: 100.0, random.Random(4), lambda *_: None)
        words = dict(objective='social_confirmed', token='game:1', achieved_at=100.0)
        with patch.object(policy, '_probable', return_value=False):
            refused = policy.outcome(True, **words)
        self.assertEqual(refused.state, 'refused')
        with patch.object(policy, '_probable', return_value=True):
            offered = policy.outcome(True, **words)
            self.assertEqual(offered.state, 'pending')
            again = policy.outcome(True, **words)
        self.assertEqual(again.state, 'refused')
        self.assertIn(('social_confirmed', 'game:1'), policy.objectives.offered)

    def test_stop_revokes_the_epoch_without_a_live_episode(self):
        driver = EpisodeDriver(lambda: 100)
        self.assertIsNone(driver.cancel('stop', revoke=True))
        self.assertEqual(driver.epoch, 1)
        self.assertIsNone(driver.cancel('companion_off'))
        self.assertEqual(driver.epoch, 1)


