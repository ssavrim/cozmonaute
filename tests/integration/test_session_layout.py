"""Layout rules of RobotSession and its mixins in cozmonaute/session/ (docs/plans/robot-split.md)."""
import ast
import collections
import subprocess
import sys
import unittest
from pathlib import Path

import cozmonaute.robot as robot
from cozmonaute.robot import RobotSession

ROOT = Path(__file__).resolve().parents[2]
SESSION = ROOT / 'cozmonaute' / 'session'
MODULES = sorted(path for path in SESSION.glob('*.py') if path.stem != '__init__')


def parse(path):
    return ast.parse(path.read_text(encoding='utf-8'))


def bound_names(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [n.id for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def session_classes():
    """{class name: (relative path, ClassDef)} for RobotSession and every mixin, from the source."""
    found = {'RobotSession': ('cozmonaute/robot.py', next(
        n for n in parse(ROOT / 'cozmonaute/robot.py').body if isinstance(n, ast.ClassDef) and n.name == 'RobotSession'))}
    for path in MODULES:
        for node in parse(path).body:
            if isinstance(node, ast.ClassDef) and node.name.endswith('Mixin'):
                found[node.name] = (str(path.relative_to(ROOT)), node)
    return found


class SessionLayoutTests(unittest.TestCase):
    def test_every_mixin_is_a_base_of_robot_session(self):
        mixins = {name for name in session_classes() if name != 'RobotSession'}
        self.assertTrue(mixins)
        self.assertEqual({base.__name__ for base in RobotSession.__bases__}, mixins)
        for base in RobotSession.__bases__:
            self.assertTrue(base.__module__.startswith('cozmonaute.session.'), base)

    def test_no_member_is_defined_in_two_classes(self):
        # From the source: tests assign some class attributes at run time (CARRIED_HOME_FILE).
        owners = collections.defaultdict(list)
        for name, (_path, node) in session_classes().items():
            for member in node.body:
                for bound in bound_names(member):
                    owners[bound].append(name)
        self.assertEqual({k: v for k, v in owners.items() if len(v) > 1}, {})

    def test_mixins_have_no_constructor_super_or_slots(self):
        for name, (path, node) in session_classes().items():
            if name == 'RobotSession':
                continue
            with self.subTest(mixin=name):
                members = {bound for member in node.body for bound in bound_names(member)}
                self.assertFalse(members & {'__init__', '__slots__', '__init_subclass__'}, path)
                self.assertFalse([n for n in ast.walk(node) if isinstance(n, ast.Call)
                                  and isinstance(n.func, ast.Name) and n.func.id == 'super'], path)

    def test_session_modules_keep_patchable_imports_and_logger_names(self):
        for path in MODULES + [SESSION / '__init__.py']:
            relative = path.relative_to(ROOT)
            for node in ast.walk(parse(path)):
                with self.subTest(module=str(relative), line=getattr(node, 'lineno', None)):
                    if isinstance(node, ast.Call):
                        name = getattr(node.func, 'attr', getattr(node.func, 'id', None))
                        self.assertFalse(name == 'getLogger' and any(
                            isinstance(a, ast.Name) and a.id == '__name__' for a in node.args),
                            "use logging.getLogger('cozmonaute.robot')")
                    if isinstance(node, ast.ImportFrom):
                        # cozmonaute.robot.time.monotonic patches must reach every reader.
                        self.assertFalse(node.level == 0 and node.module in ('time', 'threading', 'secrets'))
                        # Never cozmonaute.robot (import cycle); pycozmo.robot is fine.
                        target = node.module or ''
                        if node.level:
                            package = ['cozmonaute', 'session'][:3 - node.level]
                            target = '.'.join(package + ([node.module] if node.module else []))
                        self.assertNotEqual(target, 'cozmonaute.robot')
                        self.assertFalse(target == 'cozmonaute' and 'robot' in [a.name for a in node.names])
                    if isinstance(node, ast.Import):
                        self.assertNotIn('cozmonaute.robot', [a.name for a in node.names])

    def test_robot_keeps_patched_modules_and_reexports(self):
        for name in ('time', 'threading', 'secrets', 'vocalizations', 'expression', 'speech_development', 'colors',
                     'compile_program', 'RobotSession', 'RobotError', 'SITUATION_LABELS',
                     'PROVISIONAL_HAND_MOVE_MMPS', 'PROVISIONAL_HAND_MOVE_S', 'PROVISIONAL_COLOUR_MIN_CAMERA_FPS',
                     'PROVISIONAL_CREATION_HEAD_TOLERANCE_DEG', 'PROVISIONAL_CREATION_LIFT_TOLERANCE_MM'):
            with self.subTest(name=name):
                self.assertTrue(hasattr(robot, name))

    def test_every_command_handler_resolves_to_a_method(self):
        # COMMAND_HANDLERS holds method names, so a typo would only fail when that command is sent.
        self.assertTrue(RobotSession.COMMAND_HANDLERS)
        for action, handler in RobotSession.COMMAND_HANDLERS.items():
            with self.subTest(action=action):
                self.assertIsInstance(handler, str)
                self.assertTrue(callable(getattr(RobotSession, handler, None)), handler)

    def test_each_session_module_imports_alone(self):
        # A fresh interpreter per module: an import cycle or a missing import shows up here.
        modules = ['cozmonaute.session'] + [f'cozmonaute.session.{path.stem}' for path in MODULES]
        for module in modules:
            with self.subTest(module=module):
                result = subprocess.run([sys.executable, '-c', f'import {module}'], cwd=ROOT,
                                        capture_output=True, text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
