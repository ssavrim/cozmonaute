"""Companion decisions: reactions to handling, energy, interactions and idle life."""
import random
import unittest

from cozmonaute.brain import CompanionBrain, Observation


def obs(now, **kw):
    return Observation(now=now, link_ok=kw.pop('link_ok', True), **kw)


class BrainTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9          # idle life tested separately

    def test_neutral_or_interpreted_recall_preserves_known_person_decisions(self):
        context = dict(face=True, people=(('Alice', 4, 'Feu vert'),), known_people=1)
        baseline = self.brain.step(obs(1, **context))
        reason = self.brain.reason
        for recall in ({}, {'Alice': {}}, {'Alice': {'nature': 'interprétation',
                         'last_shared_game': {'value': {'game': 'cache_cache', 'outcome': 'won'}}}}):
            self.brain = CompanionBrain(random.Random(1))
            self.brain.start(0)
            self.assertEqual(self.brain.step(obs(1, recall=recall, **context)), baseline)
            self.assertEqual(self.brain.reason, reason)

    def test_successful_recall_still_respects_quiet_sleep_and_unlocked_games(self):
        recall = {'Alice': {'nature': 'déduction', 'last_shared_game': {
            'value': {'game': 'reveille_moi', 'outcome': 'won'}}}}
        for rest in ({'quiet': True}, {'sleepy': True}, {'unlocked_games': ('feu_vert',)}):
            self.brain.start(0)
            actions = self.brain.step(obs(1, face=True, people=(('Alice', 4, None),),
                                           known_people=1, recall=recall, **rest))
            self.assertNotIn('face_known_replay', repr(actions))

    def test_name_call_reports_visible_face_or_honest_search_and_preserves_safety_priority(self):
        for visible in (False, True):
            self.brain.start(0)
            self.assertEqual(self.brain.step(obs(1, called_by_name=True, face=visible)), [('answer_name',)])
            self.assertIn('visible face' if visible else 'I see no one', self.brain.reason)
        self.assertEqual(self.brain.step(obs(2, called_by_name=True, falling=True)), [('react', 'falling')])
        self.assertEqual(self.brain.step(obs(3, called_by_name=True, link_ok=False)), [('halt',)])

    def test_high_calm_touch_is_happy_repetition_annoys_and_recovers(self):
        self.assertEqual(self.brain.step(obs(1, poked=True, mood={'calme': .8})), [('react', 'touch_happy')])
        self.assertEqual(self.brain.step(obs(8, poked=True)), [('react', 'poked')])
        self.assertEqual(self.brain.step(obs(15, poked=True)), [('react', 'touch_annoyed')])
        self.assertEqual(self.brain.step(obs(40, poked=True)), [('react', 'poked')])

    def test_pending_name_call_blocks_charger_sleep_without_requesting_exit(self):
        for rest in ({'charging': True}, {'day_phase': 'nuit'}, {'needs': {'repos': .1}}):
            with self.subTest(rest=rest):
                self.brain.start(0)
                self.brain.sleep_ready_at = 0
                context = dict(on_charger=True, charger_for=1, called_by_name=True)
                context.update(rest)
                self.assertEqual(self.brain.step(obs(100, busy=True, **context)), [])
                self.assertEqual(self.brain.step(obs(101, **context)), [('answer_name',)])
                self.assertIsNone(self.brain.memory.called_at)

    def test_gift_needs_positive_recognized_company_and_waits_without_wandering(self):
        self.brain.GIFT_CHANCE = 1.
        context = dict(face=True, people=(('Léa', 8, None),), known_people=1,
                       mood={'sociabilite': .9, 'calme': .8}, positive_social_at=1)
        greeting = self.brain.step(obs(1, **context))
        self.assertTrue(greeting[-1][1].startswith('face_known'))
        self.assertEqual(self.brain.step(obs(2, **context)), [('gift_show', 'Léa')])
        self.assertEqual(self.brain.step(obs(3, can_explore=True)), [])
        self.assertEqual(self.brain.state, 'waiting')
        context['positive_social_at'] = 4
        self.assertEqual(self.brain.step(obs(4, **context)), [('react', 'touch_happy')])
        self.assertNotIn(('gift_show', 'Léa'), self.brain.step(obs(20, **context)))

    def test_gift_is_absent_at_neutral_night_low_calm_stale_praise_and_during_games(self):
        base = dict(face=True, people=(('Léa', 8, None),), known_people=1,
                    mood={'sociabilite': .9, 'calme': .8}, positive_social_at=1)
        for change in ({'mood': {}}, {'day_phase': 'nuit'}, {'mood': {'sociabilite': .9, 'calme': -.1}},
                       {'positive_social_at': None}, {'positive_social_at': -1000}, {'people': ()},
                       {'cube_playing': True}, {'quiet': True}, {'busy': True}, {'picked_up': True}):
            with self.subTest(change=change):
                self.brain.start(0)
                self.brain.GIFT_CHANCE = 1.
                self.brain.step(obs(1, **base))
                self.assertFalse(any(a[0] == 'gift_show' for a in self.brain.step(obs(2, **(base | change)))))

    def test_discarded_gift_can_be_offered_again_without_wait_or_show_cooldown(self):
        self.brain.GIFT_CHANCE = 1.
        context = dict(face=True, people=(('Léa', 8, None),), known_people=1,
                       mood={'sociabilite': .9, 'calme': .8}, positive_social_at=1)
        self.brain.step(obs(1, **context))
        self.assertEqual(self.brain.step(obs(2, **context)), [('gift_show', 'Léa')])
        self.brain.discard_gift()
        self.assertIsNone(self.brain.gift_wait_until)
        self.assertNotIn('gift', self.brain.memory.last)
        self.assertEqual(self.brain.step(obs(33, **context)), [('gift_show', 'Léa')])

    def test_known_person_can_replay_every_unlocked_game_label(self):
        for key, label in (('feu_vert', 'Feu vert'), ('memoire_cubes', 'Mémoire')):
            with self.subTest(game=key):
                self.brain.start(0)
                self.brain.play_wish = True
                actions = self.brain.step(obs(1, face=True, people=(('Alice', 4, label),),
                                              known_people=1, unlocked_games=(key,)))
                self.assertIn(('react', 'face_known_replay', {'nom': 'Alice', 'jeu': label}), actions)

    def test_retired_games_never_become_replay_or_cube_invitations(self):
        for key, label in (('cache_cache', 'Cache-cache'), ('suite_couleurs', 'Suite de couleurs'), ('reveille_moi', 'Réveille-moi')):
            for previous in (key, label, None):
                with self.subTest(game=key, previous=previous):
                    self.brain.start(0)
                    self.brain.play_wish = True
                    recall = {'Alice': {'nature': 'déduction', 'last_shared_game': {
                        'value': {'game': key, 'outcome': 'won'}}}}
                    actions = self.brain.step(obs(1, face=True, people=(('Alice', 4, previous),),
                                                  known_people=1, recall=recall, unlocked_games=(key,)))
                    self.assertNotIn('face_known_replay', repr(actions))
                    self.assertNotIn(label, repr(actions))
            self.brain.start(0)
            self.brain.memory.last['greet'] = 0
            actions = self.brain.step(obs(1, face=True, connected_cube=True, needs={'jeu': .1},
                                          wheels_allowed=False, unlocked_games=(key,)))
            self.assertFalse(any(action[0] == 'invite_game' for action in actions))

    def test_cube_invitations_include_each_current_game(self):
        for key in ('feu_vert', 'memoire_cubes'):
            with self.subTest(game=key):
                self.brain.start(0)
                self.brain.memory.last['greet'] = 0
                self.assertIn(('invite_game', key), self.brain.step(obs(1, face=True, connected_cube=True,
                    needs={'jeu': .1}, wheels_allowed=False, unlocked_games=(key,))))

    def test_relocalisation_is_bounded_with_growing_delays_and_reset_on_new_loss(self):
        self.brain.FRAME_LOST_TIMEOUT = sum(self.brain.SEARCH_RETRY_DELAYS) + 1
        context = dict(frame_lost=True, frame_loss_id=10, can_find_charger=True)
        now = 1
        for i, delay in enumerate(self.brain.SEARCH_RETRY_DELAYS):
            self.assertEqual(self.brain.step(obs(now, **context)), [('relocalise',)])
            self.assertEqual(self.brain.relocalise_attempts, i + 1)
            self.assertFalse(self.brain.step(obs(now + delay - .01, **context)))
            now += delay
        self.assertFalse(self.brain.step(obs(now + 10000, **context)))
        self.assertNotIn('waiting to see', self.brain.reason)
        context['frame_loss_id'] = 20
        self.assertEqual(self.brain.step(obs(now + 10001, **context)), [('relocalise',)])

    def test_notice_has_its_own_cooldown(self):
        self.assertEqual(self.brain.step(obs(1, world_change='Cube aperçu.')), [('react', 'notice')])
        self.assertNotIn(('react', 'notice'), self.brain.step(obs(2, world_change='Cube déplacé.')))
        self.assertIn(('react', 'notice'), self.brain.step(obs(1 + self.brain.NOTICE_COOLDOWN,
                                                           world_change='Cube déplacé.')))

    def test_lost_frame_allows_attention_and_idle_when_search_is_impossible(self):
        for context in ({'wheels_allowed': False}, {'can_find_charger': False}):
            with self.subTest(context=context):
                self.brain.start(0)
                self.brain.next_idle_at = 1e9
                self.brain.last_face_at = 0
                actions = self.brain.step(obs(self.brain.ATTENTION_AFTER, frame_lost=True,
                                               camera_ok=True, **context))
                self.assertIn(('react', 'attention'), actions)
                self.assertIn("I've lost my bearings", self.brain.reason)

    def test_exhausted_relocalisation_allows_protected_local_exploration(self):
        self.brain.relocalise_attempts = len(self.brain.SEARCH_RETRY_DELAYS)
        self.brain.next_explore_at = 0
        actions = self.brain.step(obs(1, frame_lost=True, can_find_charger=True,
                                      wheels_allowed=True, can_explore=True))
        self.assertIn(('explore',), actions)
        self.assertIn("I've lost my bearings", self.brain.reason)

    def test_lost_frame_timeout_restores_normal_choices_even_with_charger_search_available(self):
        self.brain.step(obs(1, frame_lost=True, frame_loss_id=1, can_find_charger=True))
        self.brain.next_idle_at = 0
        actions = self.brain.step(obs(2 + self.brain.FRAME_LOST_TIMEOUT, frame_lost=True,
                                      frame_loss_id=1, can_find_charger=True))
        self.assertTrue(any(a[0] == 'react' for a in actions))
        self.assertNotIn("I've lost my bearings", self.brain.reason)

    def test_running_relocalisation_yields_to_interactions(self):
        self.assertEqual(self.brain.step(obs(1, relocalising=True, docking=True, poked=True)),
                         [('stop_relocalise',), ('react', 'poked')])

    def test_running_relocalisation_has_an_honest_reason_without_docking(self):
        self.assertEqual(self.brain.step(obs(1, relocalising=True, docking=True)), [])
        self.assertIn('without approaching it', self.brain.reason)

    def test_relocalisation_yields_to_people_touch_and_cube(self):
        for interaction in ({'poked': True}, {'cube_tapped': True}, {'face': True}):
            with self.subTest(interaction=interaction):
                self.brain.start(0)
                actions = self.brain.step(obs(1, frame_lost=True, can_find_charger=True, **interaction))
                self.assertNotIn(('relocalise',), actions)
                self.assertTrue(any(a[0] == 'react' for a in actions))

    def test_relocalisation_never_searches_when_sleepy_at_night_tired_or_agitated(self):
        for context in ({'sleepy': True}, {'day_phase': 'nuit'}, {'needs': {'repos': .1}},
                        {'mood': {'calme': -.9}}, {'busy': True}, {'quiet': True}):
            with self.subTest(context=context):
                self.brain.start(0)
                self.assertNotIn(('relocalise',), self.brain.step(obs(
                    1, frame_lost=True, can_find_charger=True, **context)))

    def test_link_loss_halts(self):
        self.assertEqual(self.brain.step(obs(1, link_ok=False)), [('halt',)])
        self.assertFalse(self.brain.enabled)

    def test_cube_discovery_shake_and_notice_are_pure_observations(self):
        self.assertEqual(self.brain.step(obs(1, cube_discovered=True)), [('react', 'cube_discovery')])
        self.assertEqual(self.brain.step(obs(2, cube_shaken=True)), [('react', 'cube_startle')])
        phrase = 'Le cube 1 a bougé depuis que je l’ai vu.'
        self.assertEqual(self.brain.step(obs(3, world_change=phrase)), [('react', 'notice')])
        self.assertEqual(self.brain.reason, phrase)
        self.assertEqual(self.brain.step(obs(4, cube_playing=True, cube_shaken=True)), [])

    def test_relocalisation_requires_wheels_and_preserves_pickup_priority(self):
        self.assertEqual(self.brain.step(obs(1, frame_lost=True, can_find_charger=True, wheels_allowed=False)), [])
        self.assertEqual(self.brain.step(obs(2, frame_lost=True, can_find_charger=True)), [('relocalise',)])
        self.assertEqual(self.brain.step(obs(3, frame_lost=True, can_find_charger=True, picked_up=True)),
                         [('react', 'picked_up')])

    def test_game_invitations_obey_unlocks_and_only_low_play_need_enables_them(self):
        context = dict(face=True, connected_cube=True, needs={'jeu': .1}, wheels_allowed=False)
        self.brain.memory.last['greet'] = 0
        self.assertFalse(any(a[0] == 'invite_game' for a in self.brain.step(obs(1, unlocked_games=(), **context))))
        self.assertEqual(self.brain.step(obs(2, unlocked_games=('memoire_cubes',), **context)),
                         [('invite_game', 'memoire_cubes')])
        self.assertFalse(any(a[0] == 'invite_game' for a in self.brain.step(obs(3, unlocked_games=('memoire_cubes',), **context))))

    def test_explicit_neutral_life_and_needs_preserve_the_decisions_and_rng(self):
        other = CompanionBrain(random.Random(1))
        other.start(0)
        other.next_idle_at = 1e9
        neutral = dict(activity_level=1, day_energy=1, needs={'repos': 1, 'jeu': 1, 'entretien': 1},
                       traits={'joueur': 1, 'curieux': 1, 'affectueux': 1, 'prudent': 1}, availability=1,
                       unlocked_games=None, preferences={}, whims={}, whim_available=False, whim_propensity=0,
                       night_id=None, night_returned=False)
        for now, context in ((1, {'face': True}), (50, {'face': True}), (90, {'cube_seen': True}),
                             (200, {'can_explore': True}), (240, {'camera_ok': True}),
                             (300, {'picked_up': True}), (301, {})):
            self.assertEqual(self.brain.step(obs(now, **context)), other.step(obs(now, **context, **neutral)))
            self.assertEqual(self.brain.reason, other.reason)
        self.assertEqual(self.brain.rng.getstate(), other.rng.getstate())

    def test_low_rest_seeks_charger_but_sleep_still_needs_charging_and_delay(self):
        self.assertEqual(self.brain.step(obs(1, needs={'repos': .1}, charger_known=True)), [('rest_on_charger',)])
        self.brain.memory.on_charger = True
        self.assertEqual(self.brain.step(obs(2, on_charger=True, charger_for=4000, sleepy=True,
                                            day_phase='nuit')), [])
        self.brain.start(3)
        self.brain.woke(3)
        self.assertEqual(self.brain.step(obs(4, on_charger=True, charging=True, sleepy=True,
                                            day_phase='nuit')), [])
        self.assertEqual(self.brain.step(obs(49, on_charger=True, charging=True, sleepy=True,
                                            day_phase='nuit')), [('sleep',)])

    def test_evening_calms_without_triggering_a_return_or_suppressing_motion(self):
        self.assertNotIn(('rest_on_charger',), self.brain.step(obs(1, sleepy=True, day_phase='soiree', charger_known=True)))
        self.assertEqual(self.brain.step(obs(2, sleepy=True, day_phase='soiree', motion=True)), [('react', 'motion')])
        self.assertIn(('explore',), self.brain.step(obs(20, sleepy=True, day_phase='soiree',
                                                      day_energy=.7, can_explore=True)))

    def test_night_returns_once_and_allows_another_return_the_next_night(self):
        night = dict(sleepy=True, day_phase='nuit', charger_known=True, night_id='2026-11-20')
        self.assertEqual(self.brain.step(obs(1, **night)), [('rest_on_charger',)])
        for now in (100, 1000, 20000):
            self.assertEqual(self.brain.step(obs(now, **night)), [])
        night['night_id'] = '2026-11-21'
        self.assertEqual(self.brain.step(obs(86401, **night)), [('rest_on_charger',)])

    def test_fatigue_return_backoff_is_bounded_and_does_not_block_interactions(self):
        tired = dict(needs={'repos': .1}, charger_known=True)
        self.assertEqual(self.brain.step(obs(1, **tired)), [('rest_on_charger',)])
        self.assertEqual(self.brain.step(obs(90, **tired)), [])
        self.assertEqual(self.brain.step(obs(91, **tired)), [('rest_on_charger',)])
        self.assertEqual(self.brain.step(obs(240, **tired)), [])
        self.assertEqual(self.brain.step(obs(241, **tired)), [('rest_on_charger',)])
        self.assertEqual(self.brain.step(obs(1000, **tired)), [])
        self.assertEqual(self.brain.step(obs(1001, poked=True, **tired)), [('react', 'poked')])
        self.assertIn(('react', 'cube'), self.brain.step(obs(1002, cube_tapped=True, **tired)))

    def test_tired_without_wheels_or_known_charger_rests_and_answers_faces(self):
        for context in ({'wheels_allowed': False, 'charger_known': True}, {'can_find_charger': True}):
            with self.subTest(context=context):
                self.brain.start(0)
                self.assertEqual(self.brain.step(obs(1, needs={'repos': .1}, **context)), [])
                self.assertIn('resting here', self.brain.reason)
                self.assertTrue(self.brain.step(obs(50, needs={'repos': .1}, face=True, **context)))

    def test_low_play_need_increases_play_weight_and_stage_limits_replay(self):
        captured = []
        self.brain.rng.choices = lambda modes, weights: captured.append(dict(zip(modes, weights))) or ['play']
        self.brain._face_mode(obs(1))
        neutral = captured[-1]['play']
        self.brain.last_face_mode = None
        self.brain._face_mode(obs(2, needs={'jeu': .1}))
        self.assertGreater(captured[-1]['play'], neutral)
        self.brain.last_face_mode = None
        self.brain._face_mode(obs(3, activity_level=.5, day_energy=.7))
        self.assertLess(captured[-1]['play'], neutral)
        actions = self.brain.step(obs(4, face=True, people=(('Alice', 4, 'Feu vert'),), known_people=1,
                                      unlocked_games=('inspect', 'tap')))
        self.assertNotIn('face_known_replay', str(actions))

    def test_low_play_availability_keeps_exploration_cube_play_and_observation(self):
        context = dict(needs={'repos': 1, 'jeu': .1}, availability=.1, whim_available=True,
                       whims={'explore': {'refused': True, 'preference': 'jeu',
                                          'reason': 'Envie irrésistible de jouer plutôt'}})
        self.assertEqual(self.brain.step(obs(20, can_explore=True, **context)), [('explore',)])
        self.assertIn(('play_cube',), self.brain.step(obs(21, cube_seen=True, **context)))
        self.brain.step(obs(22, **context))
        self.assertEqual(self.brain.state, 'observing')
        self.assertEqual(self.brain.step(obs(23, can_explore=True, needs={'repos': .1, 'jeu': 1},
                                             availability=.1)), [])
        self.assertEqual(self.brain.state, 'resting')
        self.assertIn('resting', self.brain.reason)

    def test_locked_last_game_falls_back_to_plain_known_greeting(self):
        self.brain.play_wish = True
        actions = self.brain.step(obs(1, face=True, people=(('Alice', 4, 'Feu vert'),),
                                      known_people=1, unlocked_games=('inspect', 'tap')))
        self.assertIn(('react', 'face_known', {'nom': 'Alice'}), actions)
        self.assertEqual(self.brain.last_face_mode, 'greet')

    def test_whim_declines_optional_play_explains_why_and_never_blocks_safety(self):
        refusal = {'play_cube': {'refused': True, 'reason': 'Besoin d’un instant de calme'}}
        actions = self.brain.step(obs(1, cube_seen=True, whims=refusal, whim_available=True))
        self.assertNotIn(('play_cube',), actions)
        self.assertIn(('consume_whim', 'play_cube'), actions)
        self.assertIn('calm', self.brain.reason)
        self.assertEqual(self.brain.step(obs(2, falling=True, whims=refusal)), [('react', 'falling')])
        self.assertEqual(self.brain.step(obs(3, link_ok=False, whims=refusal)), [('halt',)])

    def test_whim_propensity_uses_only_brain_rng_at_the_selected_activity(self):
        context = dict(can_explore=True, face=True, whim_available=True, whim_propensity=.4,
                       whims={'explore': {'preference': 'attention', 'reason': 'Envie d’attention'}})
        self.brain.rng.random = lambda: .2
        self.assertIn(('consume_whim', 'explore'), self.brain._hesitant(obs(20, **context), [], ('explore',), lambda: None))
        self.brain.rng.random = lambda: .8
        self.assertEqual(self.brain._hesitant(obs(21, **context), [], ('explore',), lambda: None), [('explore',)])

    def test_stage_and_day_energy_space_out_exploration(self):
        other = CompanionBrain(random.Random(1))
        other.start(0)
        self.brain.step(obs(20, can_explore=True, activity_level=.5, day_energy=.7))
        other.step(obs(20, can_explore=True))
        self.assertGreater(self.brain.next_explore_at, other.next_explore_at)
        self.assertIn('quiet', self.brain.reason)

    def test_body_shake_interrupts_pickup_and_busy_reactions_with_repeat_response(self):
        for count, reaction in ((1, 'robot_shaken'), (2, 'robot_shaken'), (3, 'robot_shaken')):
            self.assertEqual(self.brain.step(obs(count, robot_shaken=True, shake_count=count,
                                                picked_up=True, busy=True)), [('react', reaction)])
        self.assertEqual(self.brain.step(obs(4, picked_up=True, busy=True)), [('react', 'robot_stunned')])
        self.assertEqual(self.brain.step(obs(5, robot_shaken=True, gesture='stop')), [('hand_stop',)])
        self.brain.start(6)
        self.assertEqual(self.brain.step(obs(7, robot_shaken=True, link_ok=False)), [('halt',)])

    def test_continuing_shake_overrides_exhaustion_orientation_and_taps_then_recovers(self):
        self.assertEqual(self.brain.step(obs(1, robot_shaken=True, busy=True, needs={'repos': 0})),
                         [('react', 'robot_shaken')])
        reactions = []
        for index in range(1, 40):
            now = 1 + index * .5
            actions = self.brain.step(obs(now, robot_still_shaking=True, robot_shaking_now=True, busy=True, poked=True,
                                          touch_count=32, orientation='on_left', picked_up=True,
                                          needs={'repos': 0, 'entretien': 0}, sleepy=True))
            reactions += [a[1] for a in actions if a[0] == 'react']
            self.assertTrue(all(a[1] in ('robot_dizzy', 'robot_annoyed') for a in actions if a[0] == 'react'))
        self.assertEqual(reactions, ['robot_dizzy'] + ['robot_annoyed'] * 5)
        self.assertEqual(self.brain.step(obs(21, robot_shake_ended=True, needs={'repos': 0})), [])
        self.assertEqual(self.brain.step(obs(21.1, poked=True, touch_count=32)), [])
        self.assertEqual(self.brain.step(obs(21.2, falling=True, free_fall=True)), [('react', 'falling')])
        self.assertEqual(self.brain.step(obs(21.3, robot_still_shaking=True, gesture='stop')), [('hand_stop',)])

    def test_body_shake_without_pickup_does_not_invent_a_put_down(self):
        for on_charger in (False, True):
            with self.subTest(on_charger=on_charger):
                self.brain.start(0)
                self.brain.memory.on_charger = on_charger
                self.assertEqual(self.brain.step(obs(1, robot_shaken=True, picked_up=False,
                                                    on_charger=on_charger)), [('react', 'robot_shaken')])
                self.assertFalse(self.brain.memory.disturbed)
                self.assertEqual(self.brain.step(obs(1.1, on_charger=on_charger)), [])

    def test_body_shake_preserves_a_real_pickup_put_down(self):
        self.brain.step(obs(1, picked_up=True))
        self.assertEqual(self.brain.step(obs(2, robot_shaken=True, picked_up=False)),
                         [('react', 'robot_shaken')])
        self.assertEqual(self.brain.step(obs(3)), [])
        self.assertFalse(self.brain.memory.picked_up)
        self.assertFalse(self.brain.memory.disturbed)
        self.assertEqual(self.brain.step(obs(5)), [('react', 'robot_groggy')])
        self.assertEqual(self.brain.step(obs(6.5)), [('react', 'robot_recovery')])
        self.assertEqual(self.brain.step(obs(10, picked_up=True)), [('react', 'picked_up')])
        self.assertEqual(self.brain.step(obs(11)), [('react', 'put_down')])

    def test_late_or_flickering_pickup_flags_do_not_replace_shake(self):
        self.assertEqual(self.brain.step(obs(1, robot_shaken=True)), [('react', 'robot_shaken')])
        for now, picked in ((1.1, True), (1.2, False), (1.3, True), (2, False)):
            self.assertEqual(self.brain.step(obs(now, picked_up=picked)), [])
            self.assertEqual(self.brain.memory.picked_up, picked)
            self.assertEqual(self.brain.memory.disturbed, picked)
        self.assertEqual(self.brain.step(obs(4)), [('react', 'robot_groggy')])

    def test_post_shake_window_preserves_falling_and_stop_but_suppresses_orientation(self):
        for context, expected in (({'falling': True, 'free_fall': True}, 'falling'),
                                  ({'orientation': 'on_left'}, 'on_left'),
                                  ({'orientation': 'upside_down'}, 'upside_down')):
            with self.subTest(context=context):
                self.brain.start(0)
                self.brain.step(obs(1, robot_shaken=True))
                self.assertEqual(self.brain.step(obs(1.1, **context)),
                                 [('react', expected)] if expected == 'falling' else [])
        self.assertEqual(self.brain.step(obs(1.2, gesture='stop')), [('hand_stop',)])

    def test_pickup_is_a_reaction_not_a_stop(self):
        self.assertEqual(self.brain.step(obs(1, picked_up=True, searching=True)),
                         [('stop_search',), ('react', 'picked_up')])
        self.assertTrue(self.brain.enabled)
        self.assertEqual(self.brain.step(obs(2, picked_up=True)), [])
        self.assertEqual(self.brain.step(obs(11, picked_up=True)), [('react', 'held')])
        self.assertEqual(self.brain.step(obs(12, picked_up=True, busy=True)), [])
        self.assertEqual(self.brain.step(obs(13)), [('react', 'put_down')])
        self.assertEqual(self.brain.step(obs(14)), [])

    def test_flipped_reacts_then_asks_for_help_then_thanks(self):
        self.assertEqual(self.brain.step(obs(1, orientation='upside_down')), [('react', 'upside_down')])
        self.assertEqual(self.brain.step(obs(5, orientation='upside_down')), [])
        self.assertEqual(self.brain.step(obs(9.5, orientation='upside_down')), [('react', 'stuck_over')])
        self.assertEqual(self.brain.step(obs(10, orientation='on_left')), [('react', 'on_left')])
        self.assertEqual(self.brain.step(obs(19, orientation='on_left')), [('react', 'stuck_left')])
        self.assertEqual(self.brain.step(obs(20)), [('react', 'put_down')])

    def test_falling_has_top_priority(self):
        self.assertEqual(self.brain.step(obs(1, falling=True, picked_up=True)), [('react', 'falling')])

    def test_put_on_charger_after_being_carried(self):
        self.brain.step(obs(1))                          # off the charger
        self.brain.step(obs(2, picked_up=True))
        self.assertEqual(self.brain.step(obs(4, on_charger=True)), [('react', 'placed_on_charger')])
        self.assertEqual(self.brain.step(obs(5, on_charger=True)), [])

    # A low voltage counts once it lasted BATTERY_LOW_FOR (10 s): the first low reading only starts the count.
    def test_critical_battery_goes_home_when_possible(self):
        self.brain.step(obs(1))
        self.assertEqual(self.brain.step(obs(2, battery_voltage=3.5, charger_known=True)), [])
        self.assertEqual(self.brain.step(obs(12, battery_voltage=3.5, charger_known=True)),
                         [('react', 'battery_critical'), ('recharge',)])
        self.assertEqual(self.brain.step(obs(13, battery_voltage=3.5, charger_known=True, docking=True)), [])
        self.assertEqual(self.brain.state, 'recharging')
        # Failed return: retried only after the cooldown.
        self.assertEqual(self.brain.step(obs(20, battery_voltage=3.5, charger_known=True)), [('react', 'battery_critical')])
        self.assertEqual(self.brain.step(obs(103, battery_voltage=3.5, charger_known=True)),
                         [('react', 'battery_critical'), ('recharge',)])

    def test_critical_battery_without_known_charger_asks_for_help(self):
        self.brain.step(obs(1))
        self.brain.step(obs(2, battery_voltage=3.5))
        self.assertEqual(self.brain.step(obs(12, battery_voltage=3.5)), [('react', 'battery_critical')])
        self.assertIn('charger', self.brain.reason)
        self.assertEqual(self.brain.step(obs(13, battery_voltage=3.5)), [])
        # Tired, but still answers a touch.
        self.assertEqual(self.brain.step(obs(14, battery_voltage=3.5, poked=True)), [('react', 'poked')])
        self.assertEqual(self.brain.step(obs(73, battery_voltage=3.5)), [('react', 'battery_critical')])
        self.assertEqual(self.brain.step(obs(74, battery_voltage=3.5, on_charger=True))[0], ('react', 'placed_on_charger'))

    def test_low_battery_is_mentioned_now_and_then(self):
        self.brain.step(obs(1))
        self.assertEqual(self.brain.step(obs(2, battery_voltage=3.65)), [])
        self.assertEqual(self.brain.step(obs(12, battery_voltage=3.65)), [('react', 'battery_low')])
        self.assertEqual(self.brain.step(obs(40, battery_voltage=3.65)), [])

    def test_interactions_are_debounced(self):
        self.brain.step(obs(0.5))
        self.assertEqual(self.brain.step(obs(1, poked=True)), [('react', 'poked')])
        self.assertEqual(self.brain.step(obs(2, poked=True)), [])
        self.assertEqual(self.brain.step(obs(3, cube_tapped=True)), [('react', 'cube')])
        self.assertEqual(self.brain.step(obs(4, cube_tapped=True)), [])
        first = self.brain.step(obs(5, face=True))
        self.assertTrue(any(a[0] == 'react' and a[1].startswith('face_') for a in first), first)
        self.assertEqual(self.brain.step(obs(6, face=True)), [])
        second = self.brain.step(obs(51, face=True))
        self.assertTrue(any(a[0] == 'react' and a[1].startswith('face_') for a in second), second)
        self.assertNotEqual([a for a in first if a[0] == 'react'], [a for a in second if a[0] == 'react'])
        self.assertEqual(self.brain.step(obs(52, motion=True)), [('react', 'motion')])
        self.assertEqual(self.brain.step(obs(53, motion=True)), [])

    def test_busy_reaction_is_not_interrupted_by_social_events(self):
        self.brain.step(obs(0.5))
        self.assertEqual(self.brain.step(obs(1, poked=True, busy=True)), [])
        self.assertEqual(self.brain.step(obs(2, picked_up=True, busy=True)), [('react', 'picked_up')])

    def test_search_needs_camera_wheels_and_being_off_the_charger(self):
        t = self.brain.FACE_LOST_DELAY
        self.brain.next_idle_at = 1e9
        self.assertEqual(self.brain.step(obs(t + 1, camera_ok=True, on_charger=True)), [])
        self.assertEqual(self.brain.step(obs(t + 2, camera_ok=True, wheels_allowed=False)), [])
        self.assertEqual(self.brain.step(obs(t + 3)), [])
        self.assertEqual(self.brain.step(obs(t + 4, camera_ok=True)), [('search',)])
        self.assertEqual(self.brain.step(obs(t + 5, camera_ok=True, searching=True)), [])
        self.assertEqual(self.brain.step(obs(t + 6, camera_ok=True)), [])
        self.assertEqual(self.brain.step(obs(t + 7 + self.brain.SEARCH_COOLDOWN, camera_ok=True)), [('search',)])

    def test_low_battery_stops_play_and_roaming(self):
        self.brain.next_idle_at = 1e9
        state = dict(camera_ok=True, connected_cube=True, cube_seen=True, can_explore=True, battery_voltage=3.65)
        actions = [a for t in range(0, 600, 5) for a in self.brain.step(obs(t, **state)) if t >= 15]
        self.assertIn(('react', 'battery_low'), actions)
        self.assertFalse([a for a in actions if a[0] in self.brain.TIRED_SKIPS
                          or a[0] == 'react' and a[1] in self.brain.TIRED_SKIPPED_REACTIONS], actions)

    def test_goes_looking_for_a_connected_cube_out_of_sight(self):
        self.brain.next_idle_at = 1e9
        t = self.brain.CUBE_SEEK_COOLDOWN
        state = dict(camera_ok=True, connected_cube=True)
        self.assertNotIn(('look_for_cube',), self.brain.step(obs(t - 1, **state)))
        self.assertEqual(self.brain.step(obs(t + 1, **state)), [('look_for_cube',)])
        self.assertNotIn(('look_for_cube',), self.brain.step(obs(t + 2, **state)))
        self.assertNotIn(('look_for_cube',), self.brain.step(obs(3 * t, cube_recently_seen=True, **state)))

    def test_idle_life_is_spaced_out(self):
        brain = CompanionBrain(random.Random(2))
        brain.start(0)
        times = []
        for t in range(0, 450):
            for action in brain.step(obs(t, on_charger=t >= 225)):
                if action in (('react', 'bored'), ('react', 'idle_on_charger'), ('react', 'fun')):
                    times.append((t, action))
        gaps = [b[0] - a[0] for a, b in zip(times, times[1:])]
        self.assertTrue(gaps and all(brain.IDLE_MIN <= g <= brain.IDLE_MAX + 1 for g in gaps), times)
        self.assertIn(times[0][1], (('react', 'bored'), ('react', 'fun')))
        self.assertIn(times[-1][1], (('react', 'idle_on_charger'), ('react', 'fun')))


