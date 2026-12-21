#!/usr/bin/env python3
"""Split RobotSession (cozmonaute/robot.py) into mixins under cozmonaute/session/, as pure moves.

The plan, its conventions and its step table are in docs/plans/robot-split.md.

  python scripts/split_session.py move STEP
      Move the members of step STEP (0 to 9, see `steps`) out of robot.py. Name-driven, so it replays on
      a rebased or older branch. Step 0 creates the package skeleton (every mixin module, empty) and wires
      the mixins into RobotSession; every step then moves its members verbatim with their leading comments,
      adds one dot to the relative imports inside them, regenerates the imports of the session modules it
      fills from robot.py's own imports, and re-exports moved module-level names from robot.py. Members
      already moved are skipped, so running a step twice is harmless.

  python scripts/split_session.py check --base REV [--new NAME ...] [--changed NAME ...]
      Prove that the working tree only moved code relative to REV (a commit: origin/main, or the previous
      step's branch): same members, same AST per member, globals bound to the same objects, patch targets
      still effective, comments and i18n messages kept, every session module importable. Prints OK or the
      problems, then a size report; exit status 1 on problems. --new and --changed name extra members a
      step may add or rewrite. Steps 10 and 11 need no flag. When REV still has the if/elif dispatch chain of
      _command and the working tree has COMMAND_HANDLERS, check proves the registry by substitution (each
      _cmd_* handler is its old branch with the CommandContext fields read through ctx, and _command is the
      old one with the chain replaced by the dispatch). When RobotSession.__init__ differs from REV's, check
      proves the step 11 split: inlining the _init_*_state() calls gives the same effectful statements in the
      same order and the same inert assignments, and a session built at REV and one built in the working tree
      have the same attributes and values (see INERT_CONSTRUCTORS).

  Replaying the split on another branch (develop, for example): rebase it onto the commit before the split,
  run `move 0` to `move 9`, then redo steps 10 and 11 by hand following the plan; check proves each step.

  python scripts/split_session.py steps
      List the steps and the members each one moves.

It always works on the checkout that contains it, from any directory. Use the interpreter of a virtual
environment that has the project's dependencies (check imports cozmonaute.robot).
"""
import argparse
import ast
import builtins
import collections
import copy
import difflib
import dis
import fnmatch
import io
import json
import os
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import tokenize
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROBOT = 'cozmonaute/robot.py'
SESSION = 'cozmonaute/session'
SESSION_COMMENT = ('# Session domains, one mixin each (docs/plans/robot-split.md). Moved module-level names are\n'
                   '# re-exported here: `from cozmonaute.robot import X` keeps working.\n')
LINE = 120

# Session modules in RobotSession's base order: module -> (mixin class or None, docstring summary).
MODULES = {
    'common': (None, 'Names shared by RobotSession and its session modules.'),
    'limits': (None, 'Provisional session limits, read by RobotSession and its session modules.'),
    'body_learning': ('BodyLearningMixin', 'Body learning: motor discovery sessions and following.'),
    'life': ('LifeMixin', 'Life state: memory opening, birth, life and needs ticks, holidays, praise.'),
    'lifecycle': ('LifecycleMixin', 'Wake and sleep transitions, played by a worker thread.'),
    'mood': ('MoodMixin', 'Moods and presence: mood events, people seen and familiar, saved moods.'),
    'speaking': ('SpeakingMixin', 'Voice and speech: saved voice choice, utterances and the voice tick.'),
    'meeting': ('MeetingMixin', 'Meeting someone new: the rencontre commands, poll and retries.'),
    'memory_views': ('MemoryViewsMixin', 'Memory views for the interface: cached snapshots, erase and share.'),
    'world': ('WorldMixin', 'The world model: cubes discovered, world changes, saving and restoring it.'),
    'navigating': ('NavigationMixin', 'Navigation runs: planning in a worker, the navigation tick and stop.'),
    'charger': ('ChargerMixin', 'Charger and battery: carried home, charge time, departures, leaving the charger.'),
    'righting': ('RightingMixin', 'Self-righting: motion readings, diagnosis, permission and its tick.'),
    'docking': ('DockingMixin', 'Going home: rest returns, charger search, mounting, docking and charging.'),
    'cubes': ('CubesMixin', 'Cube links and signals: radio, lights, gestures, the three-cube check.'),
    'games': ('GamesMixin', 'Cube games: preparation, start, actions, records and the game tick.'),
    'program_runs': ('ProgramRunsMixin', 'Programmed sequences: checks, steps, speech, media recovery, cleanup.'),
    'gaze': ('GazeMixin', 'Gaze: where Cozmo looks, faces and objects followed, touches, tiredness.'),
    'hands': ('HandsMixin', 'Hand perception: camera frames, hand models, gestures, signs and colours.'),
    'hand_actions': ('HandActionsMixin', 'Hand actions: reaching a hand, high fives, signs and hand commands.'),
    'faces': ('FacesMixin', 'Faces: detections, focus and learning a face.'),
    'status': ('StatusMixin', 'Status and diagnostics for the interface, camera images and effects.'),
    'edge_safety': ('EdgeSafetyMixin', 'Edge safety: safe turns, edge notes, cliff retreats, backing away.'),
    'cube_activities': ('CubeActivitiesMixin', 'Cube activities: watching cubes, cube search and cube play.'),
    'fw_dock': ('FirmwareDockMixin', 'Firmware cube docking, putting a cube down and lift checks.'),
    'companion': ('CompanionMixin', 'Companion mode: pokes and shakes, pause, resume, sleep, exploring.'),
    'brain_loop': ('BrainLoopMixin', 'The companion loop: one tick into the original engine, and the intentions of explicit homing.'),
    'clips': ('ClipsMixin', 'Expression clips: building, fast reactions and companion clip playback.'),
    'commands': ('CommandsMixin', 'Handlers of the final command dispatch of RobotSession._command.'),
}

