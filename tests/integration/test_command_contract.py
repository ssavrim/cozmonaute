"""Golden master of the RobotSession command boundary.

It pins, for every action of the final dispatch in ``RobotSession._command``,
the outcome (the exact exception type and message, or the kinds of robot calls
made) in the states that gate commands: connected, disconnected, Stop latched,
sequence running, game running, navigation running, charger search running and
stale telemetry. It also pins the paths that leave the dispatch early or
finish after it (enrollment, game start of another game, game aliases).

The expected table was recorded once against main (9ab6dab), before the split
of ``robot.py`` (docs/plans/robot-split.md). It is a characterization, not a
specification: a refactor must keep it identical. When a deliberate behaviour
change alters an outcome, rerun ``python tests/integration/test_command_contract.py
--record`` and review every changed line before pasting the new table.

The scenarios run with every thread start suppressed and with HOME, the XDG
directories, the face store and the memory store redirected to a temporary
directory, so they never touch real user data and stay deterministic.
"""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import ANY, Mock, patch

if __name__ == '__main__':
    sys.path.insert(1, str(Path(__file__).resolve().parents[2]))   # this checkout's package, not an installed one
    sys.path.insert(1, str(Path(__file__).resolve().parents[1]))   # tests/, for the shared support helpers
from cozmonaute.robot import RobotSession, RobotError
from support.robot import FakeRobot, place


class ContractRobot(FakeRobot):
    """A fake robot with the few extra calls the dispatched commands make."""
    def __init__(self):
        super().__init__()
        self.anim_controller = Mock()
    def enable_animations(self, enabled): self.commands.append(('animations', enabled))
    def set_all_backpack_lights(self, light): self.commands.append(('backpack', light))
    def set_lift_height(self, height, **kwargs): self.commands.append(('lift', height))
    def enable_camera(self, enable=True, color=False): self.commands.append(('camera', enable))
    def play_anim_ppclip(self, clip): self.commands.append(('clip',))


PROGRAM = {'format': 'cozmo-rea.program', 'version': 1, 'name': 'Contract',
           'steps': [{'op': 'wait', 'ms': 100}]}

# The 33 actions of the final if/elif chain of RobotSession._command, each with a
# minimal payload that reaches its branch when every guard passes. Controls whose
# guards depend on ``enabled`` appear twice.
DISPATCH_CASES = (
    ('called_by_name', {}),
    ('drive', {'left': 0, 'right': 0}),
    ('drive_off_charger', {}),
    ('return_to_charger', {}),
    ('find_charger', {}),
    ('dock_cube', {}),
    ('cube_play', {}),
    ('put_down_cube', {}),
    ('stop', {}),
    ('head', {'degrees': 0}),
    ('lift', {'mm': 32}),
    ('camera', {'enabled': False}),
    ('vision', {'enabled': False}),
    ('autonomy', {'enabled': False}),
    ('autonomy', {'enabled': True}),
    ('search', {'enabled': False}),
    ('search', {'enabled': True}),
    ('companion', {'enabled': False}),
    ('companion', {'enabled': True}),
    ('companion_settings', {'battery_low': 3.6}),
    ('enroll_face', {'name': 'Ana'}),
    ('clear_faces', {}),
    ('voice', {'id': 'rea:bonjour'}),
    ('speech', {'text': 'Hello'}),
    ('volume', {'percent': 50}),
    ('voice_variant', {'voice': 'no-such-voice'}),
    ('cubes_diagnostic', {}),
    ('cube_connect', {'factory_id': 123}),
    ('program_start', {'program': PROGRAM}),
    ('game_play', {'name': 'feu_vert'}),
    ('game_start', {'object_id': 7}),
    ('cube_lights', {'object_id': 7, 'color': 'red'}),
    ('cube_color', {'object_id': 7, 'color': 'red'}),
    ('cube_blink', {'object_id': 7}),
    ('animation', {'name': 'rea:bonjour'}),
    ('lights', {'color': 'red'}),
)
DISPATCH_ACTIONS = frozenset({
    'called_by_name', 'drive', 'drive_off_charger', 'return_to_charger', 'find_charger', 'dock_cube',
    'cube_play', 'put_down_cube', 'stop', 'head', 'lift', 'camera', 'vision', 'autonomy', 'search',
    'companion', 'companion_settings', 'enroll_face', 'clear_faces', 'voice', 'speech', 'volume',
    'voice_variant', 'cubes_diagnostic', 'cube_connect', 'program_start', 'game_play', 'game_start',
    'cube_lights', 'cube_color', 'cube_blink', 'animation', 'lights'})