if __name__ == '__main__':
    unittest.main()


class ChargerDecisionTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def test_leaves_the_charger_once_charging_stopped_for_a_while(self):
        self.assertEqual(self.brain.step(obs(1, on_charger=True, charging=True)), [])
        self.assertEqual(self.brain.step(obs(100, on_charger=True, charging=False)), [])
        self.assertEqual(self.brain.step(obs(129, on_charger=True, charging=False)), [])
        # Charging stopped 30 s ago, but not yet the minimum time on the charger.
        self.assertEqual(self.brain.step(obs(131, on_charger=True, charging=False)), [])
        self.assertEqual(self.brain.step(obs(902, on_charger=True, charging=False)), [('leave_charger',)])
        self.assertEqual(self.brain.step(obs(903, on_charger=True, charging=False)), [])     # retry later only

    def test_a_rest_request_keeps_him_on_the_charger_even_when_charged(self):
        on = dict(on_charger=True, charging=False, needs={'repos': .43})
        self.brain.step(obs(1, on_charger=True, charging=True, needs={'repos': .43}))
        self.assertEqual(self.brain.step(obs(100, **on)), [])
        self.assertEqual(self.brain.step(obs(902, rest_requested=True, **on)), [('sleep',)])   # rests instead of leaving
        self.assertEqual(self.brain.step(obs(903, rest_requested=False, **on)), [('leave_charger',)])

    def test_leaves_after_a_long_charge_but_never_without_wheels(self):
        self.assertEqual(self.brain.step(obs(1, on_charger=True, charging=True, wheels_allowed=False)), [])
        self.assertEqual(self.brain.step(obs(3700, on_charger=True, charging=True, wheels_allowed=False)), [])
        self.assertEqual(self.brain.step(obs(3701, on_charger=True, charging=True)), [('leave_charger',)])

    def test_leaves_the_charger_when_called_after_a_minimum_charge(self):
        on = dict(on_charger=True, charging=True)
        self.brain.step(obs(1, **on))
        # Called too early: no exit, and the call is forgotten.
        self.assertNotIn(('leave_charger',), self.brain.step(obs(60, poked=True, **on)))
        self.assertNotIn(('leave_charger',), self.brain.step(obs(122, **on)))
        self.assertEqual(self.brain.step(obs(130, poked=True, **on)), [('leave_charger',)])
        self.assertIn('called', self.brain.reason)

    def test_a_cube_handled_calls_the_robot_off_its_charger(self):
        on = dict(on_charger=True, charging=True)
        self.brain.step(obs(1, **on))
        self.assertEqual(self.brain.step(obs(200, cube_tapped=True, **on)), [('leave_charger',)])

    def test_a_call_waits_for_the_end_of_a_reaction_then_expires(self):
        on = dict(on_charger=True, charging=True)
        self.brain.step(obs(1, **on))
        self.assertEqual(self.brain.step(obs(200, poked=True, busy=True, **on)), [])
        self.assertEqual(self.brain.step(obs(210, **on)), [('leave_charger',)])
        self.assertEqual(self.brain.step(obs(400, poked=True, busy=True, **on)), [])
        self.assertNotIn(('leave_charger',), self.brain.step(obs(431, **on)))

    # Not charging alone no longer means full (2026-11-27: not charging, and 3.73 V once off the charger): a call is
    # answered at once only once the robot charged during this stay and then stopped.
    def test_a_call_is_answered_at_once_when_the_charge_is_over(self):
        self.brain.step(obs(1, on_charger=True, charging=True))
        self.brain.step(obs(20, on_charger=True))
        self.assertEqual(self.brain.step(obs(51, cube_tapped=True, on_charger=True)), [('leave_charger',)])

    def test_not_charging_without_a_charge_seen_is_not_full(self):
        self.brain.step(obs(1, on_charger=True))
        self.assertEqual(self.brain.step(obs(60, cube_tapped=True, on_charger=True)), [('react', 'cube')])
        self.assertIn('charge a little longer', self.brain.reason)
        self.assertEqual(self.brain.step(obs(130, poked=True, on_charger=True)), [('leave_charger',)])

    def test_the_end_of_a_charge_measured_by_the_session_survives_a_restart(self):
        on = dict(on_charger=True, charge_seen=True)
        self.assertEqual(self.brain.step(obs(5, poked=True, charger_for=40, charge_ended_for=31, **on)),
                         [('leave_charger',)])

    def test_a_charge_that_never_started_ends_after_the_long_charge(self):
        self.assertEqual(self.brain.step(obs(1, on_charger=True)), [])
        self.assertEqual(self.brain.step(obs(1000, on_charger=True)), [])
        self.assertEqual(self.brain.step(obs(1802, on_charger=True)), [('leave_charger',)])
        self.assertIn('Long charge', self.brain.reason)

    def test_a_call_too_early_in_a_charge_says_why(self):
        on = dict(on_charger=True, charging=True)
        self.brain.step(obs(1, **on))
        self.assertEqual(self.brain.step(obs(30, cube_tapped=True, **on)), [('react', 'cube')])
        self.assertIn('charge a little longer', self.brain.reason)
        self.assertIn('Cube handled', self.brain.reason)

    def test_the_charge_measured_by_the_session_survives_a_restart(self):
        on = dict(on_charger=True, charging=True)
        self.brain.start(1000)
        self.brain.next_idle_at = 1e9
        self.assertEqual(self.brain.step(obs(1001, cube_tapped=True, charger_for=600, **on)), [('leave_charger',)])

    def test_a_call_that_woke_the_robot_counts_once_it_is_awake(self):
        on = dict(on_charger=True, charging=True)
        self.brain.called(500)
        self.assertEqual(self.brain.step(obs(510, charger_for=480, **on)), [('leave_charger',)])

    def test_a_call_needs_the_wheels_but_is_answered_even_when_annoyed(self):
        on = dict(on_charger=True, charging=True)
        self.brain.step(obs(1, **on))
        self.assertNotIn(('leave_charger',), self.brain.step(obs(200, poked=True, wheels_allowed=False, **on)))
        self.assertEqual(self.brain.step(obs(300, poked=True, mood={'calme': -.8}, **on)), [('leave_charger',)])

    def test_failed_visual_searches_are_spaced_out(self):
        self.brain.step(obs(1))
        starts = [t for t in range(2, 1500) if ('find_charger',) in self.brain.step(
            obs(t, battery_voltage=3.5, can_find_charger=True))]
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        self.assertEqual(gaps[:4], [90, 150, 240, 360])

    def test_unknown_charger_position_triggers_a_visual_search(self):
        self.brain.step(obs(1))
        self.brain.step(obs(2, battery_voltage=3.5, can_find_charger=True))
        self.assertEqual(self.brain.step(obs(12, battery_voltage=3.5, can_find_charger=True)),
                         [('react', 'battery_critical'), ('find_charger',)])
        self.assertIn('looking', self.brain.reason)


