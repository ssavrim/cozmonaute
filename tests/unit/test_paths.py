import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cozmonaute import paths
from cozmonaute.paths import migrate_legacy_path


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        paths._warned.clear()

    def test_directory_is_moved(self):
        legacy, new = self.root / 'old' / 'd', self.root / 'share' / 'n' / 'd'
        legacy.mkdir(parents=True)
        (legacy / 'a.txt').write_text('x')
        self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertFalse(legacy.exists())
        self.assertEqual((new / 'a.txt').read_text(), 'x')

    def test_file_is_moved(self):
        legacy, new = self.root / 'old.json', self.root / 'sub' / 'new.json'
        legacy.write_text('{}')
        self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertFalse(legacy.exists())
        self.assertEqual(new.read_text(), '{}')

    def test_both_exist_left_untouched_with_warning(self):
        legacy, new = self.root / 'old', self.root / 'new'
        for folder, text in ((legacy, 'old'), (new, 'new')):
            folder.mkdir()
            (folder / 'f').write_text(text)
        with self.assertLogs('cozmonaute.paths', logging.WARNING):
            self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertEqual((legacy / 'f').read_text(), 'old')
        self.assertEqual((new / 'f').read_text(), 'new')

    def test_neither_exists_creates_nothing(self):
        legacy, new = self.root / 'old', self.root / 'a' / 'new'
        self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertFalse(new.parent.exists())

    def test_both_exist_files_untouched_with_warning(self):
        legacy, new = self.root / 'old.json', self.root / 'new.json'
        legacy.write_text('old')
        new.write_text('new')
        with self.assertLogs('cozmonaute.paths', logging.WARNING):
            self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertEqual((legacy.read_text(), new.read_text()), ('old', 'new'))

    def test_rename_failure_keeps_legacy(self):
        legacy, new = self.root / 'old', self.root / 'new'
        legacy.mkdir()
        (legacy / 'f').write_text('1')
        with patch('cozmonaute.paths._renameat2_noreplace', return_value=False), \
                patch('os.rename', side_effect=OSError('cross-device')), \
                self.assertLogs('cozmonaute.paths', logging.WARNING) as logs:
            self.assertEqual(migrate_legacy_path(legacy, new), legacy)
            self.assertEqual(migrate_legacy_path(legacy, new), legacy)
        self.assertEqual(len(logs.records), 1)  # deduplicated
        self.assertEqual((legacy / 'f').read_text(), '1')
        self.assertFalse(new.exists())

    def test_mkdir_failure_returns_legacy(self):
        legacy, new = self.root / 'old.json', self.root / 'a' / 'new.json'
        legacy.write_text('1')
        with patch.object(Path, 'mkdir', side_effect=PermissionError('no')), \
                self.assertLogs('cozmonaute.paths', logging.WARNING):
            self.assertEqual(migrate_legacy_path(legacy, new), legacy)
        self.assertTrue(legacy.exists())

    def test_destination_created_during_migration_is_not_overwritten(self):
        legacy, new = self.root / 'old.json', self.root / 'new.json'
        legacy.write_text('old')
        real_exists = paths._exists
        calls = []

        def racing_exists(path):
            result = real_exists(path)
            if Path(path) == new and not calls:
                calls.append(1)  # first check sees nothing, then another process creates it
                new.write_text('theirs')
            return result
        with patch('cozmonaute.paths._exists', side_effect=racing_exists):
            self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertEqual(new.read_text(), 'theirs')
        self.assertEqual(legacy.read_text(), 'old')

    def test_directory_destination_created_during_migration_is_not_replaced(self):
        legacy, new = self.root / 'old', self.root / 'new'
        legacy.mkdir()
        (legacy / 'f').write_text('old')
        new.mkdir()  # empty directory: plain rename would replace it
        hidden = iter([True])  # the first existence check misses the directory created "just after"

        def exists(path):
            return False if Path(path) == new and next(hidden, False) else os.path.lexists(path)
        with patch('cozmonaute.paths._exists', side_effect=exists):
            self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertEqual((legacy / 'f').read_text(), 'old')
        self.assertEqual(list(new.iterdir()), [])

    def test_legacy_vanished_during_migration_returns_new(self):
        legacy, new = self.root / 'old', self.root / 'new'
        legacy.mkdir()

        def lose_race(src, dst):
            new.mkdir()
            legacy.rmdir()
            raise FileNotFoundError(2, 'gone')
        with patch('cozmonaute.paths._move_no_replace', side_effect=lose_race):
            self.assertEqual(migrate_legacy_path(legacy, new), new)

    def test_second_legacy_candidate_used_and_other_warned(self):
        first, second, new = self.root / 'a', self.root / 'b', self.root / 'new'
        second.mkdir()
        (second / 'f').write_text('2')
        self.assertEqual(migrate_legacy_path(first, new, second), new)
        self.assertEqual((new / 'f').read_text(), '2')
        first.mkdir()
        first_new = self.root / 'new2'
        second.mkdir()
        with self.assertLogs('cozmonaute.paths', logging.WARNING):
            self.assertEqual(migrate_legacy_path(first, first_new, second), first_new)
        self.assertTrue(second.exists())
        self.assertFalse(first.exists())

    def test_symlink_is_moved_as_a_link_not_followed(self):
        target = self.root / 'elsewhere'
        target.mkdir()
        (target / 'f').write_text('1')
        legacy, new = self.root / 'old', self.root / 'new'
        legacy.symlink_to(target)
        self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertTrue(new.is_symlink())
        self.assertFalse(os.path.lexists(legacy))
        self.assertEqual((target / 'f').read_text(), '1')

    def test_dangling_symlink_does_not_overwrite_existing_new(self):
        legacy, new = self.root / 'old', self.root / 'new'
        legacy.symlink_to(self.root / 'missing')
        new.mkdir()
        self.assertEqual(migrate_legacy_path(legacy, new), new)
        self.assertTrue(legacy.is_symlink())