UNKNOWN = ('no_such_action', {})


def _connected(s, client):
    s.client = client
    s.phase = 'connected'
    s.state_at = time.monotonic()


def _disconnected(s, client):
    s.client = None
    s.phase = 'disconnected'


def _stop_latched(s, client):
    _connected(s, client)
    s.motion.stop(client)


def _program_active(s, client):
    _connected(s, client)
    s.program.state = 'running'


def _game_active(s, client):
    _connected(s, client)
    s.game.start(7, time.monotonic())


def _navigation_active(s, client):
    _connected(s, client)
    s.navigation.state = 'driving'


def _charger_search(s, client):
    _connected(s, client)
    now = time.monotonic()
    s.charger_search = {'client': client, 'motion_origin': 'interface', 'origin': 1, 'phase': 'settle', 'step': 0,
                        'step_heading': 0.0, 'step_started': now, 'settle_until': now + 1.2,
                        'looks': 0, 'sightings': [], 'worker': None, 'keep_companion': False}


def _stale_telemetry(s, client):
    _connected(s, client)
    s.state_at = time.monotonic() - 10 * s.TELEMETRY_TIMEOUT


SCENARIOS = {
    'connected': _connected,
    'disconnected': _disconnected,
    'stop_latched': _stop_latched,
    'program_active': _program_active,
    'game_active': _game_active,
    'navigation_active': _navigation_active,
    'charger_search': _charger_search,
    'stale_telemetry': _stale_telemetry,
}


class Sandbox:
    """Redirect every user data location to a temporary directory."""
    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cozmonaute-contract-')
        root = self.tmp.name
        self.env = patch.dict(os.environ, {
            'HOME': root, 'XDG_CONFIG_HOME': root + '/config', 'XDG_DATA_HOME': root + '/data',
            'XDG_CACHE_HOME': root + '/cache', 'COZMO_FACE_DIR': root + '/faces',
            'COZMO_MEMORY_DIR': root + '/memory', 'COZMO_CREATIONS': root + '/creations',
            'COZMO_RESOURCES': ''})
        self.env.start()
        return self

    def __exit__(self, *exc):
        self.env.stop()
        self.tmp.cleanup()


def build_session(scenario):
    """A session in ``scenario`` with no background thread, and its fake robot."""
    with patch('cozmonaute.robot.threading.Thread'):
        s = RobotSession()
    s.companion_wanted = False
    client = ContractRobot()
    place(client)
    s.cube_connections = {7: {'type': 'Block_LIGHTCUBE2', 'factory_id': 123}}
    # Speech synthesis depends on the installed engines; the contract must not.
    s.media.synthesize = lambda text, voice='fr': [b'\x00' * 32]
    SCENARIOS[scenario](s, client)
    return s


def outcome(scenario, action, data, **kwargs):
    """(exception type, message), or ('ok', robot calls) when the command returned None."""
    s = build_session(scenario)
    client = s.client
    try:
        with patch('cozmonaute.robot.threading.Thread'):
            result = s.command(action, dict(data), **kwargs)
    except (RobotError, ValueError, KeyError, AttributeError, TypeError) as error:
        return (type(error).__name__, str(error))
    finally:
        # Only the teardown of a real link waits for the motors: skip it.
        s.client, s.phase = None, 'disconnected'
        with patch('cozmonaute.robot.threading.Thread'):
            s.close()
    if result is not None:
        return ('returned', type(result).__name__)
    return ('ok', tuple(call[0] for call in client.commands) if client else ())