# Step -> {module: names}. Names are RobotSession members or module-level names of robot.py
# (module-level entries may use shell patterns). Step 10 (commands) and 11 (__init__) are done by hand.
STEPS = {
    0: {
        'common': 'RobotError',
        'limits': 'PROVISIONAL_*',
    },
    1: {
        'meeting': '''
            MEETING_POLL_S MEETING_RETRY_S _init_meeting _disable_meeting _meeting_status _meeting_command
            _meeting_send _meeting_tick''',
        'memory_views': '''
            MEMORY_VIEW_LIMIT MEMORY_REFRESH_PERIOD_S _memory_view_token _refresh_memory_snapshot
            _refresh_memory_safely _memory_refresh_loop _clear_memory_snapshot _cached_memory_snapshot
            _rich_memory_view memory_view memory_erase memory_share''',
        'world': '''
            WORLD_SAVE_PERIOD WORLD_NOTICE_MAX_AGE CUBE_TAKEN_FOR CUBE_TAKEN_WINDOW CUBE_TIGHT_FOR
            CUBE_TIGHT_PERIOD _reset_world _discover_cube _queue_world_change _world_changes_tick _cube_name
            _marker_cube _world_cube_moved _world_record _save_world _restore_world''',
        'navigating': '''
            _navigation_pose _navigation_problem _stop_navigation _start_navigation _plan_navigation
            _navigation_tick''',
    },
    2: {
        'life': '''
            _open_memory _read_memory REUNION_AFTER LIFECYCLE_MAX LIFECYCLE_DEFAULT_MAX NAME_MAX _restore_life
            _wake_variant _record_birth LIFE_MILESTONE_GRACE _life_tick _life_refresh_worker _refresh_life
            start_holidays stop_holidays praise declare_maintenance _needs_tick _needs_status _life_met
            INVITE_DAYS _life_status memory_name''',
        'lifecycle': '''
            _cancel_lifecycle _start_lifecycle _run_lifecycle''',
        'mood': '''
            MOOD_SAVE_PERIOD REACTION_MOODS MOOD_FACE_AGAIN MOOD_FACE_GAP MOOD_LONG_PRESENCE _mood_event
            _mood_presence MOOD_MEMORIES PRESENCE_GAP _remember _person _memory_presence PERSON_HOLD GAME_LABELS
            GAME_NAMES _labels_in_view _read_familiarity _familiar _people_in_view _people_present _known_people
            _save_moods''',
        'speaking': '''
            _restore_voice _save_voice _observe_speech _voice_status _voice_tick _reaction_utterance
            select_voice delete_voice''',
    },
    3: {
        'charger': '''
            volts duration
            CARRIED_HOME_MAX_GAP CARRIED_HOME_FILE _save_carried_home _load_carried_home _restore_carried_home
            CHARGER_OFF_FOR QUICK_RETURN SHORT_STAY BATTERY_FILTER_WINDOW BATTERY_SAMPLE_PERIOD
            DEPARTURE_REPORTS _track_charge_time _left_charger _track_battery _filtered_battery _off_charger_for
            _departure_report _battery_status _low_battery_return _return_data _cliff_protection_ready
            _update_charger_edge _near_charger _edge_flags _request_cliff_protection _charger_motion_problem
            _start_charger_exit _finish_charger_exit _charger_exit_tick''',
        'righting': '''
            _gyro _accel _self_right_diagnosis _self_right_blockers _self_right_permitted _self_right_help
            _self_right_signal _prepare_self_righting _self_right_tick''',
    },
    4: {
        'docking': '''
            _valid_home _home_tick SEARCH_STEP_RAD SEARCH_MAX_STEPS SEARCH_TURN_MMPS SEARCH_SETTLE_S
            SEARCH_FOCUS_LOOKS _marker_catalog_loaded _rest_home _set_rest_return_error _go_home _begin_home
            _start_charger_search _finish_charger_search _look_for_charger _charger_search_tick MOUNT_PREDOCK_MM
            MOUNT_ALIGN_MM MOUNT_ALIGN_STEP_MM MOUNT_APPROACH_STEP_MM MOUNT_CLOSE_MM MOUNT_TRUST_NORMAL_MM
            MOUNT_ALIGN_LATERAL_MM MOUNT_ALIGN_HEADING_RAD MOUNT_MAX_ALIGN_STEPS MOUNT_LIFT_MM MOUNT_BACKUP_MMPS
            MOUNT_SEAT_S MOUNT_SEATED_S MOUNT_BACKUP_EXTRA_MM MOUNT_PITCH_LIMIT_RAD MOUNT_RETRY_MM
            MOUNT_DRIVE_MMPS MOUNT_MAX_RETRIES MOUNT_FOCUS_LOOKS SEARCH_RELOCATE_MM SEARCH_MAX_RELOCATIONS
            _marker_from_dock _mount_navigate _mount_navigate_to _mount_look_again _mount_after_look
            _mount_approach _mount_turn _mount_failed _agreeing_pair _start_docking _begin_dock_reverse
            DOCK_NAV_FAILURES _finish_docking _docking_tick _charge_tick''',
    },
    5: {
        'cubes': '''
            _read_saved_cubes _owns_packet_source _on_object_available _on_cube_connection _game_owns_cube
            CUBE_SHAKE_GRACE_S _game_input _on_cube_signal GAME_INVITATION_TAP_S _accept_game_invitation
            _make_cube_gestures _feed_cube_gestures _on_cube_radio_fact _cube_light CUBE_BLINK_S _cube_blink
            _cube_blink_tick _apply_game_light _set_cube_accel _cube_gesture_stream_tick _on_cube_power
            _three_distinct_cubes _cubes_multi_snapshot _start_cubes_diagnostic _finish_cubes_diagnostic
            _cubes_diagnostic_tick CUBE_CONNECT_TIMEOUT_S _release_cube_reservations _cube_connection_tick
            _request_cube_connection _connect_available_cube _cube_number''',
        'games': '''
            _stop_game GAME_TYPES PLAYABLE_GAMES SOCIAL_GAMES_BY_STAGE _save_game_light _restore_game_light
            _reset_game_eyes GAME_PREPARATION_S _preparing_game _restore_preparation_lights
            _cancel_game_preparation _prepare_game _game_preparation_tick _start_game _dispatch_game_actions
            _record_game GAME_FALL_SECONDS _game_problem _game_snapshot _positive_social _gift_show
            _restore_gift_lights _answer_name _game_tick''',
        'program_runs': '''
            _program_problem _cancel_program_animation _restore_program_eyes _cleanup_program _stop_program
            _complete_program_step _program_speech _program_tick _recover_program_media''',
    },
    6: {
        'gaze': '''
            GAZE_FACE_MAX_AGE_S GAZE_FRAME_MAX_AGE_S GAZE_MATCH_DISTANCE GAZE_SETTLE_S TIRED_FACES TIRED_GAZE
            GAZE_BODY_SETTLE_S GAZE_BODY_MAX_REPEATS GAZE_BODY_REPEAT_RESET_S GAZE_STILL_GYRO GAZE_WARY_BELOW
            GAZE_CURIOUS_ABOVE GAZE_HEAD_MIN_DEG GAZE_HEAD_MAX_DEG GAZE_BODY_LEASE_S GAZE_BODY_DEG_PER_S
            GAZE_TURN_MMPS GAZE_TURN_ACC_MMPS2 GAZE_HEAD_SPEED_RADPS GAZE_HEAD_ACC_RADPS2 TOUCH_DEBOUNCE_S
            GAZE_FOLLOWER_HOLD_S OBJECT_FOLLOW_SIGHTINGS OBJECT_FOLLOW_WINDOW_S OBJECT_FOLLOW_HOLD_S
            OBJECT_FOLLOW_MAX_S OBJECT_FOLLOW_REST_S OBJECT_FOLLOW_MIN_PIXELS OBJECT_FOLLOW_ACTIONS NAME_VALID_S
            NAME_LOOK_S NAME_GLANCE_S NAME_HEAD_NUDGE_DEG _clear_gaze _note_gaze_follower _current_gaze_follower
            _gaze_available _note_object_motion _gaze_image _gaze_face_candidates _gaze_motor_safe
            _show_tired_face _update_gaze _gaze_body_movement _name_search_gaze _gaze_maintenance''',
        'hands': '''
            _init_hands _clear_hand_activity _forget_hand_people _restore_hand_learning _measured_fps
            _hands_status _hands_available _make_hand_detector _wake_camera _set_camera _hand_lease_active
            _hand_owns_motion _hands_image _hand_token _run_hand_frame _current_hand_owner _process_hand_frame
            _hand_cooldown _hand_encounters _hand_brain_inputs _cancel_hand_move _cancel_hand_lift
            _rest_hand_lift _hands_maintenance''',
        'hand_actions': '''
            _hand_motor_safe _hand_move _hand_lift _hand_offer _start_high_five _high_five_contact
            _finish_high_five _sign_pause _sign_attention _receive_sign _sign_action _enrollment_owner
            _hands_command''',
    },
    7: {
        'body_learning': '''
            LEARNING_PAUSE_S LEARNING_CUBE_LOOK_PERIOD_S FOLLOW_SPEED_MMPS FOLLOW_PULSE_S FOLLOW_MAX_DISTANCE_MM
            FOLLOW_AWAY_MM FOLLOW_MIN_CUBE_MM FOLLOW_BASELINE_MIN_S FOLLOW_BASELINE_MAX_S FOLLOW_MIN_SAMPLES
            FOLLOW_TREND_FRACTION _init_motor_learning _save_motor_learning _restore_motor_learning
            _learning_status _stop_following _stop_motor_sessions _learning_open _camera_cube
            _begin_learning_trial _start_body_trial _learning_tick _person_follow_key _observe_follow_targets
            _follow_held _following_tick _follow_driving''',
        'faces': '''
            _on_detection _focus_face FACE_CLOSE_FRACTION FACE_APPROACH_GROWTH FACE_APPROACH_MIN_FRACTION
            _note_face_size ENROLL_SAMPLES ENROLL_SPACING ENROLL_SAMPLE_TIMEOUT ENROLL_STUDY ENROLL_NUDGE
            ENROLL_INCOMPLETE _start_study _still_studying _study_head _check_enrollment _study_samples
            _finish_enrollment''',
        'status': '''
            _on_image _firmware_details diagnostics _camera_reward _camera_effects_status _face_boxes_status
            status''',
        'edge_safety': '''
            _turn_safe _backup_room _edge_note LIFT_EDGE_LEAD_S PUT_DOWN_GRACE_S _edge_guard_applies
            _halt_companion_motion _edge_tick _moving_activity _cliff_retreat_tick _run_retreat_commands
            _back_away FACE_TURN_MMPS FACE_TURN_DEADBAND _follow_face_with_body''',
    },
    8: {
        'cube_activities': '''
            CUBE_WATCH_PERIOD CUBE_GLANCE_PERIOD CUBE_SIDE_FACES CUBE_HALF_MM _cube_watch_tick _watch_cubes
            _world_geometry _world_look CUBE_SEARCH_STEP_RAD CUBE_SEARCH_STEPS _start_cube_search
            CUBE_AIM_TOLERANCE_RAD _cube_search_aim _stop_cube_search _cube_search_tick _start_cube_play
            _stop_cube_play CUBE_DOCK_MMPS CUBE_FAMILY_TYPES _target_cube_id _cube_play_light _cube_play_tick''',
        'fw_dock': '''
            FW_DOCK_ACTIONS FW_DOCK_TIMEOUT _marker_catalog_names _fw_log _on_robot_state_packet _on_dock_event
            _start_fw_dock _stop_fw_dock _pickup_verdict _start_put_down _lift_check_tick _stop_put_down
            PUT_DOWN_BACKUP_MM _put_down_tick _fw_record _fw_dock_worker''',
    },
    9: {
        'companion': '''
            _on_poked _shake_priority _note_touch _hold_shake_face _release_shake_face _end_shake_reaction
            _stop_companion _companion_control_preference _companion_pause_reason _enable_companion
            COMPANION_WAKE_FULL_FOR COMPANION_MAX_SLEEP _companion_sleep_tick _rest_sleep_held _night_id
            _companion_resume_blockers _companion_resume_tick _detect_robot_shake _detect_tap _trigger_lib
            _stop_search _start_explore _stop_explore _explore_tick _search_tick''',
        'brain_loop': '''
            _face_in_view _brain_tick URGENT_REACTIONS _announce_intention _intention_tick
            _finish_intention''',
        'clips': '''
            SITUATION_LABELS
            _build_expression_clip _robot_greeting_busy SHAKE_REACTIONS FAST_REACTIONS _warm_fast_reactions
            _stop_fast_reactions _prepare_fast_reactions _play_fast_reaction _companion_react
            _play_companion_clip _try_play_companion_clip''',
    },
}

# Names robot.py keeps importing even when unused there: tests patch them as cozmonaute.robot.<name>.
KEPT_IN_ROBOT = ('time', 'threading', 'secrets', 'vocalises', 'expression', 'parole', 'couleurs', 'compile_program')


class SplitError(Exception):
    pass


# --- Source helpers -------------------------------------------------------------------------------------------