class BatteryDecisionTests(unittest.TestCase):
    """2026-11-27: Cozmo left its charger and backed straight onto it again, on a single dip under load."""
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9
        self.home = dict(charger_known=True)

    def recharges(self, t, **kw):
        return ('recharge',) in self.brain.step(obs(t, **self.home, **kw))

    def test_the_filtered_voltage_decides_not_the_raw_one(self):
        self.brain.step(obs(1))
        for t in range(2, 40):
            self.assertFalse(self.recharges(t, battery_voltage=3.5, battery_filtered=3.72))
        self.brain.step(obs(40, battery_filtered=3.5, battery_voltage=3.72, **self.home))
        self.assertTrue(self.recharges(50, battery_filtered=3.5, battery_voltage=3.72))

    def test_a_single_low_reading_does_not_send_it_back(self):
        self.brain.step(obs(1))
        self.assertFalse(self.recharges(2, battery_voltage=3.5))
        self.assertFalse(self.recharges(3, battery_voltage=3.73))
        self.assertFalse(self.recharges(12, battery_voltage=3.5))       # the count started over
        self.assertFalse(self.recharges(21, battery_voltage=3.5))

    def test_a_persistent_critical_voltage_still_sends_it_back(self):
        self.brain.step(obs(1))
        actions = [self.brain.step(obs(t, battery_filtered=3.55, **self.home)) for t in range(2, 20)]
        self.assertIn([('react', 'battery_critical'), ('recharge',)], actions)
        self.assertEqual(actions.index([('react', 'battery_critical'), ('recharge',)]), 10)

    def test_just_after_leaving_only_a_clearly_empty_battery_brings_it_back(self):
        self.brain.step(obs(1))
        for t in range(2, 100):
            self.assertFalse(self.recharges(t, battery_filtered=3.55, off_charger_for=t))
        # Settled: the same voltage is now a real low battery.
        self.assertFalse(self.recharges(130, battery_filtered=3.55, off_charger_for=130))
        self.assertTrue(self.recharges(140, battery_filtered=3.55, off_charger_for=140))

    def test_a_really_empty_battery_brings_it_back_even_just_after_leaving(self):
        self.brain.step(obs(1))
        self.assertFalse(self.recharges(2, battery_filtered=3.45, off_charger_for=2))
        self.assertTrue(self.recharges(12, battery_filtered=3.45, off_charger_for=12))

    def test_stop_and_the_wheels_still_win(self):
        self.brain.step(obs(1))
        self.brain.step(obs(2, battery_filtered=3.45))
        self.assertFalse(self.recharges(12, battery_filtered=3.45, wheels_allowed=False))
        self.brain.stop()
        self.assertEqual(self.brain.step(obs(20, battery_filtered=3.45, **self.home)), [])

    def test_no_tired_talk_on_a_dip_just_after_leaving(self):
        self.brain.step(obs(1))
        for t in range(2, 60):
            self.assertNotIn(('react', 'battery_low'), self.brain.step(obs(t, battery_filtered=3.66, off_charger_for=t)))


