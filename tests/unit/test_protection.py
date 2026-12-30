"""Contract tests using a deterministic clock and no network or real robot."""
import ast
from pathlib import Path
import unittest



MOTION_METHODS = {'drive_wheels', 'drive_straight', 'drive_arc', 'turn_in_place', 'turn_in_place_at_speed',
                  'turn_in_place_at_angular_speed', 'go_to_pose',
                  'set_head_angle', 'set_lift_height', 'move_head', 'move_lift',
                  'play_anim', 'play_anim_group', 'play_anim_ppclip', 'stop_all_motors'}
MOTION_PACKETS = {'DriveWheels', 'DriveStraight', 'TurnInPlace', 'DriveArc',
                  'TurnInPlaceAtAngularSpeed', 'SetHeadAngle', 'SetLiftHeight',
                  'DriveHead', 'DriveLift', 'AnimHead', 'AnimLift', 'AnimBody',
                  'AnimTreads', 'DockWithObject', 'DockingErrorSignal', 'AbortDocking',
                  'CheckLiftLoad', 'StopAllMotors', 'GotoPose', 'GoToPose', 'GoalPose',
                  'TurnToRecordedHeading', 'MoveHead', 'MoveLift'}


def unguarded_motion(source):
    """Conservative AST/data-flow guard: follow packet aliases through send sinks.

    Packet construction is allowed (clips are built outside the gate). Any raw
    actuator method reference is forbidden, including an alias invoked later.
    MediaLibrary playback must explicitly provide the session gate.
    """
    tree = ast.parse(source)
    functions = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.setdefault(node.name, []).append(node)
    aliases, tainted, senders = {}, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            for name in node.names:
                aliases[name.asname or name.name] = name.name
    def key(node):
        return ast.dump(node, include_attributes=False)

    def taint_target(node):
        if isinstance(node, (ast.Name, ast.Attribute)):
            tainted.add(key(node))
        elif isinstance(node, (ast.Tuple, ast.List)):
            for item in node.elts:
                taint_target(item)

    def motion_value(node):
        if isinstance(node, (ast.Name, ast.Attribute)) and key(node) in tainted:
            return True
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id) in MOTION_PACKETS
        if isinstance(node, ast.Attribute):
            return node.attr in MOTION_PACKETS
        if isinstance(node, ast.Lambda):
            return motion_value(node.body)
        if isinstance(node, ast.Call):
            if (isinstance(node.func, ast.Name) and node.func.id == 'getattr' and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant) and node.args[1].value in MOTION_PACKETS):
                return True
            return motion_value(node.func) or any(motion_value(arg) for arg in node.args)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return any(motion_value(item) for item in node.elts)
        if isinstance(node, ast.Dict):
            return any(motion_value(item) for item in node.values)
        if isinstance(node, ast.Subscript):
            return motion_value(node.value)
        return False
    changed = True
    while changed:
        before = (set(tainted), set(senders))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and motion_value(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    # Store/load contexts refer to the same value.
                    taint_target(ast.parse(ast.unparse(target), mode='eval').body)
            if isinstance(node, (ast.For, ast.comprehension)) and motion_value(node.iter):
                taint_target(ast.parse(ast.unparse(node.target), mode='eval').body)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                value = node.value
                sender = (isinstance(value, ast.Attribute) and value.attr == 'send'
                          or isinstance(value, ast.Name) and value.id in senders)
                if sender:
                    senders.update(n.id for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and any(
                    isinstance(ret, ast.Return) and ret.value is not None and motion_value(ret.value)
                    for ret in ast.walk(node)):
                taint_target(ast.Name(id=node.name, ctx=ast.Load()))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ('append', 'extend') and any(motion_value(a) for a in [*node.args, *(k.value for k in node.keywords)]):
                    taint_target(node.func.value)
            if isinstance(node, ast.Call):
                name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', None)
                for function in functions.get(name, []):
                    parameters = [*function.args.posonlyargs, *function.args.args]
                    if isinstance(node.func, ast.Attribute) and parameters and parameters[0].arg in ('self', 'cls'):
                        parameters = parameters[1:]
                    for parameter, argument in zip(parameters, node.args):
                        if motion_value(argument):
                            taint_target(ast.Name(id=parameter.arg, ctx=ast.Load()))
                    for keyword in node.keywords:
                        if keyword.arg and motion_value(keyword.value):
                            taint_target(ast.Name(id=keyword.arg, ctx=ast.Load()))
        changed = (tainted, senders) != before
    failures = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in MOTION_METHODS:
            failures.append(node.lineno)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == 'getattr' and len(node.args) > 1:
                if isinstance(node.args[1], ast.Constant) and node.args[1].value in MOTION_METHODS:
                    failures.append(node.lineno)
            if (isinstance(node.func, ast.Attribute) and node.func.attr == 'send'
                    # Peer datagrams have their own authenticated JSON protocol and no actuator sink.
                    # The conservative cross-function taint otherwise confuses their data/now arguments.
                    and not (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'meeting_transport')
                    and not (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'motion')
                    and any(motion_value(a) for a in [*node.args, *(k.value for k in node.keywords)])):
                failures.append(node.lineno)
            if isinstance(node.func, ast.Name) and node.func.id in senders and any(motion_value(a) for a in [*node.args, *(k.value for k in node.keywords)]):
                failures.append(node.lineno)
            if isinstance(node.func, ast.Attribute) and node.func.attr == 'play_animation':
                if not any(k.arg == 'gate' and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                           for k in node.keywords):
                    failures.append(node.lineno)
    return sorted(set(failures))


class SourceGuardTests(unittest.TestCase):
    def test_all_application_motion_uses_gate(self):
        root = Path(__file__).resolve().parents[2] / 'cozmonaute'
        failures = {}
        for path in root.rglob('*.py'):
            # pycozmo_ext is the client that the gate calls, not a caller.
            if path == root / 'protection.py' or {'simulator', 'pycozmo_ext'} & set(path.parts):
                continue
            lines = unguarded_motion(path.read_text())
            if lines:
                failures[str(path.relative_to(root))] = lines
        self.assertEqual(failures, {})

    def test_peer_protocol_transport_is_distinct_from_robot_actuators(self):
        source = '''
def robot_step(client):
    data = DriveWheels()
    client.motion.send(data)
def peer_step(self, data):
    self.meeting_transport.send(data)
'''
        self.assertEqual(unguarded_motion(source), [])
        self.assertTrue(unguarded_motion(source.replace('self.meeting_transport', 'client.conn')))
        self.assertTrue(unguarded_motion('self.meeting_transport.drive_wheels(1, 1)'))

    def test_catches_direct_indirect_packet_calls_and_media_wheel_animation(self):
        for source in [
            'client.drive_wheels(1, 1)', 'move = client.set_head_angle\nmove(1)',
            'client.conn.send(pe.DockWithObject())',
            'packet = pe.DriveWheels()\nalias = packet\nclient.conn.send(alias)',
            'from pycozmo.protocol_encoder import DriveWheels as Wheels\np = Wheels()\nc.conn.send(p)',
            'packets = [pe.AnimBody()]\nc.conn.send(packets[0])',
            'packet = pe.DriveWheels()\nsend = c.conn.send\nsend(packet)',
            'packet = pe.DriveWheels()\nc.conn.send(pkt=packet)',
            'packet = pe.TurnToRecordedHeading()\nc.conn.send(packet)',
            'getattr(client, "set_lift_height")(32)',
            'def packet():\n    return pe.DriveWheels()\nc.conn.send(packet())',
            'packets = []\npackets.append(pe.DriveWheels())\nc.conn.send(packets[0])',
            'packet = getattr(pe, "DriveWheels")()\nc.conn.send(packet)',
            'self.packet = pe.DriveWheels()\nc.conn.send(self.packet)',
            'for p in [pe.DriveWheels()]:\n    c.conn.send(p)',
            'def emit(packet):\n    c.conn.send(packet)\nemit(pe.DriveWheels())',
            'def emit(self, packet):\n    c.conn.send(packet)\nself.emit(packet=pe.DriveWheels())',
            'library.play_animation(client, "clip", motion=True)',
            'library.play_animation(client, "clip", True)',
            'library.play_animation(client, "clip", motion=True, gate=None)',
        ]:
            with self.subTest(source=source):
                self.assertTrue(unguarded_motion(source))
        for source in ['packet = pe.AnimBody()\nclip = PreprocessedClip({0: [packet]})',
                       'packet = pe.CubeLights()\nclient.conn.send(packet)',
                       'library.play_animation(c, "clip", gate=self.motion)',
                       'self.motion.send("compagnon", c, pe.DockWithObject())']:
            self.assertFalse(unguarded_motion(source))