def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def write(path, text):
    (ROOT / path).write_text(text, encoding='utf-8')


def node_names(node):
    """Names a class-body or module-level statement binds (empty for anything else)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [n.id for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def first_line(node):
    decorators = getattr(node, 'decorator_list', None)
    return min([node.lineno] + [d.lineno for d in decorators or ()])


def find_class(tree, name):
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    return None


def mixin_class(tree):
    found = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.endswith('Mixin')]
    return found[0] if found else None


def segment_bounds(body, index, floor):
    """1-based inclusive line range of body[index] with its leading comments and blank lines."""
    start = body[index - 1].end_lineno + 1 if index else floor
    return start, body[index].end_lineno


def is_docstring(node):
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def add_import_dots(lines, nodes, offset):
    """Add one leading dot to every relative ImportFrom inside nodes (positions from the AST, not a regex)."""
    edits = sorted({(n.lineno, n.col_offset) for node in nodes for n in ast.walk(node)
                    if isinstance(n, ast.ImportFrom) and n.level >= 1}, reverse=True)
    for lineno, col in edits:
        raw = lines[lineno - 1 - offset].encode('utf-8')
        head = raw[col:]
        if not head.startswith(b'from'):
            raise SplitError(f'unexpected import text at line {lineno}: {raw.decode()!r}')
        rest = head[4:]
        dot = col + 4 + (len(rest) - len(rest.lstrip()))
        lines[lineno - 1 - offset] = (raw[:dot] + b'.' + raw[dot:]).decode('utf-8')


def global_loads(code):
    """Names a code object (and the code nested in it) reads as globals or module names."""
    found = set()
    for instruction in dis.get_instructions(code):
        if instruction.opname in ('LOAD_GLOBAL', 'LOAD_NAME', 'LOAD_FROM_DICT_OR_GLOBALS'):
            found.add(instruction.argval)
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            found |= global_loads(const)
    return found


def class_body_loads(module_code, class_name):
    """Names the body of class_name reads with LOAD_NAME (class constants and default values)."""
    for const in module_code.co_consts:
        if isinstance(const, types.CodeType) and const.co_name == class_name:
            return {i.argval for i in dis.get_instructions(const) if i.opname in ('LOAD_NAME', 'LOAD_FROM_DICT_OR_GLOBALS')}
    return set()


def format_from_import(prefix, names):
    """`from x import a, b` wrapped at LINE characters with an aligned parenthesis."""
    one = f'{prefix} import {", ".join(names)}'
    if len(one) <= LINE:
        return one + '\n'
    head = f'{prefix} import ('
    lines, current = [], head
    for index, name in enumerate(names):
        piece = name + (', ' if index < len(names) - 1 else ')')
        if len(current) + len(piece.rstrip()) > LINE and current.strip() not in ('', head.strip()):
            lines.append(current.rstrip())
            current = ' ' * len(head)
        current += piece
    lines.append(current)
    return '\n'.join(lines) + '\n'


def alias_text(alias):
    return alias.name + (f' as {alias.asname}' if alias.asname else '')


# --- Robot imports as a name map --------------------------------------------------------------------------------

def robot_bindings(tree):
    """{bound name: (statement index, alias)} for every top-level import of robot.py, plus import statements."""
    bindings, statements = {}, []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            statements.append(node)
            for alias in node.names:
                bound = alias.asname or alias.name.split('.')[0]
                bindings[bound] = (len(statements) - 1, alias)
    return bindings, statements


def session_import_block(robot_tree, module, needed):
    """Import lines a session module needs, mirroring robot.py's own imports (one more dot)."""
    bindings, statements = robot_bindings(robot_tree)
    chosen = collections.defaultdict(list)
    missing = []
    for name in sorted(needed):
        if name in bindings:
            index, alias = bindings[name]
            chosen[index].append(alias)
        else:
            missing.append(name)
    if missing:
        raise SplitError(f'session/{module}.py needs names robot.py does not import: {", ".join(missing)} '
                         '(defined in robot.py itself? move them first, or add them to a step)')
    out = []
    for index in sorted(chosen):
        node = statements[index]
        aliases = [a for a in node.names if a in chosen[index]]
        if isinstance(node, ast.Import):
            out.extend(f'import {alias_text(a)}\n' for a in aliases)
            continue
        target = node.module or ''
        if node.level == 0:
            prefix = f'from {target}'
        elif node.level == 1 and (target == 'session' or target.startswith('session.')):
            inner = target[len('session.'):] if target.startswith('session.') else ''
            if inner == module:
                raise SplitError(f'session/{module}.py would import from itself: {[a.name for a in aliases]}')
            prefix = f'from .{inner}'
        else:
            prefix = f'from {"." * (node.level + 1)}{target}'
        out.append(format_from_import(prefix, [alias_text(a) for a in aliases]))
    return ''.join(out)


# --- Session modules ------------------------------------------------------------------------------------------

PACKAGE_DOC = '''"""RobotSession, split by domain: one mixin class per module (docs/plans/robot-split.md).

cozmonaute.robot.RobotSession inherits from every mixin here and keeps the core: construction, the motion gate
glue, connection and telemetry, the command pipeline (command/_command), the watchdog and teardown. A mixin is
only a slice of RobotSession: its methods run on the session itself, with the session's state and locks.

Lock discipline (unchanged by the split): one re-entrant self.lock guards the session state; connection_lock,
hand_worker_lock, gaze_motion_lock and life_refresh_lock guard their own resources. Unless a module's docstring
says otherwise, its methods expect the caller to hold self.lock; worker threads take it themselves.

Conventions, enforced by tests/integration/test_session_layout.py and scripts/split_session.py check:
- A mixin has no __init__, no super() and no __slots__; state is created by RobotSession.__init__, which first
  calls each mixin's _init_<domain>_state() (plain assignments without side effects), then does the rest.
- A member name lives in exactly one class of RobotSession's MRO.
- Imports are relative to the package, like robot.py's with one more dot (from .. import vocalizations,
  from ..i18n import _, N_), with plain `import time` / `import threading` (never `from time import monotonic`:
  tests patch cozmonaute.robot.time.monotonic, which is the shared module object).
- Session modules import each other only for names they re-export from robot.py (.common, .limits, a few
  module-level helpers) and never import cozmonaute.robot (no cycles).
- No logging.getLogger(__name__): use the literal 'cozmonaute.robot' so logger names stay stable.
- Members stay in robot.py's original order with their comments, so `git diff --color-moved` shows moves.
"""
'''


def skeleton(module):
    cls, summary = MODULES[module]
    doc = f'"""{summary}\n\nPart of RobotSession; conventions in cozmonaute/session/__init__.py.\n"""\n'
    if cls is None:
        return doc
    return doc + f'\n\nclass {cls}:\n    """{summary}"""\n'


def ensure_skeleton():
    created = []
    folder = ROOT / SESSION
    folder.mkdir(exist_ok=True)
    if not (folder / '__init__.py').exists():
        write(f'{SESSION}/__init__.py', PACKAGE_DOC)
        created.append('__init__')
    for module in MODULES:
        if not (folder / f'{module}.py').exists():
            write(f'{SESSION}/{module}.py', skeleton(module))
            created.append(module)
    return created


def session_trees():
    trees = {}
    for module in MODULES:
        path = ROOT / SESSION / f'{module}.py'
        if path.exists():
            trees[module] = ast.parse(path.read_text(encoding='utf-8'))
    return trees


def module_level_definitions(tree, skip_class=None):
    names = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == skip_class:
            continue
        names.extend(node_names(node))
    return names


# --- Robot wiring -----------------------------------------------------------------------------------------------

def rewire_robot(text):
    """Regenerate robot.py's session import block and RobotSession's bases from the session modules."""
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    block = [SESSION_COMMENT]
    bases = []
    for module, (cls, _summary) in MODULES.items():
        path = ROOT / SESSION / f'{module}.py'
        names = [cls] if cls else []
        if path.exists():
            names += module_level_definitions(ast.parse(path.read_text(encoding='utf-8')), cls)
        if cls:
            bases.append(cls)
        if names:
            block.append(format_from_import(f'from .session.{module}', names))
    session = [i for i, n in enumerate(tree.body)
               if isinstance(n, ast.ImportFrom) and n.level == 1 and (n.module or '').startswith('session')]
    robot = find_class(tree, 'RobotSession')
    # Bases first (later in the file), then the import block, so earlier line numbers stay valid.
    header_end = robot.bases[-1].end_lineno if robot.bases else robot.lineno
    header = format_class_header('RobotSession', bases)
    lines[robot.lineno - 1:header_end] = [header]
    if session:
        if session != list(range(session[0], session[-1] + 1)):
            raise SplitError('robot.py: the session imports must stay contiguous')
        start = tree.body[session[0]].lineno
        if lines[start - 3:start - 1] == SESSION_COMMENT.splitlines(keepends=True):
            start -= 2
        lines[start - 1:tree.body[session[-1]].end_lineno] = block
    else:
        first_def = next(i for i, n in enumerate(tree.body) if isinstance(n, (ast.ClassDef, ast.FunctionDef)))
        last_import = max(i for i, n in enumerate(tree.body[:first_def]) if isinstance(n, (ast.Import, ast.ImportFrom)))
        end = tree.body[last_import].end_lineno
        lines[end:end] = ['\n'] + block
    return ''.join(lines)