class WeakStayTests(unittest.TestCase):
    """Back on the charger for a low battery soon after leaving it: a longer charge, said honestly."""
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9
        self.on = dict(on_charger=True, weak_stay=True)

    def test_a_weak_stay_charges_longer_before_leaving(self):
        self.brain.step(obs(1, charging=True, **self.on))
        self.assertEqual(self.brain.step(obs(100, **self.on)), [])
        self.assertNotIn(('leave_charger',), self.brain.step(obs(1000, **self.on)))
        self.assertEqual(self.brain.step(obs(2702, **self.on)), [('leave_charger',)])

    def test_a_weak_stay_without_end_of_charge_waits_the_longer_timeout(self):
        self.brain.step(obs(1, charging=True, **self.on))
        self.assertNotIn(('leave_charger',), self.brain.step(obs(1900, charging=True, **self.on)))
        self.assertEqual(self.brain.step(obs(5402, charging=True, **self.on)), [('leave_charger',)])

    def test_a_call_during_a_weak_stay_gets_an_honest_reason(self):
        self.brain.step(obs(1, charging=True, **self.on))
        self.brain.step(obs(20, **self.on))
        self.assertEqual(self.brain.step(obs(300, poked=True, **self.on)), [('react', 'poked')])
        self.assertEqual(self.brain.reason, "Touched ; my battery is still low: I'm charging")
        self.assertNotIn('charge a little longer', self.brain.reason)
        self.assertEqual(self.brain.step(obs(905, cube_tapped=True, **self.on)), [('leave_charger',)])
        self.assertIn('called', self.brain.reason)


class ExploreAndSleepTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def test_explores_off_the_charger_when_allowed_and_waits_while_exploring(self):
        self.assertEqual(self.brain.step(obs(20, can_explore=False)), [])
        self.assertEqual(self.brain.step(obs(21, can_explore=True)), [('explore',)])
        self.assertEqual(self.brain.step(obs(22, can_explore=True, exploring=True)), [])
        # A face interrupts the wander.
        actions = self.brain.step(obs(23, can_explore=True, exploring=True, face=True))
        self.assertEqual(actions[0], ('stop_search',))
        self.assertTrue(any(a[0] == 'react' and a[1].startswith('face_') for a in actions))
        # It stays with the person a while before wandering again.
        self.assertNotIn(('explore',), self.brain.step(obs(30, can_explore=True)))
        self.assertIn(('explore',), self.brain.step(obs(200, can_explore=True)))
        # Not on the charger, not without wheels.
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.next_idle_at = 1e9
        self.assertNotIn(('explore',), brain.step(obs(30, can_explore=True, on_charger=True)))
        self.assertNotIn(('explore',), brain.step(obs(31, can_explore=True, wheels_allowed=False)))

    def test_sleeps_while_charging_after_a_quiet_while(self):
        self.brain.step(obs(1, on_charger=True, charging=True))
        self.assertNotIn(('sleep',), self.brain.step(obs(30, on_charger=True, charging=True)))
        self.brain.step(obs(31, on_charger=True, charging=True, poked=True))      # touched: later
        self.assertNotIn(('sleep',), self.brain.step(obs(60, on_charger=True, charging=True)))
        self.assertEqual(self.brain.step(obs(80, on_charger=True, charging=True)), [('sleep',)])
        self.brain.woke(100)
        self.assertNotIn(('sleep',), self.brain.step(obs(120, on_charger=True, charging=True)))
        self.assertEqual(self.brain.step(obs(150, on_charger=True, charging=True)), [('sleep',)])

    def test_no_sleep_once_charged(self):
        self.brain.step(obs(1, on_charger=True, charging=False))
        for t in range(2, 100, 5):
            self.assertNotIn(('sleep',), self.brain.step(obs(t, on_charger=True, charging=False,
                                                             wheels_allowed=False)))


class FaceVarietyTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(4))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def test_face_reactions_vary_and_never_repeat_back_to_back(self):
        modes, t = [], 1.0
        for _ in range(12):
            actions = self.brain.step(obs(t, face=True, camera_ok=True))
            modes.append(next(a[1] for a in actions if a[0] == 'react'))
            t += CompanionBrain.GREETING_COOLDOWN + 1
        self.assertEqual(set(modes), {'face_greet', 'face_track', 'face_play'})
        self.assertTrue(all(a != b for a, b in zip(modes, modes[1:])))
        tracks = [a for a in self.brain.step(obs(t, face=True)) if a[0] == 'track_face']
        for a in tracks:
            self.assertTrue(CompanionBrain.TRACK_MIN <= a[1] <= CompanionBrain.TRACK_MAX)

    def test_calls_back_someone_who_left_a_few_times_only(self):
        self.brain.step(obs(1, face=True, camera_ok=True))
        self.assertEqual(self.brain.step(obs(10, camera_ok=True)), [])           # too soon
        calls = [t for t in range(21, 400, 5) if ('react', 'attention') in self.brain.step(obs(t, camera_ok=True))]
        self.assertEqual(len(calls), CompanionBrain.MAX_ATTENTION)
        self.assertTrue(all(t <= 1 + CompanionBrain.ATTENTION_WINDOW for t in calls))
        self.assertTrue(all(b - a >= CompanionBrain.ATTENTION_COOLDOWN for a, b in zip(calls, calls[1:])))
        # Without the camera nobody can be missed.
        brain = CompanionBrain(random.Random(4))
        brain.start(0)
        brain.next_idle_at = 1e9
        brain.step(obs(1, face=True))
        self.assertNotIn(('react', 'attention'), brain.step(obs(30)))


