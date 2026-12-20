import unittest
from copy import deepcopy
from dataclasses import replace
from itertools import repeat
from unittest.mock import patch

from cozmonaute import world_brief
from cozmonaute.needs import NEEDS
from cozmonaute.world_brief import Observation
from cozmonaute.moods import MOODS
from cozmonaute.world_model import CUBES, CubeWorld
from cozmonaute.world_brief import MAX_BRIEF_BYTES, brief_key, build_world_brief, canonical_json


class WorldBriefTests(unittest.TestCase):
    def setUp(self):
        self.obs = Observation(600, True, camera_ok=True, mood={'calme': .214}, needs={'jeu': .651})
        self.world = CubeWorld()
        self.world.seen(CUBES[0], (210, 0), 1, 211, 599)

    def test_cache_and_purity(self):
        rows = [{'goal': 'react', 'context': {'face': True}}]
        before = deepcopy((self.obs, self.world.snapshot(600), rows))
        with patch('cozmonaute.world_model._', side_effect=AssertionError):
            brief = build_world_brief(self.obs, self.world, outcomes=rows)
            again = build_world_brief(self.obs, self.world, outcomes=iter(rows))
        self.assertEqual(before, (self.obs, self.world.snapshot(600), rows))
        self.assertEqual(brief, again)
        self.world.cubes[CUBES[0]].distance_mm = 212
        obs = replace(self.obs, now=600.1, mood={'calme': .211}, needs={'jeu': .652})
        jitter = build_world_brief(obs, self.world, outcomes=rows)
        self.assertEqual(brief, jitter)
        self.assertEqual(canonical_json(brief), canonical_json(jitter))
        self.assertEqual(brief_key(brief), brief_key(jitter))
        obs = replace(obs, cliff=True)
        self.assertNotEqual(brief_key(brief), brief_key(build_world_brief(obs, self.world, outcomes=rows)))

    def test_cube_evidence(self):
        self.world.seen(CUBES[1], (20, 0), 1, 20, 301)
        self.world.connection(CUBES[0], True)
        self.world.stopped(CUBES[0], 599)
        self.world.up_axis(CUBES[0], 'XPositive', 599)
        fresh, old, missing = build_world_brief(self.obs, self.world)['cubes']
        self.assertEqual(fresh['state'], dict(value='observed', freshness='recent', confidence=.7, age_s=1))
        self.assertEqual(fresh['distance_mm']['value'], 210)
        self.assertEqual(fresh['uncertainty_mm']['value'], 20)
        self.assertTrue(fresh['connected']['value'])
        self.assertTrue(fresh['at_rest']['value'])
        self.assertEqual(fresh['up_axis']['freshness'], 'historical')
        self.assertEqual(old['state'], dict(value='known', freshness='stale', confidence=.4, age_s=300))
        self.assertIsNone(old['distance_mm']['value'])
        self.assertEqual(missing['state']['value'], 'unknown')
        self.assertEqual(missing['state']['freshness'], 'unknown')
        self.world.moved(CUBES[1], 599)
        moved = build_world_brief(self.obs, self.world)['cubes'][1]
        self.assertEqual(moved['state']['value'], 'displaced')
        self.assertTrue(moved['moved_since_seen']['value'])
        self.assertIsNone(moved['distance_mm']['value'])

    def test_frame_and_restore(self):
        self.world.restore(CUBES[1], dict(x=1, y=2, vu_a=10, deplace=False), 600, 3610)
        self.obs = replace(self.obs, frame_lost=True)
        brief = build_world_brief(self.obs, self.world)
        self.assertEqual(brief['place']['frame']['value'], 'lost')
        self.assertIsNone(brief['cubes'][0]['distance_mm']['value'])
        self.assertEqual(brief['cubes'][1]['state']['age_s'], 3600)
        self.assertEqual(brief['cubes'][1]['state']['freshness'], 'stale')
        self.obs = replace(self.obs, frame_lost=False)
        self.world.frame_lost(600)
        recent, stale, _ = build_world_brief(self.obs, self.world)['cubes']
        for cube, freshness in ((recent, 'recent'), (stale, 'stale')):
            self.assertEqual(cube['state']['value'], 'known')
            self.assertEqual(cube['state']['freshness'], freshness)
            self.assertNotIn('uncertainty_mm', cube)
            self.assertFalse(cube['moved_since_seen']['value'])
            self.assertEqual(cube['distance_mm'], dict(value=None, freshness='unknown', age_s=None, confidence=0.0))
        self.world.start_relocalisation()
        self.assertEqual(build_world_brief(self.obs, self.world)['place']['frame']['value'], 'relocalising')

    def test_missing_sources(self):
        brief = build_world_brief(Observation(0, False))
        self.assertEqual(brief['cubes'], [])
        for key, field in brief['body'].items():
            if key in ('link_ok', 'camera_ok'):
                self.assertEqual(field['freshness'], 'current')
                self.assertIs(field['value'], False)
            else:
                self.assertEqual(field, dict(value=None, freshness='unknown', confidence=0, age_s=None))
        for key in ('face_present', 'face_close', 'faces', 'people'):
            field = brief['people'][key]
            self.assertIsNone(field['value'])
            self.assertEqual(field['freshness'], 'unknown')
        self.assertEqual(set(brief['place']), {'frame', 'charger_known'})

    def test_link_and_camera_loss_preserve_recent_sighting_and_local_memory(self):
        for link in (False, None):
            obs = replace(self.obs, link_ok=link, camera_ok=False, charger_known=True, known_people=3,
                          face=True, face_close=True, faces=1, people=(('A', 2, None),))
            brief = build_world_brief(obs, self.world)
            for field in brief['place'].values():
                self.assertEqual(field, dict(value=None, freshness='unknown', confidence=0, age_s=None))
            cube = brief['cubes'][0]
            self.assertEqual(cube['state'], dict(value='observed', freshness='recent', confidence=.7, age_s=1))
            self.assertIsNone(cube['connected']['value'])
            self.assertEqual(brief['people']['known_people'],
                             dict(value=3, freshness='current', confidence=.7, age_s=0))
            for key in ('face_present', 'face_close', 'faces', 'people'):
                self.assertEqual(brief['people'][key]['freshness'], 'unknown')

    def test_cube_age_before_rounding(self):
        for state in ('known', 'displaced'):
            if state == 'displaced':
                self.world.moved(CUBES[0], 604)
            for age, freshness, confidence in ((10, 'recent', .7), (60, 'recent', .7), (60.1, 'stale', .4)):
                cube = build_world_brief(replace(self.obs, now=599 + age), self.world)['cubes'][0]
                self.assertEqual(cube['state'], dict(value=state, freshness=freshness,
                                                     confidence=confidence, age_s=round(age)))

    def test_uncertainty(self):
        name = CUBES[0]
        self.world.odometry(100)
        self.assertEqual(self.world.uncertainty_mm(name), 26)
        self.assertEqual(self.world.where(name, 600)['incertitude_mm'], 26)
        for invalid in (None, float('nan'), float('inf'), 10**1000):
            self.world.cubes[name].driven_at_seen = invalid
            self.assertIsNone(self.world.uncertainty_mm(name))
            self.assertIsNone(self.world.where(name, 600)['incertitude_mm'])

    def test_scan_limits(self):
        rows = [None] * 45 + [dict(goal='react')] * 6
        people = [None] * 12 + [('A', 2)] * 5
        for skip, count in ((0, 5), (1, 4)):
            obs = replace(self.obs, people=[()] * skip + people)
            brief = build_world_brief(obs, outcomes=[{}] * skip + rows)
            self.assertEqual(len(brief['outcomes']), count)
            self.assertEqual(len(brief['people']['people']['value']), count - 1)
        self.assertEqual(build_world_brief(self.obs, outcomes=repeat(None))['outcomes'], [])

    def test_impossible_budget(self):
        with patch.object(world_brief, 'MAX_BRIEF_BYTES', 1), self.assertRaises(RuntimeError):
            build_world_brief(self.obs, self.world, outcomes=[dict(goal='react')])

    def test_privacy(self):
        name = 'PrivatePerson' * 5
        obs = replace(self.obs, people=((name, 10000, 'private_game'),) * 10, world_change=name,
                      mood_cause={'calme': name}, recall={name: name}, sign=name, colour_found=name,
                      orientation=name, stage=name, day_phase=name)
        brief = build_world_brief(obs)
        self.assertNotIn('PrivatePerson', canonical_json(brief))
        self.assertEqual(len(brief['people']['people']['value']), 4)
        shared = build_world_brief(obs, include_names=True)
        first = shared['people']['people']['value'][0]
        self.assertEqual(first['name']['value'], name[:32])
        self.assertEqual(first['visits']['value'], 9999)
        self.assertNotIn('private_game', canonical_json(shared))
        self.assertNotIn(name, canonical_json(shared))

    def test_outcomes(self):
        data = dict(goal='react', reaction='hello', predicted='dispatched', observed='stopped',
                    status='interrupted', cause='stop', duration_s=2.37,
                    context=dict(face=True, cube_taken=2, cliff='yes', extra='private'))
        rows = [{'a': '2026-12-10', 'donnees': data},
                dict(goal='look_for_cube', ended_ago_s=123, cause='private text', status='bogus',
                     predicted='x' * 33, reaction=[], observed='UPPER')]
        brief = build_world_brief(self.obs, outcomes=rows)
        first, second = brief['outcomes']
        self.assertEqual(first['duration_s']['value'], 2.4)
        self.assertEqual(first['context'], dict(value=dict(face=True, cube_taken=2),
                                                freshness='historical', age_s=None, confidence=0.7))
        self.assertEqual(brief['last_goal'], dict(value='react', freshness='historical', age_s=None, confidence=.7))
        self.assertEqual(brief['last_outcome']['value'], 'interrupted')
        self.assertEqual(second['goal']['age_s'], 120)
        unknown = dict(value=None, freshness='unknown', age_s=None, confidence=0.0)
        for key in ('cause', 'status', 'predicted', 'reaction', 'observed'):
            self.assertEqual(second[key], unknown)
        malformed = build_world_brief(self.obs, outcomes=[dict(rows[1], goal='BAD'), data])
        self.assertEqual(malformed['outcomes'][0]['goal'], unknown)
        self.assertEqual(malformed['last_goal'], unknown)
        self.assertEqual(malformed['last_outcome'], unknown)
        self.assertNotIn('2026', canonical_json(brief))
        self.assertNotIn('private', canonical_json(brief))
        records = build_world_brief(self.obs, outcomes=({'goal': str(i)} for i in range(100)))['outcomes']
        self.assertEqual([r['goal']['value'] for r in records], list('01234'))

    def test_levels(self):
        self.assertEqual(world_brief.MOODS, MOODS)
        base = build_world_brief(self.obs)['self']
        self.assertEqual(base['moods']['calme']['value'], .21)
        self.assertEqual(base['needs']['jeu']['value'], .65)
        other = build_world_brief(self.obs, moods=dict(calme=-3, confiance=7, sociabilite=float('nan'), other=2),
                                  needs=dict(jeu=-1, repos=2, entretien='private'))['self']
        self.assertNotIn('other', other['moods'])
        self.assertEqual(other['moods']['calme']['value'], -1)
        self.assertEqual(other['moods']['confiance']['value'], 1)
        self.assertEqual(other['moods']['sociabilite']['freshness'], 'unknown')
        self.assertEqual(other['needs']['jeu']['value'], 0)
        self.assertEqual(other['needs']['repos']['value'], 1)
        self.assertIsNone(other['needs']['entretien']['value'])

    def test_battery(self):
        for voltage, band in ((3.59, 'critical'), (3.6, 'low'), (3.69, 'low'), (3.7, 'ok')):
            obs = replace(self.obs, battery_voltage=voltage)
            self.assertEqual(build_world_brief(obs)['body']['battery']['value'], band)
        obs = replace(self.obs, battery_filtered=3.5)
        self.assertEqual(build_world_brief(obs)['body']['battery']['value'], 'critical')
        obs = replace(obs, on_charger=True, charging=True)
        body = build_world_brief(obs)['body']
        self.assertIsNone(body['battery']['value'])
        self.assertTrue(body['charging']['value'])

    def test_hostile_bound(self):
        huge = '😃' * 10000
        obs = replace(self.obs, people=[(huge, 10**1000, huge)] * 10000, faces=10**1000,
                      mood=dict.fromkeys(MOODS, -.99), needs=dict.fromkeys(NEEDS, .99),
                      orientation='upside_down', relocalising=True, battery_voltage=float('inf'))
        row = dict(goal='x' * 32, status='interrupted', reaction='r' * 32, cause='c' * 32, predicted=huge,
                   observed=huge, duration_s=1e300, age_s=1e300, context={'cube_taken': 1e300})
        for name in CUBES:
            self.world.seen(name, (1, 2), 1, 1e300, -1e300)
            self.world.up_axis(name, 'ZPositive', 10)
            self.world.stopped(name, 11)
        for world in (None, self.world):
            brief = build_world_brief(obs, world, outcomes=[row] * 10000, include_names=True)
            self.assertLessEqual(len(canonical_json(brief).encode()), MAX_BRIEF_BYTES)
            self.assertEqual(brief['last_goal']['value'], 'x' * 32)
            self.assertLess(len(brief['outcomes']), 5)
        self.world.connection(CUBES[0], True)
        self.world.cubes[CUBES[0]].seen_at = 601
        self.world.cubes[CUBES[1]].seen_at = float('nan')
        brief = build_world_brief(self.obs, self.world, outcomes=[None, {'donnees': []}, {}], moods=[], needs=7)
        self.assertEqual(brief['outcomes'], [])
        cube = brief['cubes'][0]
        self.assertEqual(cube['state'], dict(value='unknown', freshness='unknown', confidence=0, age_s=None))
        self.assertIsNone(cube['distance_mm']['value'])
        self.assertNotIn('moved_since_seen', cube)
        self.assertNotIn('uncertainty_mm', cube)
        self.assertTrue(cube['connected']['value'])
        self.assertEqual(cube['up_axis']['value'], 'ZPositive')
        self.assertEqual(brief['cubes'][1]['state']['freshness'], 'unknown')

    def test_realistic_full_brief(self):
        obs = replace(self.obs, people=(('A', 3, None), ('B', 2, None)), faces=2, face=True,
                      known_people=2, charger_known=True, mood=dict.fromkeys(MOODS, .42),
                      needs=dict.fromkeys(NEEDS, .52))
        for name in CUBES:
            self.world.seen(name, (210, 0), 1, 210, 599)
            self.world.connection(name, True)
        context = dict(face=True, cube_seen_recently=True, cube_taken=0, cliff=False,
                       on_charger=False, charger_known=True)
        rows = [dict(goal='react', reaction=reaction, predicted='dispatched', observed='dispatched',
                     status='success', cause='done', duration_s=2.3, context=context)
                for reaction in ('hello', 'attention', 'happy', 'hello', 'attention')]
        brief = build_world_brief(obs, self.world, outcomes=rows)
        self.assertEqual(MAX_BRIEF_BYTES, 8192)
        self.assertLessEqual(len(canonical_json(brief).encode()), MAX_BRIEF_BYTES)
        self.assertEqual(len(brief['people']['people']['value']), 2)
        self.assertEqual([{k: v['value'] for k, v in record.items()} for record in brief['outcomes']], rows)
        self.assertEqual(brief['last_goal'], brief['outcomes'][0]['goal'])
        self.assertEqual(brief['last_outcome'], brief['outcomes'][0]['status'])

    def test_budget_keeps_newest_first_and_preserves_metadata(self):
        rows = [dict(goal=f'goal_{i}', status='success', predicted='dispatched', cause='done',
                     observed='done', duration_s=12, context=dict(face=False, cliff=True)) for i in range(5)]
        with patch.object(world_brief, 'MAX_BRIEF_BYTES', 4096):
            brief = build_world_brief(self.obs, self.world, outcomes=rows)
        kept = brief['outcomes']
        self.assertTrue(0 < len(kept) < 5)
        self.assertEqual([record['goal']['value'] for record in kept], [r['goal'] for r in rows[:len(kept)]])
        self.assertEqual(brief['last_goal'], kept[0]['goal'])
        self.assertEqual(brief['last_outcome'], kept[0]['status'])

        def check_fields(node):
            if isinstance(node, list):
                for item in node:
                    check_fields(item)
            elif 'value' in node:
                self.assertEqual(set(node), {'value', 'freshness', 'age_s', 'confidence'})
                self.assertIn(node['confidence'], (0, .4, .7, 1))
                if isinstance(node['value'], list):
                    check_fields(node['value'])
            else:
                for child in node.values():
                    check_fields(child)

        check_fields({key: value for key, value in brief.items() if key != 'version'})

    def test_history_clamps_and_ignores_row_age(self):
        rows = [{'age_s': 900, 'donnees': dict(goal='sleep', duration_s=1e300)},
                dict(goal='react', duration_s=-1, age_s=-20, context={'face': 1, 'cube_taken': 10**1000})]
        first, second = build_world_brief(self.obs, outcomes=rows)['outcomes']
        self.assertIsNone(first['goal']['age_s'])
        self.assertEqual(first['duration_s']['value'], 86400)
        self.assertEqual(second['duration_s']['value'], 0)
        self.assertEqual(second['goal']['age_s'], 0)
        self.assertEqual(second['goal']['freshness'], 'historical')
        self.assertNotIn('face', second['context']['value'])
        self.assertEqual(second['context']['value']['cube_taken'], 9999)