def format_class_header(name, bases):
    head = f'class {name}('
    out, current = [], head
    for index, base in enumerate(bases):
        piece = base + ('):' if index == len(bases) - 1 else ', ')
        if len(current) + len(piece.rstrip()) > LINE and current != head:
            out.append(current.rstrip())
            current = ' ' * len(head)
        current += piece
    out.append(current)
    return '\n'.join(out) + '\n'


# --- move -------------------------------------------------------------------------------------------------------

def step_names(step):
    return {module: spec.split() for module, spec in STEPS[step].items()}


def move(step):
    if step not in STEPS:
        raise SplitError(f'unknown step {step}; steps are {sorted(STEPS)} '
                         '(10 and 11 are done by hand; check proves them)')
    created = ensure_skeleton() if step == 0 else []
    missing_files = [m for m in MODULES if not (ROOT / SESSION / f'{m}.py').exists()]
    if missing_files:
        raise SplitError(f'run step 0 first: missing session modules {missing_files}')
    text = read(ROBOT)
    tree = ast.parse(text)
    robot = find_class(tree, 'RobotSession')
    members = {name: i for i, node in enumerate(robot.body) for name in node_names(node)}
    top = {name: i for i, node in enumerate(tree.body) if not isinstance(node, (ast.Import, ast.ImportFrom))
           for name in node_names(node)}
    trees = session_trees()
    placed = {}
    for module, t in trees.items():
        cls = mixin_class(t)
        for name in module_level_definitions(t, cls.name if cls else None):
            placed[name] = module
        for node in cls.body if cls else ():
            for name in node_names(node):
                placed[name] = module
    plan = {}   # module -> {'members': [index], 'top': [index]}
    skipped = []
    for module, names in step_names(step).items():
        chosen = {'members': set(), 'top': set()}
        for name in names:
            if '*' in name or '?' in name:
                hits = [n for n in top if fnmatch.fnmatchcase(n, name) and n != 'RobotSession']
                for hit in hits:
                    chosen['top'].add(top[hit])
                if not hits and not any(fnmatch.fnmatchcase(n, name) for n in placed):
                    raise SplitError(f'{module}: no module-level name matches {name}')
            elif name in members:
                chosen['members'].add(members[name])
            elif name in top:
                chosen['top'].add(top[name])
            elif placed.get(name) == module:
                skipped.append(name)
            elif name in placed:
                raise SplitError(f'{name} is already in session/{placed[name]}.py, not {module}')
            else:
                raise SplitError(f'{name}: no such RobotSession member or robot.py module-level name')
        for kind, body in (('members', robot.body), ('top', tree.body)):
            for index in chosen[kind]:
                partial = set(node_names(body[index])) - set(names)
                if partial and not any('*' in n for n in names):
                    raise SplitError(f'{module}: statement binding {node_names(body[index])} is only partly listed')
        plan[module] = {k: sorted(v) for k, v in chosen.items()}

    lines = text.splitlines(keepends=True)
    moved_nodes = [robot.body[i] for p in plan.values() for i in p['members']] + \
                  [tree.body[i] for p in plan.values() for i in p['top']]
    dotted = list(lines)
    add_import_dots(dotted, moved_nodes, 0)
    removed = set()
    pieces = {}
    class_floor = robot.body[0].lineno if robot.body else robot.end_lineno
    for module, p in plan.items():
        member_text = []
        for index in p['members']:
            if index == 0:
                raise SplitError('the first statement of RobotSession cannot move')
            start, end = segment_bounds(robot.body, index, class_floor)
            member_text.append(''.join(dotted[start - 1:end]))
            removed.update(range(start, end + 1))
        top_text = []
        for index in p['top']:
            start, end = segment_bounds(tree.body, index, 1)
            top_text.append(''.join(dotted[start - 1:end]))
            removed.update(range(start, end + 1))
        pieces[module] = (top_text, member_text)

    new_robot = ''.join(line for number, line in enumerate(lines, 1) if number not in removed)
    for module, (top_text, member_text) in pieces.items():
        write(f'{SESSION}/{module}.py', fill_module(module, top_text, member_text))
    new_robot = rewire_robot(new_robot)
    robot_tree = ast.parse(new_robot)
    for module in MODULES:
        if module in pieces or step == 0:
            source = read(f'{SESSION}/{module}.py')
            write(f'{SESSION}/{module}.py', with_imports(module, source, robot_tree))
    write(ROBOT, new_robot)
    moved = sum(len(p['members']) + len(p['top']) for p in plan.values())
    print(f'step {step}: moved {moved} statements into {", ".join(plan)}'
          + (f'; created {", ".join(created)}' if created else '')
          + (f'; already moved: {" ".join(skipped)}' if skipped else ''))
    print(f'robot.py: {len(lines)} -> {len(new_robot.splitlines())} lines. '
          f'Next: python scripts/split_session.py check --base <base commit>')


def fill_module(module, top_text, member_text):
    source = read(f'{SESSION}/{module}.py')
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    if lines and not lines[-1].endswith('\n'):
        lines[-1] += '\n'
    cls = mixin_class(tree)
    if member_text:
        if cls is None:
            raise SplitError(f'session/{module}.py has no mixin class for class members')
        lines[cls.end_lineno:cls.end_lineno] = member_text
    if top_text:
        if cls is not None:
            at = first_line(cls) - 1
            while at > 0 and not lines[at - 1].strip():
                at -= 1
            block = [t if t.startswith('\n') else '\n\n' + t for t in top_text]
            lines[at:at] = block
        else:
            lines.extend(top_text)
    return ''.join(lines)


def with_imports(module, source, robot_tree):
    """Replace the import block after the module docstring with the imports the module needs."""
    tree = ast.parse(source)
    body = tree.body
    start = 1 if body and is_docstring(body[0]) else 0
    end = start
    while end < len(body) and isinstance(body[end], (ast.Import, ast.ImportFrom)):
        end += 1
    rest = body[end:]
    code = compile(source, f'{SESSION}/{module}.py', 'exec')
    defined = set(module_level_definitions(tree))
    cls = mixin_class(tree)
    needed = global_loads(code)
    own = set()
    if cls is not None:
        own = {name for node in cls.body for name in node_names(node)}
        robot = find_class(robot_tree, 'RobotSession')
        foreign = {name for node in robot.body for name in node_names(node)}
        for t_module, t in session_trees().items():
            other = mixin_class(t)
            if t_module != module and other is not None:
                foreign |= {name for node in other.body for name in node_names(node)}
        crossing = (class_body_loads(code, cls.name) - own) & foreign
        if crossing:
            raise SplitError(f'{cls.name}: class body reads class attributes defined in other classes: '
                             f'{", ".join(sorted(crossing))} (move them in the same step)')
    needed -= defined | own | set(dir(builtins))
    needed = {n for n in needed if not (n.startswith('__') and n.endswith('__'))}
    imports = session_import_block(robot_tree, module, needed)
    lines = source.splitlines(keepends=True)
    head_end = body[start - 1].end_lineno if start else 0
    tail_start = (body[end - 1].end_lineno if end > start else head_end) + 1
    tail = ''.join(lines[tail_start - 1:]).lstrip('\n')
    head = ''.join(lines[:head_end])
    out = head + ('\n' + imports if imports else '')
    if tail:
        definition = isinstance(rest[0], (ast.ClassDef, ast.FunctionDef))
        out += ('\n\n' if definition else '\n') + tail
    return out


# --- check ------------------------------------------------------------------------------------------------------

def extract(rev, folder):
    """The cozmonaute package and scripts of rev, unpacked in folder."""
    archive = subprocess.run(['git', '-C', str(ROOT), 'archive', '--format=tar', rev, 'cozmonaute', 'scripts'],
                             check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(folder, filter='data')
    return Path(folder)


def split_files(root):
    """robot.py and the session modules under root, as (path, dotted module name)."""
    files = [(root / ROBOT, 'cozmonaute.robot')]
    folder = root / SESSION
    if folder.is_dir():
        files += [(path, f'cozmonaute.session.{path.stem}') for path in sorted(folder.glob('*.py'))
                  if path.stem != '__init__']
    return files


class Normalize(ast.NodeTransformer):
    """Make a moved node comparable: absolute imports, __name__ replaced by the module's name."""
    def __init__(self, module):
        self.module = module
        self.package = module.rsplit('.', 1)[0]

    def visit_ImportFrom(self, node):
        if node.level:
            parts = self.package.split('.')
            parts = parts[:len(parts) - (node.level - 1)]
            node = ast.ImportFrom(module='.'.join(parts + ([node.module] if node.module else [])),
                                  names=node.names, level=0)
        return node

    def visit_Name(self, node):
        if node.id == '__name__' and isinstance(node.ctx, ast.Load):
            return ast.Constant(self.module)
        return node


def definitions(root):
    """{(kind, name): [(file, normalized dump)]}: RobotSession and mixin members, and module-level names."""
    found = collections.defaultdict(list)
    for path, module in split_files(root):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.ClassDef) and (node.name == 'RobotSession' or node.name.endswith('Mixin')):
                for member in node.body:
                    for name in node_names(member):
                        dump = ast.dump(Normalize(module).visit(copy_node(member)))
                        found['member', name].append((f'{path.relative_to(root)}:{node.name}', dump))
                continue
            for name in node_names(node):
                found['top', name].append((str(path.relative_to(root)), ast.dump(Normalize(module).visit(copy_node(node)))))
    return found


def copy_node(node):
    return copy.deepcopy(node)


def comments(root):
    found = collections.Counter()
    for path, _module in split_files(root):
        with path.open('rb') as handle:
            for token in tokenize.tokenize(handle.readline):
                if token.type == tokenize.COMMENT:
                    found[token.string.strip()] += 1
    return found


