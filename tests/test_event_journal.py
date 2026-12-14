from concurrent.futures import ThreadPoolExecutor
import unittest

from cozmonaute.event_journal import EventJournal, Level


class EventJournalTests(unittest.TestCase):
    def test_category_nodes_inherit_at_creation_and_keep_their_own_threshold(self):
        journal = EventJournal(local_minimum=Level.INFO)
        journal.set_level('robot.camera.frame', Level.ERROR)
        self.assertEqual(journal.get_level('robot.camera.other'), Level.INFO)
        journal.set_level('robot', Level.WARN)
        self.assertEqual(journal.get_level('robot.other'), Level.WARN)
        self.assertEqual(journal.get_level('robot.camera.other'), Level.INFO)
        self.assertEqual(journal.get_level('robot.camera.frame.extra'), Level.ERROR)
        self.assertEqual(journal.get_level('robotic'), Level.INFO)
        self.assertFalse(journal.enabled('robot.other', Level.EVENT))
        self.assertTrue(journal.enabled('robot.other', Level.WARN))
        journal.clear_levels()
        self.assertEqual(journal.get_level('robot.camera.frame'), Level.OFF)
        self.assertFalse(journal.enabled('robot', Level.ERROR))

    def test_empty_and_trailing_category_segments_match_delimiter_behavior(self):
        journal = EventJournal(local_minimum=Level.OFF)
        journal.set_level('', Level.INFO)
        journal.set_level('a..b.', Level.WARN)
        self.assertEqual(journal.get_level('a..b'), Level.WARN)
        self.assertEqual(journal.get_level('a..other'), Level.INFO)
        journal.set_level('.', Level.DEBUG)
        self.assertEqual(journal.get_level('.child'), Level.DEBUG)
        self.assertEqual(journal.get_level('child'), Level.INFO)

    def test_routes_admit_if_any_threshold_passes_and_network_mask_keeps_local_events(self):
        journal = EventJournal(local_minimum=Level.OFF)
        self.assertFalse(journal.enabled('fixture', Level.DEBUG))
        journal.configure_routes(remote_minimum=Level.INFO, game_minimum=Level.ERROR)
        journal.disable_network(2)
        self.assertTrue(journal.info('fixture', 'local text'))
        self.assertFalse(journal.debug('fixture', 'filtered'))
        journal.configure_routes(remote_minimum=Level.OFF, game_minimum=Level.DEBUG)
        self.assertTrue(journal.debug('fixture', 'admitted'))

    def test_reason_masks_are_idempotent_and_clear_only_selected_bits(self):
        journal = EventJournal()
        journal.disable_network(1)
        journal.disable_network(2)
        journal.disable_network(1)
        self.assertEqual(journal.networking_disabled, 3)
        journal.enable_network(1)
        self.assertEqual(journal.networking_disabled, 2)
        journal.enable_network(4)
        self.assertEqual(journal.networking_disabled, 2)
        journal.enable_network(2)
        self.assertEqual(journal.networking_disabled, 0)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(journal.disable_network, [1 << bit for bit in range(32)]))
        self.assertEqual(journal.networking_disabled, 0xffffffff)

    def test_global_values_are_captured_per_event_and_removal_is_explicit(self):
        journal = EventJournal(clock=lambda: 12.5)
        journal.set_global('activity', 'one')
        journal.event('fixture', 'first')
        journal.set_global('activity', 'two')
        journal.event('fixture', 'second')
        journal.set_global('activity', '')
        journal.set_global('missing', None)
        self.assertEqual(journal.get_globals(), {})
        records = journal.records()
        self.assertEqual([r['globals'] for r in records], [{'activity': 'one'}, {'activity': 'two'}])
        self.assertEqual(records[0]['at'], 12.5)
        records[0]['globals']['activity'] = 'modified'
        self.assertEqual(journal.records()[0]['globals'], {'activity': 'one'})

    def test_severity_wrappers_format_only_admitted_events_and_bound_utf8_records(self):
        journal = EventJournal(capacity=3, local_minimum=Level.DEBUG)
        for name in ('debug', 'info', 'event', 'warn', 'error'):
            self.assertTrue(getattr(journal, name)('fixture', '%s %d', name, 2))
        self.assertEqual([r['level'] for r in journal.records()], [2, 3, 4])
        journal.error('fixture', 'é' * 3000)
        record = journal.records()[-1]
        self.assertTrue(record['truncated'])
        self.assertEqual(len(record['message'].encode()), 4096)
        journal.set_level('', Level.ERROR)

        class Unformattable:
            def __str__(self):
                raise AssertionError('Filtered message was formatted')

        self.assertFalse(journal.debug('fixture', '%s', Unformattable()))

    def test_closing_during_formatting_prevents_append_and_close_is_idempotent(self):
        journal = EventJournal()

        class Closing:
            def __str__(self):
                journal.close()
                return 'closed'

        self.assertFalse(journal.event('fixture', '%s', Closing()))
        self.assertEqual(journal.records(), [])
        self.assertFalse(journal.event('fixture', 'after close'))
        journal.close()
        self.assertEqual(journal.networking_disabled, 0xffffffff)
        with self.assertRaisesRegex(ValueError, 'closed'):
            journal.set_global('key', 'value')

    def test_limit_failures_leave_configuration_and_records_consistent(self):
        journal = EventJournal()
        journal.MAX_CATEGORY_NODES = 2
        with self.assertRaisesRegex(ValueError, 'tree limit'):
            journal.set_level('one.two', Level.DEBUG)
        self.assertEqual(journal.get_level('one'), Level.EVENT)
        self.assertEqual(journal._nodes, 1)
        for key in range(journal.MAX_GLOBALS):
            journal.set_global(str(key), 'value')
        with self.assertRaisesRegex(ValueError, 'metadata limit'):
            journal.set_global('extra', 'value')
        self.assertEqual(len(journal.get_globals()), journal.MAX_GLOBALS)
        for reason in (-1, 2**32, True, '1'):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                journal.disable_network(reason)
        self.assertEqual(journal.networking_disabled, 0)
        for value in (float('nan'), 10**1000):
            invalid_clock = EventJournal(clock=lambda: value)
            with self.assertRaisesRegex(ValueError, 'Finite'):
                invalid_clock.event('fixture', 'message')
            self.assertEqual(invalid_clock.records(), [])


class RobotJournalIntegrationTests(unittest.TestCase):
    def test_session_uses_journal_and_diagnostic_omits_records_and_global_values(self):
        from cozmonaute.robot import RobotSession
        import json
        session = RobotSession()
        try:
            session.event_journal.set_global('fixture', 'PRIVATE_GLOBAL')
            session._event('PRIVATE_EVENT')
            self.assertIs(session.events, session.event_journal.events)
            self.assertEqual(session.status()['events'][-1]['message'], 'PRIVATE_EVENT')
            diagnostic = json.dumps(session.diagnostics())
            self.assertNotIn('PRIVATE_EVENT', diagnostic)
            self.assertNotIn('PRIVATE_GLOBAL', diagnostic)
        finally:
            session.close()