class TooCloseTests(unittest.TestCase):
    def test_too_close_reactions_vary_and_only_back_away_when_free_to_move(self):
        brain = CompanionBrain(random.Random(5))
        brain.start(0)
        brain.next_idle_at = 1e9
        modes, backs, t = [], 0, 1.0
        for _ in range(10):
            actions = brain.step(obs(t, face=True, face_close=True, camera_ok=True))
            react = next(a[1] for a in actions if a[0] == 'react')
            self.assertTrue(react.startswith('too_close_'))
            self.assertNotIn(('react', 'face_greet'), actions)
            modes.append(react)
            backs += ('back_away',) in actions
            self.assertEqual(('back_away',) in actions, react == 'too_close_scared')
            t += CompanionBrain.CLOSE_COOLDOWN + 1
        self.assertEqual(len(set(modes)), 3)
        self.assertTrue(all(a != b for a, b in zip(modes, modes[1:])))
        self.assertGreater(backs, 0)
        # On the charger or without wheels: no backing away.
        for kw in ({'on_charger': True}, {'wheels_allowed': False}):
            brain = CompanionBrain(random.Random(5))
            brain.start(0)
            brain.next_idle_at = 1e9
            for k in range(6):
                self.assertNotIn(('back_away',), brain.step(obs(1 + 13 * k, face=True, face_close=True, **kw)))