def messages(root):
    found = runpy.run_path(str(root / 'scripts/check_locales.py'))['server_messages']()
    return collections.Counter({text: len(places) for text, places in found.items()})


def functions_of(cls):
    """(name, function) for every function an RobotSession class defines directly (properties unwrapped)."""
    for name, value in vars(cls).items():
        if isinstance(value, (staticmethod, classmethod)):
            value = value.__func__
        if isinstance(value, property):
            for part in (value.fget, value.fset, value.fdel):
                if part is not None:
                    yield name, part
        elif isinstance(value, types.FunctionType):
            yield name, value


def runtime_checks(problems, notes):
    sys.path.insert(0, str(ROOT))
    import importlib
    robot = importlib.import_module('cozmonaute.robot')
    if Path(robot.__file__).resolve() != (ROOT / ROBOT).resolve():
        problems.append(f'imported {robot.__file__}, not this checkout: run with the right interpreter or cwd')
        return
    session_classes = [c for c in robot.RobotSession.__mro__ if c.__module__.startswith('cozmonaute.')]
    readers = collections.defaultdict(list)   # global name -> [(function label, module)]
    for cls in session_classes:
        for name, function in functions_of(cls):
            label = f'{cls.__name__}.{name}'
            for loaded in global_loads(function.__code__):
                readers[loaded].append((label, function.__globals__['__name__']))
                if loaded not in function.__globals__ and not hasattr(builtins, loaded):
                    problems.append(f'{label}: global {loaded} is not defined in {function.__globals__["__name__"]}')
                elif (loaded in function.__globals__ and hasattr(robot, loaded) and not loaded.startswith('__')
                      and function.__globals__[loaded] is not getattr(robot, loaded)):
                    problems.append(f'{label}: global {loaded} is not the object cozmonaute.robot.{loaded}')
    for name in KEPT_IN_ROBOT:
        if not hasattr(robot, name):
            problems.append(f'cozmonaute.robot.{name} is gone: tests patch it')
    for action, handler in getattr(robot.RobotSession, 'COMMAND_HANDLERS', {}).items():
        if not callable(getattr(robot.RobotSession, handler, None)):
            problems.append(f'COMMAND_HANDLERS[{action!r}] = {handler!r} is not a method of RobotSession')
    # Patch targets in tests and the simulator.
    pattern = re.compile(r"""patch\(\s*['"](cozmonaute\.(?:robot|session\.\w+))\.(\w+)((?:\.\w+)*)['"]""")
    sources = sorted((ROOT / 'tests').rglob('*.py')) + sorted((ROOT / 'cozmonaute/simulateur').rglob('*.py'))
    targets = 0
    for path in sources:
        text = path.read_text(encoding='utf-8')
        for match in pattern.finditer(text):
            module_name, name, deeper = match.groups()
            where = f'{path.relative_to(ROOT)}:{text.count(chr(10), 0, match.start()) + 1}'
            targets += 1
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                problems.append(f'{where}: patch target module {module_name} does not exist')
                continue
            if not hasattr(module, name):
                problems.append(f'{where}: {module_name}.{name} does not exist')
                continue
            if deeper and isinstance(getattr(module, name), types.ModuleType):
                continue   # patches an attribute of a shared module object
            for label, reader_module in readers.get(name, ()):
                if reader_module != module_name:
                    problems.append(f'{where}: patch({module_name}.{name}) misses {label}; '
                                    f'retarget to {reader_module}.{name}')
    notes.append(f'{targets} patch targets checked')
    # Imports from cozmonaute.robot / cozmonaute.session in tests and the package.
    for path in sorted((ROOT / 'tests').rglob('*.py')) + sorted((ROOT / 'cozmonaute').rglob('*.py')):
        relative = path.relative_to(ROOT)
        package = '.'.join(relative.with_suffix('').parts[:-1])
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError as error:
            problems.append(f'{relative}: {error}')
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            target = node.module or ''
            if node.level:
                parts = package.split('.')
                parts = parts[:len(parts) - (node.level - 1)]
                target = '.'.join(parts + ([node.module] if node.module else []))
            if target != 'cozmonaute.robot' and not target.startswith('cozmonaute.session'):
                continue
            module = importlib.import_module(target)
            for alias in node.names:
                if alias.name != '*' and not hasattr(module, alias.name):
                    try:
                        importlib.import_module(f'{target}.{alias.name}')
                    except ImportError:
                        problems.append(f'{relative}:{node.lineno}: from {target} import {alias.name} fails')


def static_checks(problems):
    folder = ROOT / SESSION
    for path in sorted(folder.glob('*.py')):
        text = path.read_text(encoding='utf-8')
        relative = path.relative_to(ROOT)
        tree = ast.parse(text)
        for node in ast.walk(tree):
            target = None
            if isinstance(node, ast.ImportFrom):
                target = node.module or ''
                if node.level:
                    package = ['cozmonaute', 'session'][:3 - node.level]
                    target = '.'.join(package + ([node.module] if node.module else []))
                if target == 'cozmonaute':
                    target = 'cozmonaute.robot' if 'robot' in [a.name for a in node.names] else target
            elif isinstance(node, ast.Import):
                target = 'cozmonaute.robot' if 'cozmonaute.robot' in [a.name for a in node.names] else None
            if target == 'cozmonaute.robot':
                problems.append(f'{relative}:{node.lineno}: session modules must not import cozmonaute.robot')
            if (isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'getLogger'
                    and any(isinstance(a, ast.Name) and a.id == '__name__' for a in node.args)):
                problems.append(f'{relative}:{node.lineno}: getLogger(__name__); use the literal \'cozmonaute.robot\'')
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in ('time', 'threading', 'secrets'):
                problems.append(f'{relative}:{node.lineno}: `from {node.module} import` escapes '
                                f'cozmonaute.robot.{node.module} patches; use `import {node.module}`')
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.endswith('Mixin'):
                for member in node.body:
                    if node_names(member) and node_names(member)[0] in ('__init__', '__slots__'):
                        problems.append(f'{relative}: {node.name} defines {node_names(member)[0]}')
                if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'super'
                       for n in ast.walk(node)):
                    problems.append(f'{relative}: {node.name} calls super()')
    modules = ['cozmonaute.session'] + [f'cozmonaute.session.{p.stem}' for p in sorted(folder.glob('*.py'))
                                        if p.stem != '__init__'] + ['cozmonaute.robot']
    for module in modules:
        result = subprocess.run([sys.executable, '-c', f'import {module}'], cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            problems.append(f'import {module} fails alone: {result.stderr.strip().splitlines()[-1]}')


def report():
    tree = ast.parse(read(ROBOT))
    robot = find_class(tree, 'RobotSession')
    methods = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in robot.body)
    lines = [f'robot.py: {len(read(ROBOT).splitlines())} lines, RobotSession defines {methods} methods itself']
    for path in sorted((ROOT / SESSION).glob('*.py')):
        t = ast.parse(path.read_text(encoding='utf-8'))
        cls = mixin_class(t)
        members = sum(len(node_names(n)) for n in cls.body) if cls else len(module_level_definitions(t))
        if members:
            lines.append(f'  session/{path.name}: {len(path.read_text(encoding="utf-8").splitlines())} lines, '
                         f'{members} names')
    return '\n'.join(lines)


# --- check: command registry (step 10) --------------------------------------------------------------------------
#
# Step 10 replaces the final if/elif chain of RobotSession._command by COMMAND_HANDLERS and one _cmd_* method per
# branch (cozmonaute/session/commands.py). It is not a pure move, so check proves it by substitution instead:
#   - each _cmd_* body is its old branch with the CONTEXT_FIELDS names read as ctx.<field> (plus a final
#     `return enrolling` when the branch assigns enrolling), and its signature is (self, action, c, data, ctx);
#   - COMMAND_HANDLERS maps exactly the chain's actions, one handler per branch;
#   - the new _command is the old one with the chain replaced by DISPATCH_TEMPLATE and, optionally, the guard
#     tuple literals read through GUARD_TUPLES class constants that hold the very same literals.

COMMANDS = 'cozmonaute/session/commands.py'
# _command local -> CommandContext field, in CommandContext's (positional) order.
CONTEXT_FIELDS = {'_user': 'user', 'plan': 'plan', 'audio': 'audio', 'clip': 'clip',
                  'early_stop_confirmed': 'early_stop_confirmed', 'stop_confirmed': 'stop_confirmed'}
STOP_ONLY_FIELDS = ('early_stop_confirmed', 'stop_confirmed')
HANDLER_ARGS = ('self', 'action', 'c', 'data', 'ctx')
GUARD_TUPLES = ('STOP_LATCHED_ACTIONS', 'INTERRUPTING_ACTIONS')
DISPATCH_TEMPLATE = '''\
handler = self.COMMAND_HANDLERS.get(action)
if handler is None:
    raise ValueError(_('Unknown command.'))
enrolling = getattr(self, handler)(action, c, data, CommandContext(
    _user, plan, audio, clip,
    early_stop_confirmed if action == 'stop' else None,
    stop_confirmed if action == 'stop' else None))
'''
REGISTRY_NAMES = ('_command', 'COMMAND_HANDLERS', 'CommandContext') + GUARD_TUPLES


def class_member(root_tree, class_name, member):
    cls = find_class(root_tree, class_name)
    for node in cls.body if cls else ():
        if member in node_names(node):
            return node
    return None