class HomeTests(unittest.TestCase):
    def test_relative_xdg_ignored_and_tilde_expanded(self):
        with patch.dict(os.environ, {'XDG_DATA_HOME': 'relative/dir', 'XDG_CACHE_HOME': '~/c'}), \
                patch.object(Path, 'home', return_value=Path('/u')), patch.dict(os.environ, {'HOME': '/u'}):
            self.assertEqual(paths.data_home(), Path('/u/.local/share'))
            self.assertEqual(paths.cache_home(), Path('/u/c'))

    def test_xdg_honored_and_fallbacks(self):
        with patch.dict(os.environ, {'XDG_DATA_HOME': '/d', 'XDG_CACHE_HOME': '/k'}):
            self.assertEqual((paths.data_home(), paths.cache_home()),
                             (Path('/d'), Path('/k')))
        with patch.dict(os.environ, {'XDG_DATA_HOME': '', 'XDG_CACHE_HOME': ''}), \
                patch.object(Path, 'home', return_value=Path('/u')):
            self.assertEqual((paths.data_home(), paths.cache_home()),
                             (Path('/u/.local/share'), Path('/u/.cache')))

    def test_app_paths_migrate_per_subpath(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, cache = Path(tmp, 'data'), Path(tmp, 'cache')
            (data / 'cozmonaute' / 'voices').mkdir(parents=True)
            (data / 'cozmo-console' / 'memoire').mkdir(parents=True)
            (data / 'cozmo-console' / 'progress.json').write_text('{}')
            (cache / 'cozmo-console').mkdir(parents=True)
            (cache / 'cozmo-console' / 'carried-home.json').write_text('{}')
            env = {'XDG_DATA_HOME': str(data), 'XDG_CACHE_HOME': str(cache)}
            with patch.dict(os.environ, env):
                self.assertEqual(paths.app_data_path('memoire'), data / 'cozmonaute' / 'memoire')
                self.assertEqual(paths.app_data_path('progress.json'), data / 'cozmonaute' / 'progress.json')
                self.assertEqual(paths.app_cache_path('carried-home.json'),
                                 cache / 'cozmonaute' / 'carried-home.json')
            self.assertTrue((data / 'cozmonaute' / 'memoire').is_dir())
            self.assertTrue((data / 'cozmonaute' / 'voices').is_dir())
            self.assertTrue((cache / 'cozmonaute' / 'carried-home.json').is_file())

    def test_historical_hardcoded_location_migrated_when_xdg_differs(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, xdg, cache = Path(tmp, 'h'), Path(tmp, 'xdg'), Path(tmp, 'xc')
            (home / '.local/share/cozmo-console/faces').mkdir(parents=True)
            (home / '.local/share/cozmo-console/progress.json').write_text('{}')
            (home / '.local/share/cozmo-console/memoire').mkdir()
            (home / '.cache/cozmo-console').mkdir(parents=True)
            (home / '.cache/cozmo-console/carried-home.json').write_text('{}')
            (xdg / 'cozmo-console/memoire').mkdir(parents=True)
            env = {'XDG_DATA_HOME': str(xdg), 'XDG_CACHE_HOME': str(cache)}
            with patch.dict(os.environ, env), patch.object(Path, 'home', return_value=home):
                self.assertEqual(paths.app_data_path('faces', historical_first=True), xdg / 'cozmonaute/faces')
                self.assertEqual(paths.app_data_path('progress.json', historical_first=True),
                                 xdg / 'cozmonaute/progress.json')
                self.assertEqual(paths.app_cache_path('carried-home.json', historical_first=True),
                                 cache / 'cozmonaute/carried-home.json')
                # memory: the old code read XDG, so the XDG copy wins; the historical one is warned about
                paths._warned.clear()
                with self.assertLogs('cozmonaute.paths', logging.WARNING):
                    self.assertEqual(paths.app_data_path('memoire'), xdg / 'cozmonaute/memoire')
            self.assertTrue((xdg / 'cozmonaute/faces').is_dir())
            self.assertTrue((cache / 'cozmonaute/carried-home.json').is_file())
            self.assertTrue((home / '.local/share/cozmo-console/memoire').is_dir())

    def test_environment_override_is_not_migrated(self):
        from cozmonaute.face_registry import FaceRegistry
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp, 'h')
            (home / '.local/share/cozmo-console/faces').mkdir(parents=True)
            with patch.dict(os.environ, {'COZMO_FACE_DIR': str(Path(tmp, 'mine')), 'XDG_DATA_HOME': ''}), \
                    patch.object(Path, 'home', return_value=home):
                self.assertEqual(FaceRegistry(None).root, Path(tmp, 'mine'))
            self.assertTrue((home / '.local/share/cozmo-console/faces').is_dir())


if __name__ == '__main__':
    unittest.main()