def record():
    """The current outcome table, as Python source ready to paste below."""
    lines = ['EXPECTED = {']
    for scenario in SCENARIOS:
        for action, data in DISPATCH_CASES + (UNKNOWN,):
            lines.append(f'    ({scenario!r}, {action!r}, {key(data)!r}): {outcome(scenario, action, data)!r},')
    lines.append('}')
    return '\n'.join(lines)


def key(data):
    return ', '.join(f'{k}={v!r}' for k, v in data.items() if k != 'program') or '-'


EXPECTED = {
    ('connected', 'called_by_name', '-'): ('RobotError', 'Wait for the companion to resume to call Cozmo by his name.'),
    ('connected', 'drive', 'left=0, right=0'): ('ok', ('drive',)),
    ('connected', 'drive_off_charger', '-'): ('RobotError', 'Edge protection not confirmed: wait or reconnect Cozmo.'),
    ('connected', 'return_to_charger', '-'): ('RobotError', 'Edge protection not confirmed: wait or reconnect Cozmo.'),
    ('connected', 'find_charger', '-'): ('RobotError', 'Edge protection not confirmed: wait or reconnect Cozmo.'),
    ('connected', 'dock_cube', '-'): ('RobotError', 'Marker catalog unavailable.'),
    ('connected', 'cube_play', '-'): ('RobotError', 'Wait for the companion to resume to play with a cube.'),
    ('connected', 'put_down_cube', '-'): ('ok', ('lift',)),
    ('connected', 'stop', '-'): ('ok', ('cancel', 'stop')),
    ('connected', 'head', 'degrees=0'): ('ok', ('head',)),
    ('connected', 'lift', 'mm=32'): ('ok', ('lift',)),
    ('connected', 'camera', 'enabled=False'): ('ok', ('camera',)),
    ('connected', 'vision', 'enabled=False'): ('ok', ()),
    ('connected', 'autonomy', 'enabled=False'): ('ok', ()),
    ('connected', 'autonomy', 'enabled=True'): ('ValueError', 'Turn on face detection before following.'),
    ('connected', 'search', 'enabled=False'): ('ok', ()),
    ('connected', 'search', 'enabled=True'): ('RobotError', 'Turn on following and the camera before searching.'),
    ('connected', 'companion', 'enabled=False'): ('ok', ()),
    ('connected', 'companion', 'enabled=True'): ('ok', ()),
    ('connected', 'companion_settings', 'battery_low=3.6'): ('ok', ()),
    ('connected', 'enroll_face', "name='Ana'"): ('ValueError', 'Turn on face detection.'),
    ('connected', 'clear_faces', '-'): ('ok', ()),
    ('connected', 'voice', "id='rea:bonjour'"): ('ok', ('animations',)),
    ('connected', 'speech', "text='Hello'"): ('ok', ('animations',)),
    ('connected', 'volume', 'percent=50'): ('ok', ('volume',)),
    ('connected', 'voice_variant', "voice='no-such-voice'"): ('ValueError', 'Unknown voice.'),
    ('connected', 'cubes_diagnostic', '-'): ('ok', ()),
    ('connected', 'cube_connect', 'factory_id=123'): ('RobotError', 'Cube not available.'),
    ('connected', 'program_start', '-'): ('ok', ('cancel', 'stop')),
    ('connected', 'game_play', "name='feu_vert'"): ('ok', ('cancel', 'stop')),
    ('connected', 'game_start', 'object_id=7'): ('ok', ('cancel', 'stop')),
    ('connected', 'cube_lights', "object_id=7, color='red'"): ('ok', ()),
    ('connected', 'cube_color', "object_id=7, color='red'"): ('ok', ()),
    ('connected', 'cube_blink', 'object_id=7'): ('ok', ()),
    ('connected', 'animation', "name='rea:bonjour'"): ('ok', ('stop', 'animations', 'clip')),
    ('connected', 'lights', "color='red'"): ('ok', ('backpack',)),
    ('connected', 'no_such_action', '-'): ('ValueError', 'Unknown command.'),
    ('disconnected', 'called_by_name', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'drive', 'left=0, right=0'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'drive_off_charger', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'return_to_charger', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'find_charger', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'dock_cube', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'cube_play', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'put_down_cube', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'stop', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'head', 'degrees=0'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'lift', 'mm=32'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'camera', 'enabled=False'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'vision', 'enabled=False'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'autonomy', 'enabled=False'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'autonomy', 'enabled=True'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'search', 'enabled=False'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'search', 'enabled=True'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'companion', 'enabled=False'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'companion', 'enabled=True'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'companion_settings', 'battery_low=3.6'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'enroll_face', "name='Ana'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'clear_faces', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'voice', "id='rea:bonjour'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'speech', "text='Hello'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'volume', 'percent=50'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'voice_variant', "voice='no-such-voice'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'cubes_diagnostic', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'cube_connect', 'factory_id=123'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'program_start', '-'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'game_play', "name='feu_vert'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'game_start', 'object_id=7'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'cube_lights', "object_id=7, color='red'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'cube_color', "object_id=7, color='red'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'cube_blink', 'object_id=7'): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'animation', "name='rea:bonjour'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'lights', "color='red'"): ('RobotError', 'Robot not connected.'),
    ('disconnected', 'no_such_action', '-'): ('RobotError', 'Robot not connected.'),
    ('stop_latched', 'called_by_name', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'drive', 'left=0, right=0'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'drive_off_charger', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'return_to_charger', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'find_charger', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'dock_cube', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'cube_play', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'put_down_cube', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'stop', '-'): ('ok', ('cancel', 'stop', 'cancel', 'stop')),
    ('stop_latched', 'head', 'degrees=0'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'lift', 'mm=32'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'camera', 'enabled=False'): ('ok', ('cancel', 'stop', 'camera')),
    ('stop_latched', 'vision', 'enabled=False'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'autonomy', 'enabled=False'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'autonomy', 'enabled=True'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'search', 'enabled=False'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'search', 'enabled=True'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'companion', 'enabled=False'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'companion', 'enabled=True'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'companion_settings', 'battery_low=3.6'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'enroll_face', "name='Ana'"): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'clear_faces', '-'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'voice', "id='rea:bonjour'"): ('ok', ('cancel', 'stop', 'animations')),
    ('stop_latched', 'speech', "text='Hello'"): ('ok', ('cancel', 'stop', 'animations')),
    ('stop_latched', 'volume', 'percent=50'): ('ok', ('cancel', 'stop', 'volume')),
    ('stop_latched', 'voice_variant', "voice='no-such-voice'"): ('ValueError', 'Unknown voice.'),
    ('stop_latched', 'cubes_diagnostic', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'cube_connect', 'factory_id=123'): ('RobotError', 'Cube not available.'),
    ('stop_latched', 'program_start', '-'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'game_play', "name='feu_vert'"): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'game_start', 'object_id=7'): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'cube_lights', "object_id=7, color='red'"): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'cube_color', "object_id=7, color='red'"): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'cube_blink', 'object_id=7'): ('ok', ('cancel', 'stop')),
    ('stop_latched', 'animation', "name='rea:bonjour'"): ('RobotError', 'Stop requested: explicitly resume the controls.'),
    ('stop_latched', 'lights', "color='red'"): ('ok', ('cancel', 'stop', 'backpack')),
    ('stop_latched', 'no_such_action', '-'): ('ValueError', 'Unknown command.'),
    ('program_active', 'called_by_name', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'drive', 'left=0, right=0'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'drive_off_charger', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'return_to_charger', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'find_charger', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'dock_cube', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'cube_play', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'put_down_cube', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'stop', '-'): ('ok', ('cancel', 'stop', 'stop', 'cancel', 'backpack')),
    ('program_active', 'head', 'degrees=0'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'lift', 'mm=32'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'camera', 'enabled=False'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'vision', 'enabled=False'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'autonomy', 'enabled=False'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'autonomy', 'enabled=True'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'search', 'enabled=False'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'search', 'enabled=True'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'companion', 'enabled=False'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'companion', 'enabled=True'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'companion_settings', 'battery_low=3.6'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'enroll_face', "name='Ana'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'clear_faces', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'voice', "id='rea:bonjour'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'speech', "text='Hello'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'volume', 'percent=50'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'voice_variant', "voice='no-such-voice'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'cubes_diagnostic', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'cube_connect', 'factory_id=123'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'program_start', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'game_play', "name='feu_vert'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'game_start', 'object_id=7'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'cube_lights', "object_id=7, color='red'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'cube_color', "object_id=7, color='red'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'cube_blink', 'object_id=7'): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'animation', "name='rea:bonjour'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'lights', "color='red'"): ('RobotError', 'Stop the sequence before another command.'),
    ('program_active', 'no_such_action', '-'): ('RobotError', 'Stop the sequence before another command.'),
    ('game_active', 'called_by_name', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'drive', 'left=0, right=0'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'drive_off_charger', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'return_to_charger', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'find_charger', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'dock_cube', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'cube_play', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'put_down_cube', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'stop', '-'): ('ok', ('cancel', 'stop')),
    ('game_active', 'head', 'degrees=0'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'lift', 'mm=32'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'camera', 'enabled=False'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'vision', 'enabled=False'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'autonomy', 'enabled=False'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'autonomy', 'enabled=True'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'search', 'enabled=False'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'search', 'enabled=True'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'companion', 'enabled=False'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'companion', 'enabled=True'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'companion_settings', 'battery_low=3.6'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'enroll_face', "name='Ana'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'clear_faces', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'voice', "id='rea:bonjour'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'speech', "text='Hello'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'volume', 'percent=50'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'voice_variant', "voice='no-such-voice'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'cubes_diagnostic', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'cube_connect', 'factory_id=123'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'program_start', '-'): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'game_play', "name='feu_vert'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'game_start', 'object_id=7'): ('RobotError', 'A game is already running: stop it before starting another.'),
    ('game_active', 'cube_lights', "object_id=7, color='red'"): ('RobotError', 'This cube is used by the game: stop the game before changing its colour.'),
    ('game_active', 'cube_color', "object_id=7, color='red'"): ('RobotError', 'This cube is used by the game: stop the game before changing its colour.'),
    ('game_active', 'cube_blink', 'object_id=7'): ('RobotError', 'This cube is used by the game: stop the game before changing its colour.'),
    ('game_active', 'animation', "name='rea:bonjour'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'lights', "color='red'"): ('RobotError', 'Stop the game before another command.'),
    ('game_active', 'no_such_action', '-'): ('RobotError', 'Stop the game before another command.'),
    ('navigation_active', 'called_by_name', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'drive', 'left=0, right=0'): ('ok', ('drive',)),
    ('navigation_active', 'drive_off_charger', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'return_to_charger', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'find_charger', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'dock_cube', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'cube_play', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'put_down_cube', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'stop', '-'): ('ok', ('cancel', 'stop')),
    ('navigation_active', 'head', 'degrees=0'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'lift', 'mm=32'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'camera', 'enabled=False'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'vision', 'enabled=False'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'autonomy', 'enabled=False'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'autonomy', 'enabled=True'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'search', 'enabled=False'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'search', 'enabled=True'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'companion', 'enabled=False'): ('ok', ()),
    ('navigation_active', 'companion', 'enabled=True'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'companion_settings', 'battery_low=3.6'): ('ok', ()),
    ('navigation_active', 'enroll_face', "name='Ana'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'clear_faces', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'voice', "id='rea:bonjour'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'speech', "text='Hello'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'volume', 'percent=50'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'voice_variant', "voice='no-such-voice'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'cubes_diagnostic', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'cube_connect', 'factory_id=123'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'program_start', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'game_play', "name='feu_vert'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'game_start', 'object_id=7'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'cube_lights', "object_id=7, color='red'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'cube_color', "object_id=7, color='red'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'cube_blink', 'object_id=7'): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'animation', "name='rea:bonjour'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'lights', "color='red'"): ('RobotError', 'Stop navigation before another command.'),
    ('navigation_active', 'no_such_action', '-'): ('RobotError', 'Stop navigation before another command.'),
    ('charger_search', 'called_by_name', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'drive', 'left=0, right=0'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'drive_off_charger', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'return_to_charger', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'find_charger', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'dock_cube', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'cube_play', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'put_down_cube', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'stop', '-'): ('ok', ('cancel', 'stop', 'stop')),
    ('charger_search', 'head', 'degrees=0'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'lift', 'mm=32'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'camera', 'enabled=False'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'vision', 'enabled=False'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'autonomy', 'enabled=False'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'autonomy', 'enabled=True'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'search', 'enabled=False'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'search', 'enabled=True'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'companion', 'enabled=False'): ('ok', ('stop',)),
    ('charger_search', 'companion', 'enabled=True'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'companion_settings', 'battery_low=3.6'): ('ok', ('stop',)),
    ('charger_search', 'enroll_face', "name='Ana'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'clear_faces', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'voice', "id='rea:bonjour'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'speech', "text='Hello'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'volume', 'percent=50'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'voice_variant', "voice='no-such-voice'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'cubes_diagnostic', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'cube_connect', 'factory_id=123'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'program_start', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'game_play', "name='feu_vert'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'game_start', 'object_id=7'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'cube_lights', "object_id=7, color='red'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'cube_color', "object_id=7, color='red'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'cube_blink', 'object_id=7'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'animation', "name='rea:bonjour'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'lights', "color='red'"): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('charger_search', 'no_such_action', '-'): ('RobotError', 'Cozmo is looking for his charger: wait or stop.'),
    ('stale_telemetry', 'called_by_name', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'drive', 'left=0, right=0'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'drive_off_charger', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'return_to_charger', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'find_charger', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'dock_cube', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'cube_play', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'put_down_cube', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'stop', '-'): ('ok', ('cancel', 'stop')),
    ('stale_telemetry', 'head', 'degrees=0'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'lift', 'mm=32'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'camera', 'enabled=False'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'vision', 'enabled=False'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'autonomy', 'enabled=False'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'autonomy', 'enabled=True'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'search', 'enabled=False'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'search', 'enabled=True'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'companion', 'enabled=False'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'companion', 'enabled=True'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'companion_settings', 'battery_low=3.6'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'enroll_face', "name='Ana'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'clear_faces', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'voice', "id='rea:bonjour'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'speech', "text='Hello'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'volume', 'percent=50'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'voice_variant', "voice='no-such-voice'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'cubes_diagnostic', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'cube_connect', 'factory_id=123'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'program_start', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'game_play', "name='feu_vert'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'game_start', 'object_id=7'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'cube_lights', "object_id=7, color='red'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'cube_color', "object_id=7, color='red'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'cube_blink', 'object_id=7'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'animation', "name='rea:bonjour'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'lights', "color='red'"): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
    ('stale_telemetry', 'no_such_action', '-'): ('RobotError', 'Telemetry unavailable: reconnect the robot.'),
}


class CommandContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sandbox = Sandbox().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.sandbox.__exit__(None, None, None)

    def test_dispatch_action_list_is_complete(self):
        self.assertEqual({action for action, _data in DISPATCH_CASES}, DISPATCH_ACTIONS)
        self.assertEqual(len(DISPATCH_ACTIONS), 33)
        self.assertEqual(set(EXPECTED), {(scenario, action, key(data)) for scenario in SCENARIOS
                                         for action, data in DISPATCH_CASES + (UNKNOWN,)})

    def test_outcomes_match_the_recorded_table(self):
        for scenario in SCENARIOS:
            for action, data in DISPATCH_CASES + (UNKNOWN,):
                with self.subTest(scenario=scenario, action=action, data=key(data)):
                    self.assertEqual(outcome(scenario, action, data), EXPECTED[scenario, action, key(data)])

    def test_every_dispatch_action_is_known_when_connected(self):
        for action, data in DISPATCH_CASES:
            with self.subTest(action=action, data=key(data)):
                self.assertNotEqual(outcome('connected', action, data), ('ValueError', 'Unknown command.'))

    def test_unknown_action(self):
        self.assertEqual(outcome('connected', *UNKNOWN), ('ValueError', 'Unknown command.'))
        self.assertEqual(outcome('disconnected', *UNKNOWN), ('RobotError', 'Robot not connected.'))

    def test_internal_callers_cannot_request_the_cube_check(self):
        self.assertEqual(outcome('connected', 'cubes_diagnostic', {}, _user=False),
                         ('RobotError', 'The three-cube check must be requested explicitly.'))

    def session(self):
        s = build_session('connected')
        def close():
            s.client, s.phase = None, 'disconnected'
            with patch('cozmonaute.robot.threading.Thread'):
                s.close()
        self.addCleanup(close)
        return s

    def test_enrollment_finishes_outside_the_dispatch(self):
        s = self.session()
        s.vision = Mock()
        seen = []
        def finish(name, *enrolling):
            seen.append((name, enrolling, s.enrolling, s.lock._is_owned()))
        with patch.object(s, '_start_study', return_value=('study', 'samples')), \
                patch.object(s, '_finish_enrollment', side_effect=finish):
            self.assertIsNone(s.command('enroll_face', {'name': ' Ana '}))
        self.assertEqual(seen, [('Ana', (s.vision, s.connection_generation, s.face_registry_generation,
                                         'study', 'samples'), True, False)])
        self.assertFalse(s.enrolling)
        self.assertGreater(s.cube_glance_next, time.monotonic())

    def test_failed_enrollment_still_releases_the_flag(self):
        s = self.session()
        s.vision = Mock()
        with patch.object(s, '_start_study', return_value=()), \
                patch.object(s, '_finish_enrollment', side_effect=RobotError('lost')):
            with self.assertRaisesRegex(RobotError, 'lost'):
                s.command('enroll_face', {'name': 'Ana'})
        self.assertFalse(s.enrolling)

    def test_game_start_of_another_game_returns_early(self):
        for action, data in (('game_start', {'game': 'cache_cache', 'object_id': 'not checked'}),
                             ('cache_cache_start', {'object_id': 'not checked'})):
            with self.subTest(action=action):
                s = self.session()
                s.game_preparation = {'state': 'ready'}
                with patch.object(s, '_start_game') as start, patch.object(s, '_game_problem') as problem:
                    self.assertIsNone(s.command(action, data))
                start.assert_called_once_with('cache_cache', 'not checked', ANY)
                problem.assert_not_called()
                self.assertIsNone(s.game_preparation)
                self.assertFalse(s.game.active)

    def test_game_stop_alias_reaches_the_early_stop(self):
        s = self.session()
        with patch.object(s, '_stop_game') as stop:
            self.assertIsNone(s.command('cache_cache_stop', {}))
        stop.assert_called_once_with('Game stopped.')


if __name__ == '__main__' and sys.argv[1:] == ['--record']:
    with Sandbox():
        print(record())
elif __name__ == '__main__':
    unittest.main()