def statement_lists(node):
    """Every statement list directly under node and its descendants (bodies, else branches, handlers)."""
    for child in ast.walk(node):
        for field in ('body', 'orelse', 'finalbody'):
            value = getattr(child, field, None)
            if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
                yield value


def action_keys(test):
    """Actions an `action == 'x'` / `action in ('x', 'y')` test selects, or None for any other test."""
    if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == 'action'
            and len(test.ops) == 1):
        return None
    right = test.comparators[0]
    if isinstance(test.ops[0], ast.Eq) and isinstance(right, ast.Constant) and isinstance(right.value, str):
        return [right.value]
    if (isinstance(test.ops[0], ast.In) and isinstance(right, ast.Tuple)
            and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in right.elts)):
        return [e.value for e in right.elts]
    return None


def find_dispatch_chain(function):
    """(statement list, index) of the if/elif chain that starts with `action == 'called_by_name'`, or None."""
    for body in statement_lists(function):
        for index, node in enumerate(body):
            if isinstance(node, ast.If) and action_keys(node.test) == ['called_by_name']:
                return body, index
    return None


def chain_branches(node):
    """([(actions, body)], final else body) of an if/elif chain."""
    branches = []
    while True:
        keys = action_keys(node.test)
        if keys is None:
            raise SplitError(f'line {node.lineno}: dispatch branch is not an action test')
        branches.append((keys, node.body))
        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            node = node.orelse[0]
            continue
        return branches, node.orelse


def names_in(nodes, ctx_type):
    found = set()
    for node in nodes:
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ctx_type):
                found.add(n.id)
            elif ctx_type is ast.Store and isinstance(n, (ast.Import, ast.ImportFrom)):
                found |= {a.asname or a.name.split('.')[0] for a in n.names}
            elif ctx_type is ast.Store and isinstance(n, ast.ExceptHandler) and n.name:
                found.add(n.name)
    return found


class ContextRename(ast.NodeTransformer):
    """Read the _command locals a handler receives through ctx (CONTEXT_FIELDS)."""
    def visit_Name(self, node):
        if node.id in CONTEXT_FIELDS and isinstance(node.ctx, ast.Load):
            return ast.Attribute(value=ast.Name(id='ctx', ctx=ast.Load()), attr=CONTEXT_FIELDS[node.id],
                                 ctx=ast.Load())
        return node


class GuardTuples(ast.NodeTransformer):
    """Replace self.<guard tuple constant> by the literal tuple the constant holds."""
    def __init__(self, values):
        self.values = values

    def visit_Attribute(self, node):
        if (node.attr in self.values and isinstance(node.value, ast.Name) and node.value.id == 'self'
                and isinstance(node.ctx, ast.Load)):
            return copy.deepcopy(self.values[node.attr])
        return self.generic_visit(node)


def dump_statements(statements, module):
    wrapper = ast.Module(body=copy.deepcopy(list(statements)), type_ignores=[])
    return ast.dump(Normalize(module).visit(wrapper))


def command_registry_check(base_root, problems, notes):
    """Prove step 10 by substitution. Returns the names it verified (None when the step does not apply)."""
    base_tree = ast.parse((base_root / ROBOT).read_text(encoding='utf-8'))
    head_tree = ast.parse(read(ROBOT))
    commands_path = ROOT / COMMANDS
    if not commands_path.exists():
        return None
    commands_tree = ast.parse(commands_path.read_text(encoding='utf-8'))
    mixin = find_class(commands_tree, 'CommandsMixin')
    old_command = class_member(base_tree, 'RobotSession', '_command')
    if mixin is None or old_command is None or not any('COMMAND_HANDLERS' in node_names(n) for n in mixin.body):
        return None
    located = find_dispatch_chain(old_command)
    if located is None:
        return None   # base already has the registry: the usual pure-move comparison applies
    before = len(problems)
    verified = set(REGISTRY_NAMES)
    parent, index = located
    try:
        branches, final = chain_branches(parent[index])
    except SplitError as error:
        problems.append(f'command registry: {error}')
        return verified
    template = ast.parse(DISPATCH_TEMPLATE).body
    if dump_statements(final, 'cozmonaute.robot') != dump_statements(template[1].body, 'cozmonaute.robot'):
        problems.append("command registry: the old chain does not end with raise ValueError(_('Unknown command.'))")
    # CommandContext: a NamedTuple with the CONTEXT_FIELDS fields in order, all but the first defaulting to None.
    context = find_class(commands_tree, 'CommandContext')
    fields = [n for n in context.body if isinstance(n, ast.AnnAssign)] if context else []
    if (context is None or [ast.dump(b) for b in context.bases] != [ast.dump(ast.Name('NamedTuple', ast.Load()))]
            or [f.target.id for f in fields] != list(CONTEXT_FIELDS.values())
            or fields[0].value is not None
            or not all(isinstance(f.value, ast.Constant) and f.value.value is None for f in fields[1:])):
        problems.append(f'command registry: CommandContext must be a NamedTuple with fields '
                        f'{", ".join(CONTEXT_FIELDS.values())} (all but the first defaulting to None)')
    # COMMAND_HANDLERS: a literal {action: method name}, one handler per old branch.
    table_node = next(n for n in mixin.body if 'COMMAND_HANDLERS' in node_names(n))
    value = table_node.value
    if not (isinstance(value, ast.Dict) and all(isinstance(k, ast.Constant) and isinstance(k.value, str)
                                                and isinstance(v, ast.Constant) and isinstance(v.value, str)
                                                for k, v in zip(value.keys, value.values))):
        problems.append('command registry: COMMAND_HANDLERS must be a literal dict of strings')
        return verified
    keys = [k.value for k in value.keys]
    table = dict(zip(keys, (v.value for v in value.values)))
    duplicates = sorted(k for k, n in collections.Counter(keys).items() if n > 1)
    if duplicates:
        problems.append(f'command registry: COMMAND_HANDLERS repeats {duplicates}')
    chain_actions = [k for actions, _body in branches for k in actions]
    if sorted(set(chain_actions)) != sorted(table) or len(chain_actions) != len(set(chain_actions)):
        problems.append(f'command registry: COMMAND_HANDLERS actions {sorted(table)} differ from the old chain\'s '
                        f'{sorted(chain_actions)}')
    methods = {n.name: n for n in mixin.body if isinstance(n, ast.FunctionDef)}
    handlers = [n for n in methods if n.startswith('_cmd_')]
    orphans = sorted(set(handlers) - set(table.values()))
    if orphans:
        problems.append(f'command registry: handlers missing from COMMAND_HANDLERS: {orphans}')
    # Names the old branches may read from _command: what a handler receives, plus what it assigns itself.
    command_locals = names_in(old_command.body, ast.Store) | {a.arg for a in old_command.args.args
                                                                + old_command.args.kwonlyargs}
    received = {'self', 'action', 'c', 'data'} | set(CONTEXT_FIELDS)
    outer = next(i for i, n in enumerate(old_command.body) if n.lineno <= parent[index].lineno <= n.end_lineno)
    read_after = names_in(old_command.body[outer + 1:] + parent[index + 1:], ast.Load)
    signature = ast.dump(ast.parse(f'def f({", ".join(HANDLER_ARGS)}):\n    pass').body[0].args)
    used = set()
    for actions, body in branches:
        names = sorted({table.get(k) for k in actions})
        label = '/'.join(actions)
        if len(names) != 1 or names[0] is None:
            problems.append(f'command registry: actions {label} must map to one handler, not {names}')
            continue
        name = names[0]
        if name in used:
            problems.append(f'command registry: {name} handles two branches')
        used.add(name)
        handler = methods.get(name)
        if handler is None:
            problems.append(f'command registry: CommandsMixin has no method {name} (for {label})')
            continue
        loads, stores = names_in(body, ast.Load), names_in(body, ast.Store)
        leaked = (loads & command_locals) - received - stores
        if leaked:
            problems.append(f'command registry: branch {label} reads _command locals {sorted(leaked)}')
        clobbered = stores & (received | {'ctx'})
        if clobbered or 'ctx' in loads:
            problems.append(f'command registry: branch {label} assigns or reads {sorted(clobbered | {"ctx"} & loads)}')
        if (stores & read_after) - {'enrolling'}:
            problems.append(f'command registry: branch {label} sets {sorted((stores & read_after) - {"enrolling"})}, '
                            'read by _command after the dispatch')
        if any(isinstance(n, ast.Return) and n.value is not None for n in ast.walk(ast.Module(body, []))):
            problems.append(f'command registry: branch {label} returns a value')
        if set(actions) != {'stop'} and loads & set(STOP_ONLY_FIELDS):
            problems.append(f'command registry: branch {label} reads {sorted(loads & set(STOP_ONLY_FIELDS))}, '
                            'which only Stop receives')
        if ast.dump(handler.args) != signature or handler.decorator_list or handler.returns:
            problems.append(f'command registry: {name} must be a plain def {name}({", ".join(HANDLER_ARGS)})')
        expected = [ContextRename().visit(statement) for statement in copy.deepcopy(body)]
        if 'enrolling' in stores:
            expected.append(ast.Return(value=ast.Name(id='enrolling', ctx=ast.Load())))
        if dump_statements(expected, 'cozmonaute.robot') != dump_statements(handler.body,
                                                                             'cozmonaute.session.commands'):
            problems.append(f'command registry: {name} is not the old branch {label} after substitution')
    # _command: the old one with the chain replaced by the dispatch, guard tuples read through constants.
    guards = {}
    for owner in (mixin, find_class(head_tree, 'RobotSession')):
        for node in owner.body if owner else ():
            for name in set(node_names(node)) & set(GUARD_TUPLES):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple) and all(
                        isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.value.elts):
                    guards[name] = node.value
                else:
                    problems.append(f'command registry: {name} must be a tuple of strings')
    new_command = class_member(head_tree, 'RobotSession', '_command')
    expected = copy.deepcopy(old_command)
    expected_parent, expected_index = find_dispatch_chain(expected)
    expected_parent[expected_index:expected_index + 1] = template
    actual = GuardTuples(guards).visit(copy.deepcopy(new_command)) if new_command else None
    if actual is None or dump_statements([expected], 'cozmonaute.robot') != dump_statements([actual],
                                                                                            'cozmonaute.robot'):
        problems.append('command registry: _command is not the old one with the chain replaced by the dispatch')
    if len(problems) == before:
        notes.append(f'command registry: {len(branches)} branches, {len(table)} actions, {len(used)} handlers '
                     f'equal by substitution; _command equal with the dispatch'
                     + (f' and {", ".join(sorted(guards))}' if guards else ''))
    return verified | set(handlers)