class CubeDecisionTests(unittest.TestCase):
    def test_cube_in_view_starts_a_game_off_the_charger_and_waits_for_it(self):
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.next_idle_at = 1e9
        self.assertEqual(brain.step(obs(1, cube_seen=True)), [('react', 'cube_seen'), ('play_cube',)])
        self.assertEqual(brain.step(obs(2, cube_seen=True, cube_playing=True, face=True)), [])
        self.assertEqual(brain.step(obs(10, cube_seen=True)), [])                 # cooldown
        self.assertEqual(brain.step(obs(95, cube_seen=True)), [('react', 'cube_seen'), ('play_cube',)])
        on_charger = CompanionBrain(random.Random(1))
        on_charger.start(0)
        on_charger.next_idle_at = 1e9
        self.assertEqual(on_charger.step(obs(1, cube_seen=True, on_charger=True)), [('react', 'cube_seen')])


class CubeSearchDecisionTests(unittest.TestCase):
    def test_cube_moved_out_of_view_is_looked_for(self):
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.next_idle_at = 1e9
        self.assertEqual(brain.step(obs(1, cube_tapped=True, camera_ok=True)),
                         [('react', 'cube'), ('look_for_cube',)])
        self.assertEqual(brain.step(obs(10, cube_tapped=True, camera_ok=True, cube_recently_seen=True)),
                         [('react', 'cube')])
        docked = CompanionBrain(random.Random(1))
        docked.start(0)
        docked.next_idle_at = 1e9
        docked.step(obs(0.5, on_charger=True, charging=True))
        self.assertEqual(docked.step(obs(1, cube_tapped=True, camera_ok=True, on_charger=True, charging=True)),
                         [('react', 'cube')])


class CubeTakenAgainTests(unittest.TestCase):
    def decide(self, taken):
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.next_idle_at = 1e9
        return brain, brain.step(obs(1, cube_tapped=True, cube_taken=taken, camera_ok=True, wheels_allowed=True))

    def test_first_time_is_as_before(self):
        brain, actions = self.decide(1)
        self.assertEqual(actions, [('react', 'cube'), ('look_for_cube',)])
        self.assertEqual(brain.reason, 'Cube handled')

    def test_again_says_so_and_still_looks_for_it(self):
        brain, actions = self.decide(3)
        self.assertEqual(actions, [('react', 'cube_again'), ('look_for_cube',)])
        self.assertEqual(brain.reason, 'My cube has already been taken 3 times this week')


class LyingWaverTests(unittest.TestCase):
    def test_wavering_between_lying_positions_does_not_spam_reactions(self):
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.next_idle_at = 1e9
        reacts = []
        for k in range(20):          # nose, side, nose, side… every half second
            orientation = 'on_face' if k % 2 == 0 else 'on_left'
            reacts += [a for a in brain.step(obs(1 + k * .5, orientation=orientation)) if a[0] == 'react']
        self.assertLessEqual(len(reacts), 4)


class BodyDiscoveryDecisionTests(unittest.TestCase):
    def brain(self):
        brain = CompanionBrain(random.Random(1))
        brain.start(0)
        brain.next_idle_at = 1e9
        return brain

    def test_first_days_calm_daytime_proposes_body_discovery(self):
        brain = self.brain()
        self.assertEqual(brain.step(obs(1, stage='bebe', body_discovery_ready=True)), [('discover_body',)])
        self.assertEqual(brain.reason, "I'm discovering my head and arm")
        self.assertEqual(brain.step(obs(2, stage='bebe', body_discovery_ready=True)), [])

    def test_neutral_inputs_and_physical_events_keep_their_decisions(self):
        base = dict(stage='bebe', body_discovery_ready=True)
        for change in ({'stage': 'adulte'}, {'body_discovery_ready': False}, {'cliff': True},
                       {'busy': True}, {'day_phase': 'nuit'}, {'quiet': True}):
            context = {**base, **change}
            self.assertNotIn(('discover_body',), self.brain().step(obs(1, **context)))
        self.assertEqual(self.brain().step(obs(1, **base, picked_up=True)), [('react', 'picked_up')])
        self.assertEqual(self.brain().step(obs(1, **base, gesture='stop')), [('hand_stop',)])