# --- check: __init__ split (step 11) ----------------------------------------------------------------------------
#
# Step 11 splits RobotSession.__init__: every inert assignment (INERT_RULES) moves, in its original relative order,
# into one _init_<domain>_state() method of the class that owns the attributes, and __init__ calls those methods
# before its remaining (effectful) statements, which keep their exact original order. check proves it twice:
#   - statically: __init__ with each _init_*_state() call inlined has the same effectful statements in the same
#     order, the same multiset of inert statements, and the same attribute assignment counts (also counting the
#     helpers __init__ calls, like _reset_world); no effectful statement whose relative order with an inert one
#     changed can observe the difference (it neither assigns nor getattr()s the attribute, nor reads it early);
#   - at run time: a session built at REV and one built in the working tree (threads not started, user data
#     redirected to a temporary directory) have the same vars() with normalized values, and RobotSession has the
#     same class constants.
# INERT_RULES: a literal, an empty or literal container, deque() or deque(maxlen=<literal>), float('inf'/'-inf'),
# math.inf, _('<literal>'), or a call without arguments to INERT_CONSTRUCTORS. These classes were read: they only
# build in-memory state (no disk, environment, clock, random or other global state, apart from _() like
# _('<literal>')). CubeReactionGame and expression.VariantChooser create random.Random() (seeded from the OS), so,
# like random.Random() itself, they stay effectful.
INERT_CONSTRUCTORS = ('threading.Lock', 'threading.RLock', 'threading.Event', 'regard.GazeState', 'TableMemory',
                      'SlotAllocator', 'ProgramRun', 'NavigationRun', 'vocalises.Personality', 'parole.Vocabulary')
STATE_METHOD = re.compile(r'_init_\w+_state$')
SNAPSHOT = r'''
import collections, json, os, sys
from unittest.mock import patch
root = sys.argv[1]
sys.path.insert(0, root)
import cozmonaute.robot as robot
assert os.path.realpath(robot.__file__).startswith(os.path.realpath(root) + os.sep), robot.__file__
PRIMITIVE = (type(None), bool, int, float, complex, str, bytes)
CONTAINERS = (list, tuple, set, frozenset, dict, collections.deque)

def plain(value):
    """repr of a primitive or of a container of plain values (sets sorted), else None."""
    if isinstance(value, PRIMITIVE):
        return repr(value)
    if type(value) not in CONTAINERS:
        return None
    if isinstance(value, dict):
        items = [(plain(k), plain(v)) for k, v in value.items()]
        return None if any(None in pair for pair in items) else 'dict{' + ', '.join(f'{k}: {v}' for k, v in items) + '}'
    items = [plain(item) for item in value]
    if None in items:
        return None
    if isinstance(value, (set, frozenset)):
        items.sort()
    extra = f' maxlen={value.maxlen}' if isinstance(value, collections.deque) else ''
    return f'{type(value).__name__}[{", ".join(items)}]{extra}'

def normalize(value):
    text = plain(value)
    return text if text is not None else f'<{type(value).__module__}.{type(value).__qualname__}>'

with patch('threading.Thread'), patch('secrets.token_hex', return_value='0' * 32):
    session = robot.RobotSession()
state = {name: normalize(value) for name, value in vars(session).items()}
constants = {name: normalize(getattr(robot.RobotSession, name)) for name in dir(robot.RobotSession)
             if name.isupper() and not callable(getattr(robot.RobotSession, name))}
session.client, session.phase = None, 'disconnected'
with patch('threading.Thread'):
    session.close()
print(json.dumps({'state': state, 'constants': constants}))
'''


def dotted_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = dotted_name(node.value)
        return head and f'{head}.{node.attr}'
    return None


def inert_value(node):
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return inert_value(node.operand)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(inert_value(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return all(k is not None and inert_value(k) and inert_value(v) for k, v in zip(node.keys, node.values))
    if isinstance(node, ast.Attribute):
        return dotted_name(node) == 'math.inf'
    if isinstance(node, ast.Call):
        name, args, keywords = dotted_name(node.func), node.args, node.keywords
        literal = len(args) == 1 and not keywords and isinstance(args[0], ast.Constant)
        if name in ('set', 'dict', 'list', 'tuple', 'deque') + INERT_CONSTRUCTORS and not args and not keywords:
            return True
        if (name == 'deque' and not args and [k.arg for k in keywords] == ['maxlen']
                and isinstance(keywords[0].value, ast.Constant)):
            return True
        if name == 'float' and literal and args[0].value in ('inf', '-inf'):
            return True
        if name == '_' and literal and isinstance(args[0].value, str):
            return True
    return False


def self_attributes(target):
    """Attribute names of a `self.x` or `self.x, self.y` target, or None for any other target."""
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == 'self':
        return [target.attr]
    if isinstance(target, ast.Tuple):
        names = [self_attributes(e) for e in target.elts]
        return None if None in names else [n for part in names for n in part]
    return None


def inert_statement(node):
    return (isinstance(node, ast.Assign) and all(self_attributes(t) is not None for t in node.targets)
            and inert_value(node.value))


def assigned_attributes(node):
    return [n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)
            and isinstance(n.value, ast.Name) and n.value.id == 'self']


def session_methods(root):
    """{name: FunctionDef} over RobotSession and every mixin under root."""
    methods = {}
    for path, _module in split_files(root):
        for node in ast.parse(path.read_text(encoding='utf-8')).body:
            if isinstance(node, ast.ClassDef) and (node.name == 'RobotSession' or node.name.endswith('Mixin')):
                for member in node.body:
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        methods[member.name] = member
    return methods


def self_call(node):
    """The method name of a bare `self.m()` statement, else None."""
    if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and not node.value.args
            and not node.value.keywords and isinstance(node.value.func, ast.Attribute)
            and isinstance(node.value.func.value, ast.Name) and node.value.func.value.id == 'self'):
        return node.value.func.attr
    return None


def reach(node, methods):
    """What a statement can do to the session, following the session methods it names (self.m), transitively:
    (attributes assigned, attributes read, attributes named in getattr/hasattr, dynamic access seen)."""
    stores, loads, named, dynamic = set(), set(), set(), False
    todo, seen = [node], set()
    while todo:
        current = todo.pop()
        for n in ast.walk(current):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == 'self':
                if isinstance(n.ctx, ast.Store):
                    stores.add(n.attr)
                else:
                    loads.add(n.attr)
                    if n.attr in methods and n.attr not in seen:
                        seen.add(n.attr)
                        todo.append(methods[n.attr])
                if n.attr == '__dict__':
                    dynamic = True
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.args
                  and isinstance(n.args[0], ast.Name) and n.args[0].id == 'self'):
                if n.func.id in ('getattr', 'hasattr', 'setattr', 'delattr'):
                    if len(n.args) > 1 and isinstance(n.args[1], ast.Constant):
                        named.add(n.args[1].value)
                    else:
                        dynamic = True
                elif n.func.id == 'vars':
                    dynamic = True
    return stores, loads, named, dynamic


def init_sequence(root, problems, label):
    """(statements of RobotSession.__init__ with every _init_*_state() call inlined, methods, state methods)."""
    methods = session_methods(root)
    init = methods['__init__']
    state_methods = {name for name in methods if STATE_METHOD.match(name)}
    sequence, called = [], []
    for node in init.body:
        name = self_call(node)
        if name in state_methods:
            called.append(name)
            body = [n for n in methods[name].body if not is_docstring(n)]
            if methods[name].args.args[1:] or methods[name].args.kwonlyargs or methods[name].args.vararg:
                problems.append(f'{label}: {name} takes arguments')
            for statement in body:
                if not inert_statement(statement):
                    problems.append(f'{label}: {name} line {statement.lineno} is not an inert assignment')
            sequence.extend(body)
        else:
            sequence.append(node)
    for name in sorted(state_methods):
        if called.count(name) != 1:
            problems.append(f'{label}: __init__ calls {name} {called.count(name)} times (once expected)')
        others = [m for m, f in methods.items() if m != '__init__' and any(
            isinstance(n, ast.Attribute) and n.attr == name for n in ast.walk(f))]
        if others:
            problems.append(f'{label}: {name} is used outside __init__ ({", ".join(sorted(others))})')
    return sequence, methods, state_methods


def chain_assignments(sequence, methods, state_methods):
    """Counter of attributes assigned by the sequence and by the session helpers it calls (one level)."""
    counts = collections.Counter()
    for node in sequence:
        counts.update(assigned_attributes(node))
        for n in ast.walk(node):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                    and n.func.value.id == 'self' and n.func.attr in methods and n.func.attr not in state_methods):
                counts.update(assigned_attributes(methods[n.func.attr]))
    return counts


def init_order_check(base_root, problems, notes):
    """Static half of the step 11 proof; returns the names it allows to be new or changed."""
    before, methods_before, _states = init_sequence(base_root, problems, 'REV')
    after, methods, state_methods = init_sequence(ROOT, problems, 'working tree')
    key = ast.dump
    effects_before = [key(n) for n in before if not inert_statement(n)]
    effects_after = [key(n) for n in after if not inert_statement(n)]
    if effects_before != effects_after:
        listed_before = [n for n in before if not inert_statement(n)]
        listed_after = [n for n in after if not inert_statement(n)]
        matcher = difflib.SequenceMatcher(a=effects_before, b=effects_after, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag != 'equal':
                problems.append(f'__init__: effectful statements differ ({tag}): REV '
                                f'{"; ".join(ast.unparse(n) for n in listed_before[i1:i2]) or "-"} | working tree '
                                f'{"; ".join(ast.unparse(n) for n in listed_after[j1:j2]) or "-"}')
    inert_before = collections.Counter(key(n) for n in before if inert_statement(n))
    inert_after = collections.Counter(key(n) for n in after if inert_statement(n))
    for dump in sorted((inert_before - inert_after) + (inert_after - inert_before)):
        side = 'lost' if inert_before[dump] > inert_after[dump] else 'added'
        node = next(n for n in before + after if key(n) == dump)
        problems.append(f'__init__: inert assignment {side}: {ast.unparse(node)}')
    counts_before = chain_assignments(before, methods_before, set())
    counts_after = chain_assignments(after, methods, state_methods)
    for name in sorted(set(counts_before) | set(counts_after)):
        if counts_before[name] != counts_after[name]:
            problems.append(f'__init__: self.{name} assigned {counts_after[name]} times in the init chain '
                            f'(REV: {counts_before[name]})')
    # Relative order of each (inert, effectful) pair: a change must be invisible to the effectful statement.
    position_before = {id(n): i for i, n in enumerate(before)}
    order_after = {key(n): [] for n in after}
    for i, n in enumerate(after):
        order_after[key(n)].append(i)
    rank = {}
    used = collections.Counter()
    for n in before:
        k = key(n)
        rank[id(n)] = order_after[k][used[k]] if used[k] < len(order_after.get(k, ())) else None
        used[k] += 1
    effects = [n for n in before if not inert_statement(n)]
    reached = {id(e): reach(e, methods) for e in effects}
    for s in (n for n in before if inert_statement(n)):
        if rank[id(s)] is None:
            continue
        names = {a for t in s.targets for a in self_attributes(t)}
        for e in effects:
            if rank[id(e)] is None:
                continue
            was_before = position_before[id(s)] < position_before[id(e)]
            now_before = rank[id(s)] < rank[id(e)]
            if was_before == now_before:
                continue
            stores, loads, named, dynamic = reached[id(e)]
            seen = (stores | named if now_before else loads | named) & names
            if seen or dynamic:
                problems.append(f'__init__: `{ast.unparse(s)}` now runs {"before" if now_before else "after"} '
                                f'`{ast.unparse(e)[:60]}`, which '
                                + (f'uses {", ".join(sorted(seen))}' if seen else 'accesses attributes dynamically'))
    moved = sum(1 for n in before if inert_statement(n))
    notes.append(f'__init__: {len(effects_after)} effectful statements in the same order, {moved} inert assignments '
                 f'in {len(state_methods)} _init_*_state methods; {len(init_lines(ROOT))} lines '
                 f'(REV: {len(init_lines(base_root))})')
    return {'__init__'} | state_methods


def init_lines(root):
    init = session_methods(root)['__init__']
    return range(init.lineno, init.end_lineno + 1)


def init_snapshot_check(base_root, problems, notes):
    """Run-time half of the step 11 proof: the same vars() at REV and in the working tree."""
    snapshots = []
    with tempfile.TemporaryDirectory(prefix='split-session-snapshot-') as folder:
        home = Path(folder) / 'home'
        env = {**os.environ, 'PYTHONHASHSEED': '0', 'HOME': str(home), 'XDG_CONFIG_HOME': f'{home}/config',
               'XDG_DATA_HOME': f'{home}/data', 'XDG_CACHE_HOME': f'{home}/cache', 'COZMO_FACE_DIR': f'{home}/faces',
               'COZMO_MEMORY_DIR': f'{home}/memory', 'COZMO_CREATIONS': f'{home}/creations', 'COZMO_RESOURCES': ''}
        env.pop('COZMONAUTE_CUBE_THRESHOLDS', None)
        for root in (base_root, ROOT):
            if home.exists():
                subprocess.run(['rm', '-rf', str(home)], check=True)
            home.mkdir()
            result = subprocess.run([sys.executable, '-c', SNAPSHOT, str(root)], cwd=folder, env=env,
                                    capture_output=True, text=True)
            if result.returncode:
                problems.append(f'session snapshot failed at {root}: {result.stderr.strip().splitlines()[-1:]}')
                return
            snapshots.append(json.loads(result.stdout.strip().splitlines()[-1]))
    for part in ('state', 'constants'):
        before, after = snapshots[0][part], snapshots[1][part]
        for name in sorted(set(before) | set(after)):
            if before.get(name) != after.get(name):
                problems.append(f'snapshot {part}: {name} is {after.get(name, "missing")} '
                                f'(REV: {before.get(name, "missing")})')
    notes.append(f'session snapshot: {len(snapshots[1]["state"])} attributes and {len(snapshots[1]["constants"])} '
                 'class constants compared with REV')


def init_split_check(base_root, problems, notes):
    """Step 11 when __init__ differs from REV; returns the names it verified (None when it does not apply)."""
    base_init = session_methods(base_root).get('__init__')
    init = session_methods(ROOT).get('__init__')
    if base_init is None or init is None or ast.dump(base_init) == ast.dump(init):
        return None
    verified = init_order_check(base_root, problems, notes)
    init_snapshot_check(base_root, problems, notes)
    return verified


def check(base, new=(), changed=()):
    problems, notes = [], []
    with tempfile.TemporaryDirectory(prefix='split-session-base-') as folder:
        base_root = extract(base, folder)
        before, after = definitions(base_root), definitions(ROOT)
        registry = command_registry_check(base_root, problems, notes) or set()
        registry |= init_split_check(base_root, problems, notes) or set()
        new, changed = set(new) | registry, set(changed) | registry
        for key in sorted(set(before) | set(after)):
            kind, name = key
            places = after.get(key, [])
            if len(places) > 1:
                problems.append(f'{name} is defined {len(places)} times: {", ".join(p for p, _d in places)}')
            if key not in after:
                problems.append(f'{kind} {name} disappeared (was in {before[key][0][0]})')
            elif key not in before:
                if name not in new:
                    problems.append(f'new {kind} {name} in {places[0][0]} (allow it with --new {name})')
            elif before[key][0][1] != places[0][1]:
                if name in changed:
                    notes.append(f'{name} changed (allowed)')
                else:
                    problems.append(f'{kind} {name} changed between {before[key][0][0]} and {places[0][0]}')
        lost = comments(base_root) - comments(ROOT)
        added = comments(ROOT) - comments(base_root)
        problems += [f'comment lost: {text}' for text in sorted(lost)]
        notes += [f'comment added: {text}' for text in sorted(added)]
        if messages(base_root) != messages(ROOT):
            diff = (messages(base_root) - messages(ROOT)) + (messages(ROOT) - messages(base_root))
            problems.append(f'i18n messages changed: {sorted(diff)[:5]}')
    moved = sum(1 for key in after if key in before and before[key][0][0] != after[key][0][0])
    notes.insert(0, f'{len(after)} definitions compared, {moved} moved')
    static_checks(problems)
    runtime_checks(problems, notes)
    for note in notes:
        print(note)
    print(report())
    if problems:
        print(f'\n{len(problems)} problem(s):')
        for problem in problems:
            print(f'  - {problem}')
        return 1
    print('OK')
    return 0


# --- command line -----------------------------------------------------------------------------------------------

def list_steps():
    for step, modules in STEPS.items():
        print(f'step {step}:')
        for module, names in step_names(step).items():
            cls = MODULES[module][0] or 'module level'
            print(textwrap.fill(' '.join(names), LINE, initial_indent=f'  {module} ({cls}): ',
                                subsequent_indent='      '))
    print('step 10 (commands) and step 11 (__init__ and header constants): by hand, see the plan; '
          'check proves them')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                     epilog=__doc__.split('\n', 2)[2], formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    move_parser = commands.add_parser('move', help='move the members of one step out of robot.py')
    move_parser.add_argument('step', type=int)
    check_parser = commands.add_parser('check', help='prove the working tree only moved code since --base')
    check_parser.add_argument('--base', required=True, help='commit to compare with (e.g. origin/main)')
    check_parser.add_argument('--new', nargs='*', default=(), metavar='NAME', help='members a step may add')
    check_parser.add_argument('--changed', nargs='*', default=(), metavar='NAME', help='members a step may rewrite')
    commands.add_parser('steps', help='list the steps and their members')
    args = parser.parse_args(argv)
    try:
        if args.command == 'move':
            move(args.step)
        elif args.command == 'check':
            return check(args.base, set(args.new), set(args.changed))
        else:
            list_steps()
    except SplitError as error:
        print(f'split_session: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
