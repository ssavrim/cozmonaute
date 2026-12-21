# Plan: split `cozmonaute/robot.py` into session mixins

Status: done (December 2026). PR-A (command golden master, #34), PR0 (tooling and package skeleton) and PR1 to
PR12 are on `main`; the [step table](#steps) and the [final sizes](#final-sizes) record the result. Phase 3 needs
a separate approval.

This is a pure refactor with **zero behaviour change**. It splits `RobotSession` (10,041 lines in
[`robot.py`](../../cozmonaute/robot.py) at `main` 9ab6dab: 362 methods, 165 class-level assignments,
99 `with self.lock` blocks) into one mixin class per domain under
[`cozmonaute/session/`](../../cozmonaute/session/__init__.py). Each step is one PR, mechanical and
verified by [`scripts/split_session.py`](../../scripts/split_session.py).

Line numbers below refer to `robot.py` at 9ab6dab.

## Permanent facts

### Architecture

- `RobotSession` in `robot.py` inherits from every mixin and keeps the core: construction, motion
  gate glue, connection and telemetry, the command pipeline (`command`/`_command`), the watchdog and
  teardown. It keeps 21 methods plus `__init__` and `_init_core_state`:
  `_motion_event _require_motion _migration_motion_state _motion_state connect _request_connection
  _connect _watch_manual_edge _on_state _event _finish_planner_stop command _command _number
  _drive_deadline_tick _watchdog disconnect _request_disconnection _disconnect_now _close_connection
  close`, plus `SessionMotionGate` and the cross-domain constants (`TELEMETRY_TIMEOUT`,
  `MOTION_TELEMETRY_MAX_AGE`, `SEARCH_UNSAFE_FLAGS`, `DEFAULT_VOLUME_PERCENT`).
- A mixin is only a slice of `RobotSession`: its methods run on the session itself, with the same
  state and locks. One re-entrant `self.lock` guards the session; `connection_lock`,
  `hand_worker_lock`, `gaze_motion_lock` and `life_refresh_lock` guard their own resources. The split
  does not change any of them.
- `cozmonaute/session/common.py` holds `RobotError`; `cozmonaute/session/limits.py` holds the
  module-level `PROVISIONAL_*` limits. `robot.py` re-exports every moved module-level name, so
  `from cozmonaute.robot import X` keeps working.

### Why mixins, not composed objects

- A method moves verbatim and `self` stays the same object, so a move is checkable by AST.
- Tests keep working unmodified: about 55 methods are patched with `patch.object(session, '_x')`,
  about 30 are assigned on the instance, and a few are called through the class
  (`RobotSession._play_companion_clip(s, ...)`). The MRO resolves them all to the same functions.
- Composition would need back-references and hundreds of `self.x` rewrites, break those patch
  sites, and invite per-object locks (deadlock risk). Domains that already wrap a pure object
  (`Meeting`, `SelfRighting`, `LearningState`, `CubeReactionGame`, the `jeux/` games) can later move
  their logic into pure modules (phase 4, out of scope).
- Accepted trade-offs: mixins cut file size, not coupling; dependencies between mixins stay implicit
  (each module docstring names its state prefixes, the mixins it calls and its lock expectations);
  static analysis sees attributes defined elsewhere (there is no type checker in the repository).

### Conventions for `cozmonaute/session/*.py`

Enforced by [`tests/integration/test_session_layout.py`](../../tests/integration/test_session_layout.py) and
`split_session.py check`:

- Module docstring: what the domain does, the attribute prefixes it owns, the other mixins it
  calls, and lock expectations (for example: "callers hold `self.lock`; `_fw_dock_worker` runs in a
  thread and takes it itself"). Then `class XMixin:` with **no `__init__`, no `super()`, no
  `__slots__`**. A member name lives in exactly one class of the MRO.
- **Imports mirror `robot.py`** with one more dot: `import time`, `import threading`,
  `from .. import vocalises`, `from ..i18n import _, N_`. Never `from time import monotonic`: tests
  patch `cozmonaute.robot.time.monotonic`, which only works through the shared module object. The
  mover generates these imports from `robot.py`'s own.
- Session modules import each other only for names `robot.py` re-exports (`.common`, `.limits`,
  `.charger` for `volts`/`duration`) and **never import `cozmonaute.robot`** (no cycles).
- Function-local relative imports gain a dot (`from .voice import save_choice` becomes
  `from ..voice import save_choice`). This is the only textual change inside moved bodies, plus one
  token: `_refresh_memory_safely` uses `logging.getLogger('cozmonaute.robot')` instead of
  `getLogger(__name__)`, so `assertLogs('cozmonaute.robot')` keeps working. No `getLogger(__name__)`
  in `session/`.
- Members stay in their original relative order with their leading comments, so
  `git diff --color-moved` shows pure moves.
- i18n: `scripts/check_locales.py` and `i18n._load` merge every catalog, and no module maps to a
  catalog, so moving strings needs no catalog change. `check_locales.py` must keep printing
  `1774 server messages, 1 language(s), 0 problem(s)`. Do not move entries between JSON files.

### Compatibility that must survive every step

- `robot.py` keeps `import time, threading, secrets` and `from . import vocalises, expression,
  parole, couleurs` even when unused there: tests patch `cozmonaute.robot.time.monotonic` (112
  times), `.time.sleep`, `.threading.Thread`, `.secrets.choice`, `.vocalises.synthesize`,
  `.expression.modulate_parameters`, `.couleurs.sample_region` and `.parole.plan_utterance`.
- Patches of names bound in `robot`'s own namespace break silently when their reader moves; the
  checker finds them. Known retargets:
  - `patch('cozmonaute.robot.plan_navigation')` in `tests/integration/test_navigation_session.py`, read by
    `_plan_navigation` (PR1);
  - `patch('cozmonaute.robot.PROVISIONAL_HAND_MOVE_S', ...)` in `tests/integration/test_protection_session.py`,
    read by `_hand_move` (PR6);
  - `patch('cozmonaute.robot.PROVISIONAL_COLOUR_MIN_CAMERA_FPS', ...)` in
    `tests/integration/test_hands_session.py`, read by `_hands_image` (PR6; it only guards against load
    flakiness, so a stale target would pass without effect).
  - `patch('cozmonaute.robot.compile_program')` keeps working: `_command` stays in `robot.py`.
- Imports through `cozmonaute.robot`: `RobotSession`, `RobotError`, `SITUATION_LABELS`,
  `PROVISIONAL_HAND_MOVE_MMPS`, `PROVISIONAL_HAND_MOVE_S`, `PROVISIONAL_CREATION_*`
  (tests, [`__main__.py`](../../cozmonaute/__main__.py), [`simulator/scenario.py`](../../cozmonaute/simulator/scenario.py)).
- `simulator/scenario.py` replaces `session._start_lifecycle`; `tests/integration/test_docking.py` assigns
  `Session.CARRIED_HOME_FILE`. Every method stays reachable as `session.<name>` and
  `RobotSession.<name>`.
- `RobotError.__module__` is now `cozmonaute.session.common`; nothing depends on it.

## Tooling: `scripts/split_session.py`

The script holds the manifest (`STEPS`: step, then module, then member names). It is **name-driven,
not line-driven**, so it replays on a rebased or older branch. Run it with the project's interpreter
(`uv run python` or `.venv/bin/python`); it always works on the checkout that contains it.

```
python scripts/split_session.py steps                  # list steps and members
python scripts/split_session.py move STEP              # STEP = 0..9
python scripts/split_session.py check --base REV       # REV = origin/main or the previous step's branch
python scripts/split_session.py check --base REV --new NAME... --changed NAME...   # extra allowed names
```

`move STEP`:

1. Takes each listed member from the `RobotSession` body (or each module-level name, shell patterns
   allowed), with everything from the end of the previous statement: leading comments, section
   headers, decorators.
2. Adds one dot to every relative `ImportFrom` inside the moved code, by AST position.
3. Appends the segments, in original order, to the mixin class (module-level names go before it).
4. Regenerates the import block of each filled module: it compiles the module, collects the global
   names its code loads (`dis`), and emits the matching `robot.py` imports with one more dot (names
   re-exported from `.session.X` become `from .X import ...`). It refuses a name `robot.py` defines
   itself without moving it, and a class constant that reads a class attribute left in another class.
5. Deletes the segments from `robot.py` and regenerates its session import block (one line per
   module: the mixin plus re-exported module-level names) and the `RobotSession` bases.
6. Never removes another `robot.py` import. Step 0 also creates the package skeleton.
   Already-moved names are skipped, so a step can be rerun.

`check --base REV` prints `OK` or the problems, then a size report:

1. **Member set.** Members of `RobotSession` and every `*Mixin`, and module-level names, are the same
   as at REV (except `--new`), and no name is defined twice.
2. **Pure move.** Each member's AST is identical at REV and in the working tree after normalizing
   relative imports to absolute ones and `__name__` to the module's name (so the logger literal is
   accepted and a `getLogger(__name__)` in `session/` is not). `--changed` names are skipped.
3. **Globals resolve to the same objects.** For every function of `RobotSession`'s MRO, every global
   it loads exists in its module, and is the very object `cozmonaute.robot` binds under that name.
   This catches a missing import in a branch tests never reach.
4. **Patch targets.** Every `patch('cozmonaute.robot.X...')` / `patch('cozmonaute.session.m.X...')`
   in `tests/` and `cozmonaute/simulator/` exists; if `X` is not a module, every session function
   reading `X` must live in the patched module, else it prints "retarget to ...". Every
   `from cozmonaute.robot import X` in `tests/` and `cozmonaute/` resolves.
5. **Comments preserved** (as a multiset; added comments are listed).
6. **i18n**: the `server_messages()` counts of `scripts/check_locales.py` are identical.
7. **Imports work**: each session module imports alone in a fresh interpreter, then `cozmonaute.robot`.
8. **Static rules**: no `getLogger(__name__)`, no `from time|threading|secrets import`, no
   `__init__`/`__slots__`/`super()` in mixins, no import of `cozmonaute.robot` in `session/`.
9. **Report**: `robot.py` lines, methods `RobotSession` defines itself, size of each filled module.

When PR0 landed, a dry run replayed `move 1` to `move 9` in a scratch worktree (not committed):
`check` was OK at every step once the three known patch retargets were applied, and `robot.py` ended
at 1,804 lines with 22 methods of its own.

For PR10 (command handlers), `check` proves the registry by substitution, with no flag: when REV still has
the `if/elif` chain of `_command` and the working tree has `COMMAND_HANDLERS`, it requires that each `_cmd_*`
body equals its original branch after the variable map of [PR10](#pr10-command-registry) (plus
`return enrolling` where the branch assigns `enrolling`), that the table maps exactly the chain's actions with
one handler per branch, that no branch reads another `_command` local, returns a value or sets a local
`_command` reads afterwards, that `CommandContext` has the fields in order, and that the new `_command` equals
the old one with the chain replaced by the dispatch and the guard tuples read through
`STOP_LATCHED_ACTIONS`/`INTERRUPTING_ACTIONS` (which must hold the same literals). It also checks at run time
that every `COMMAND_HANDLERS` value names a method of `RobotSession`.

## Module map

27 mixins (the first draft said 25; the table always listed 27) plus `common` and `limits`. Module
names avoid existing top-level modules (`navigation`, `programs`, `edges`, `cube_play`, `brain`,
`reactions`, `voice`, `expression`, `self_righting`) so patch strings cannot be confused. The exact
member lists are the `STEPS` manifest of the script.

| Module | Class | Ranges at 9ab6dab | Step |
|---|---|---|---|
| `common.py` | — | `RobotError` (84–85) | PR0 |
| `limits.py` | — | `PROVISIONAL_*` (37–78) | PR0 |
| `meeting.py` | `MeetingMixin` | 2106–2308 | PR1 |
| `memory_views.py` | `MemoryViewsMixin` | 2104–2105, 2309–2479 | PR1 |
| `world.py` | `WorldMixin` | 2498–2636 | PR1 |
| `navigating.py` | `NavigationMixin` | 2637–2782 | PR1 |
| `life.py` | `LifeMixin` | 1140–1554 | PR2 |
| `lifecycle.py` | `LifecycleMixin` | 2783–2929 | PR2 |
| `mood.py` | `MoodMixin` | 1831–1877, 1986–2103, 2480–2497 | PR2 |
| `speaking.py` | `SpeakingMixin` | 1878–1985, 9709–9726 | PR2 |
| `charger.py` | `ChargerMixin` | 1576–1622, 1701–1827, 2930–3096, `volts`/`duration` 158–165 | PR3 |
| `righting.py` | `RightingMixin` | 3097–3310 | PR3 |
| `docking.py` | `DockingMixin` | 3311–4001 | PR4 |
| `cubes.py` | `CubesMixin` | 1555–1575, 4002–4340, 4378–4400, 5050–5054, 8667–8819 | PR5 |
| `games.py` | `GamesMixin` | 4341–4377, 4401–4822 | PR5 |
| `program_runs.py` | `ProgramRunsMixin` | 4823–5049, 7739–7776 | PR5 |
| `gaze.py` | `GazeMixin` | 5086–5425 | PR6 |
| `hands.py` | `HandsMixin` | 5426–5952 | PR6 |
| `hand_actions.py` | `HandActionsMixin` | 5953–6274 | PR6 |
| `body_learning.py` | `BodyLearningMixin` | 553–883 | PR7 |
| `faces.py` | `FacesMixin` | 6481–6555, 9576–9708 | PR7 |
| `status.py` | `StatusMixin` | 6275–6480 | PR7 |
| `edge_safety.py` | `EdgeSafetyMixin` | 6556–6741 | PR7 |
| `cube_activities.py` | `CubeActivitiesMixin` | 6742–7233 | PR8 |
| `fw_dock.py` | `FirmwareDockMixin` | 7234–7530 | PR8 |
| `companion.py` | `CompanionMixin` | 5055–5085, 7531–7738, 7777–7856, 8820–8938 | PR9 |
| `brain_loop.py` | `BrainLoopMixin` | 7857–8216 | PR9 |
| `clips.py` | `ClipsMixin` | 8217–8666, `SITUATION_LABELS` 167–195 | PR9 |
| `commands.py` | `CommandsMixin` | handlers from 9196–9563 | PR10 |

Expected `robot.py` size: about 1,780 lines after PR9 (1,804 measured), 1,420 after PR10 (1,440 measured), 1,150
after PR11 (1,193 measured, with an `__init__` of 79 lines). The largest module is `docking.py` (about 700 lines).

## Steps

One PR per step, in order. Each move PR: `split_session.py check` is OK and
`git diff --color-moved` shows only moved blocks plus imports, bases and re-exports (and the listed
allowed edits). A move PR may also complete its modules' docstrings (prefixes, calls, locks).

| Step | Scope | Allowed edits | Targeted tests | Status |
|---|---|---|---|---|
| PR-A | `tests/integration/test_command_contract.py`: golden master of `command` | tests only | itself, `test_robot`, `test_http`, `test_protection_session` | done (#34) |
| PR0 | script, package skeleton, `common.py`, `limits.py`, wiring, layout test, this plan | `RobotError`/`PROVISIONAL_*` moved and re-exported | `test_session_layout`, `test_robot`, `test_mains_session`, `test_voice_session`, `test_protection_session` | done |
| PR1 | meeting, memory_views, world, navigating | retarget `test_navigation_session.py` to `cozmonaute.session.navigating.plan_navigation`; logger literal in `_refresh_memory_safely` | `test_meeting_session`, `test_rich_memory_session`, `test_memory_session`, `test_world_model*`, `test_navigation_session`, `test_docking`, `test_cubes_session` | done |
| PR2 | life, lifecycle, mood, speaking | — | `test_life_session`, `test_birth`, `test_needs_session`, `test_lifecycle`, `test_moods`, `test_people`, `test_voice_session`, `test_companion_always`, `test_connection` | done |
| PR3 | charger (+`volts`, `duration`), righting | re-export `volts`, `duration` (automatic) | `test_robot`, `test_charger_exit`, `test_docking`, `test_edge_raw`, `test_self_righting`, `test_camera_effects`, `test_companion_always` | done |
| PR4 | docking | — | `test_docking`, `test_lifecycle`, `test_expression_session`, `test_cubes_session`, `test_edge_raw`, `test_camera_effects` | done |
| PR5 | cubes, games, program_runs | — | `test_robot`, `test_cubes_session`, `test_games_session`, `test_game_session`, `test_world_radio`, `test_studio_cubes`, `test_program_*`, `test_simulator_cubes3` | done |
| PR6 | gaze, hands, hand_actions | retarget the two `PROVISIONAL_*` patches (the checker names the modules) | `test_regard_session`, `test_mains_session`, `test_protection_session`, `test_histoire_secousses`, `test_companion_always`, `test_voice_session` | done |
| PR7 | body_learning, faces, status, edge_safety | — | `test_body_session`, `test_robot`, `test_regard_session`, `test_people`, `test_http`, `test_firmware`, `test_caress_praise`, `test_cubes_session`, `test_mains_session` | done |
| PR8 | cube_activities, fw_dock | — | `test_needs_session`, `test_games_session`, `test_world_model`, `test_robot`, `test_protection_session`, `test_docking` | done |
| PR9 | companion, brain_loop, clips (+`SITUATION_LABELS`) | re-export `SITUATION_LABELS` (automatic) | `test_companion_always`, `test_secousses`, `test_caress_praise`, `test_regard_session`, `test_expression_session`, `test_cubes_session`, `test_histoire_secousses`, `test_meeting_session`, `test_scenarios_vie` | done |
| PR10 | command registry | `_command` and new `_cmd_*` (substitution check) | `test_command_contract`, `test_http`, `test_robot`, `test_protection_session`, `test_voice_session`, `test_game_session`, `test_program_session` | done |
| PR11 | `__init__` split and header constants | `__init__` and `_init_*_state` (snapshot and order checks) | `test_robot`, `test_connection`, `test_lifecycle`, `test_world_model`, `test_body_session`, `test_docking` | done |
| PR12 | cleanup and docs | see below | full | done |

### Recipe for a move step

```
git -C /path/to/main/checkout worktree add ../cz-split-NN -b refactor/robot-split-NN-<slug> <base>
cd ../cz-split-NN
PY=<project interpreter>; $PY -c 'import cozmonaute; print(cozmonaute.__file__)'   # must be this worktree
$PY scripts/split_session.py move N
# apply only the allowed edits of the step, then:
$PY scripts/split_session.py check --base <base>                  # must print OK
for p in <targeted tests>; do flock /tmp/cozmonaute-tests.lock $PY -m unittest discover -s tests -p "$p"; done
flock /tmp/cozmonaute-tests.lock $PY -m unittest discover -s tests
flock /tmp/cozmonaute-tests.lock node tests/test_interface.js
$PY scripts/check_locales.py; $PY scripts/check_doc_links.py
git diff --stat <base>; git diff <base> --color-moved=dimmed-zebra --color-moved-ws=allow-indentation-change
```

Fix a failing check by moving code (or extending the manifest), never by editing bodies. Commit as
"Split RobotSession: move <domains> to cozmonaute/session (no behaviour change)". The PR body gives
the scope, the checker output, the allowed edits, the tests run with timings, its position in the
stack, and the bugs noticed but not fixed.

On a machine with one CPU, test suites never run in parallel (use the shared `flock`); a full run
takes 10 to 12 minutes.

### Merging and rebasing

`main` uses squash merges. Open each PR with the previous step's branch as base; after step k is
squash-merged:

```
git fetch origin
git rebase --onto origin/main origin/refactor/robot-split-k refactor/robot-split-(k+1)
git push --force-with-lease
gh pr edit <k+1> --base main
```

then rerun `check` and the full suite. If a rebase conflicts, **replay** instead: reset to
`origin/main` and rerun `move` plus the step's allowed edits; moves are name-driven, so this is
deterministic.

Other branches conflict with any split (`develop` is far ahead and differs in `robot.py` by
+1359/−876; `essai/fiabilite` by +383/−69). Before PR1, decide whether they land or rebase first, or
are ported later by rebasing onto the pre-split commit and replaying `move 0`…`move k`. Freeze feature
edits to `robot.py` on `main` while the stack is open.

### PR10: command registry

Only the final `if/elif` chain of `_command` (lines 9196–9563: 31 branches, 33 actions) is a flat
dispatch. Everything before it is an ordered pipeline (early routes, voice tick, lock-free Stop,
`resume`, stop-latch refusals, planner stop, hands routes, game aliases, `navigate`, unlocked
preparation, then under the lock the guards and lifecycle cancel) and **must not be reordered**. For
example, an unknown action while disconnected raises `RobotError('Robot not connected.')`, not
`ValueError`. The golden master `tests/integration/test_command_contract.py` pins these outcomes.

In `cozmonaute/session/commands.py`:

```python
class CommandContext(NamedTuple):
    """Values _command prepared before dispatch (some outside the session lock)."""
    user: bool
    plan: object = None                  # compiled program for program_start
    audio: object = None                 # PCM for voice/speech
    clip: object = None                  # prepared clip for animation/creation_play
    early_stop_confirmed: object = None  # Stop only
    stop_confirmed: object = None        # Stop only


class CommandsMixin:
    # Method names (not functions) so patch.object(session, '_cmd_x') and subclass overrides work.
    COMMAND_HANDLERS = {'called_by_name': '_cmd_called_by_name', 'drive': '_cmd_drive', ...,
                        'voice': '_cmd_voice_or_speech', 'speech': '_cmd_voice_or_speech',
                        'cube_lights': '_cmd_cube_colour', 'cube_color': '_cmd_cube_colour', ...}
```

`_command` replaces only the chain, at the same place, after the lifecycle-cancel block:

```python
            handler = self.COMMAND_HANDLERS.get(action)
            if handler is None:
                raise ValueError(_('Unknown command.'))
            enrolling = getattr(self, handler)(action, c, data, CommandContext(
                _user, plan, audio, clip,
                early_stop_confirmed if action == 'stop' else None,
                stop_confirmed if action == 'stop' else None))
        if enrolling is not None:      # unchanged
```

Handler bodies are the old branches with `_user`, `plan`, `audio`, `clip`, `early_stop_confirmed`,
`stop_confirmed` replaced by `ctx.<field>`; `_cmd_enroll_face` adds `return enrolling`; everything
else is byte-identical, including the bare `return` in `game_start`. No branch returns a value, and
`action` is always a `str` there, so a dict lookup is equivalent to the chain. Keep an explicit table
(no decorator registry). Optionally name the two duplicated guard tuples `STOP_LATCHED_ACTIONS` and
`INTERRUPTING_ACTIONS` (tuples, same `in` semantics). Acceptance: `check` reports only `_command`
changed plus the new `_cmd_*`/`COMMAND_HANDLERS`/`CommandContext`; every `_cmd_*` matches its branch
modulo the substitution; the layout test asserts every `COMMAND_HANDLERS` value resolves to a
callable on `RobotSession`.

### PR11: `__init__` and header constants

Header constants move by usage: `LIFE_UPDATE_PERIOD` and `NEEDS_*` to `LifeMixin`;
`REST_RECOVERED`, `REST_REQUEST_MAX_S`, `DOCK_TIMEOUT`, `DOCK_EXTRA_MM` to `DockingMixin`;
`CAMERA_VIEW_COLOUR_S` to `HandsMixin`; `SEARCH_LIMIT`, `SEARCH_HEAD_DEG` to `CompanionMixin`;
`PROGRAM_MEDIA_QUIET_S` to `ProgramRunsMixin`; `CHARGER_EXIT_*`, `DOCK_CLIFF_IGNORE_MM` to
`ChargerMixin`; `DEFAULT_VOLUME_PERCENT`, `TELEMETRY_TIMEOUT`, `MOTION_TELEMETRY_MAX_AGE`,
`SEARCH_UNSAFE_FLAGS` stay.

`__init__` (325 lines, about 80 after): each mixin gets `_init_<domain>_state(self)` with only
**inert** assignments in their original relative order (literal, `None`, empty container,
`deque(maxlen=...)`, `float('-inf')`, `_('literal')`, or a whitelisted in-memory constructor that reads
no disk, environment or global state: `regard.GazeState`, `TableMemory`, `SlotAllocator`, `ProgramRun`,
`NavigationRun`, `vocalises.Personality`, `parole.Vocabulary`, `threading.Lock/RLock/Event`). Reading
the classes removed three entries of the first draft: `CubeReactionGame` and `expression.VariantChooser`
create an OS-seeded `random.Random()` (effectful, like `speech_rng`), and the detectors are imported
inside `__init__`, so they stay there with their imports.
`__init__` keeps the two locks, calls every `_init_*_state()` first, then every effectful statement
in its exact original order (`MediaLibrary()`, `load_choice()`, `CompanionBrain()`, `EventJournal`,
`os.environ.get`, `_load_carried_home()`, `LocalProgress`, `Memoire`, `_init_meeting()`,
`_init_hands()`, `Humeurs`, `Besoins`, `_reset_world()`, the detectors, `_init_motor_learning()`, the
motion gate, and the two threads last). Keep `_init_meeting`, `_init_hands`, `_reset_world`,
`_init_motor_learning`: tests and runtime call them. Acceptance: the `vars(session)` snapshot
(normalized values) is equal at base and HEAD, and the effectful statement subsequence is unchanged.

Done: 259 inert assignments in 23 `_init_<domain>_state()` methods (one per mixin that owns attributes,
plus `RobotSession._init_core_state()` for the connection, telemetry and event state the core reads);
`__init__` keeps the locks, the 23 calls and the 44 effectful statements in their order. Attributes go
to the domain that owns their prefix or uses them most (for example `camera_viewed_at` to `StatusMixin`,
`low_battery_voltage` to `ChargerMixin`, `pending_home` and `rest_requested_until` to `DockingMixin`).
`split_session.py check` proves the step without flags when `__init__` differs from REV:
- **order**: inlining the `_init_*_state()` calls gives the same effectful statements in the same order,
  the same multiset of inert assignments, and the same assignment count per attribute (counting the
  helpers `__init__` calls, such as `_reset_world`); each `_init_*_state` holds only inert assignments and
  is called once, only from `__init__`; and for every inert assignment whose order changed relative to an
  effectful statement, that statement (following the session methods it names, transitively) neither
  assigns nor `getattr`s the attribute, nor reads it before it exists;
- **snapshot**: a subprocess builds a `RobotSession` at REV and one in the working tree (threads not
  started, `secrets.token_hex` fixed, HOME, XDG, face and memory folders in a temporary directory) and
  compares `vars()` with normalized values (`repr` of primitives and plain containers, else the type),
  plus every class constant of `RobotSession`.
Mutation tests (swapped effectful statements, changed value, attribute assigned twice, inert assignment
delayed past its reader or hoisted before a helper that reassigns it, effectful statement in a state
method, state method not called, changed moved constant) each failed the check.

### PR12: cleanup

Remove now-unused `robot.py` imports except the compatibility list and the re-exports; update the
specs that describe `robot.py` responsibilities (`docs/specs/hands-signs-session.md`,
`motion-protection.md`, `character-states.md`, `memory.md`); leave
`docs/studies/porting-to-pycozmo.md` as a dated snapshot; decide whether `split_session.py` stays
until `develop` is reconciled (`test_session_layout.py` stays); optionally point AGENTS.md to
`cozmonaute/session/__init__.py` (needs the owner's approval).

Done:
- 45 unused imports removed from `robot.py` (for example `datetime`, `copy`, `logging`, `regard`,
  `gestes_mains`, `signes`, `vie`, `TableMemory`, `ProgramRun`, `NavigationRun`, `plan_navigation`). Kept:
  the compatibility list (`time`, `threading`, `secrets`, `vocalises`, `expression`, `parole`, `couleurs`,
  `compile_program`) and every `.session.*` re-export; `check` still reports every patch target effective.
- Specs: the constants table of `hands-signs-session.md` is now titled `session/limits.py`;
  `motion-protection.md`, `character-states.md` and `memory.md` name the session modules;
  `docs/pycozmo-extraction.md` lists `session/` next to `robot.py`. `docs/studies/porting-to-pycozmo.md`
  and the feasibility studies stay dated snapshots.
- `scripts/split_session.py` stays: it replays the split on branches that still have the old `robot.py`
  (`develop`, `essai/fiabilite`). Rebase such a branch onto 9ab6dab, run `move 0` to `move 9`, redo steps
  10 and 11 by hand following this plan, and run `check --base <previous step>` after each step (it proves
  steps 10 and 11 too). `move` builds session imports from `robot.py`'s own imports, which the pre-split
  `robot.py` of such a branch still has. Delete the script once those branches are reconciled.
  `tests/integration/test_session_layout.py` stays.
- AGENTS.md points to `cozmonaute/session/__init__.py` for the conventions.

### Final sizes

`robot.py`: 10,041 lines at 9ab6dab, 1,178 after PR12. `RobotSession` defines 23 methods itself; its
`__init__` has 79 lines (325 before PR11). Lines per session module:

| Module | Lines | Module | Lines | Module | Lines |
|---|---|---|---|---|---|
| `docking.py` | 728 | `brain_loop.py` | 386 | `edge_safety.py` | 208 |
| `cubes.py` | 590 | `gaze.py` | 380 | `mood.py` | 203 |
| `hands.py` | 553 | `body_learning.py` | 347 | `memory_views.py` | 191 |
| `cube_activities.py` | 531 | `hand_actions.py` | 342 | `lifecycle.py` | 170 |
| `clips.py` | 501 | `fw_dock.py` | 323 | `navigating.py` | 167 |
| `companion.py` | 494 | `program_runs.py` | 286 | `world.py` | 160 |
| `games.py` | 489 | `faces.py` | 245 | `speaking.py` | 152 |
| `commands.py` | 469 | `righting.py` | 233 | `limits.py` | 46 |
| `life.py` | 463 | `status.py` | 231 | `__init__.py` | 22 |
| `charger.py` | 403 | `meeting.py` | 216 | `common.py` | 8 |

### Phase 3 (optional, separate approval)

Extract-method only, one method per PR, characterization tests first, no statement reordering
(concatenating the extracted bodies in call order reproduces the original AST): `_charger_search_tick`
(keep its elif fall-through), `_process_hand_frame`, `_brain_tick`, `_brain_observation`,
`_try_play_companion_clip`, `_hands_command` (registry like PR10), `_close_connection` (contiguous
chunks only), `_cube_play_tick`, `_on_cube_connection`, `status` (preserve dict key order).

## Risks

| Risk | Mitigation |
|---|---|
| Missing import in an untested branch (`NameError` on the robot) | check 3 (global identity), import-time failure for class bodies and defaults |
| Stale patch targets that pass silently | check 4; the three retargets are known |
| Logger rename breaks `assertLogs` | literal logger name |
| Shadowing between mixins | layout test and check 1 |
| Import cycles | session modules never import `robot`; standalone-import check |
| Command guard-order drift | PR-A golden master, substitution check |
| `__init__` ordering | inert/effectful rule, snapshot and order checks |
| Conflicts with `develop`/`essai` | replayable mover |
| Runtime cost | none: the type method cache absorbs MRO lookups |

Rollback: each PR is self-contained; revert top-down (`git revert <squash sha>`). Because nothing
changes behaviour, a deploy can stop at any step.

## Don'ts

- Do not convert domains to composed objects or add per-domain locks in this refactor.
- Do not turn `robot.py` into a package (it would change every import and the `cozmonaute.robot.X`
  patch semantics).
- Do not auto-register or reorder the watchdog ticks (an explicitly ordered list of about 25).
- Do not use decorator or import-time command registration.
- Do not rename methods or attributes, clean up logic, fix bugs (list them in the PR instead), run
  formatters or sort imports while moving.
- Do not remove `time`/`threading`/`secrets`/`vocalises`/`expression`/`parole`/`couleurs` (or
  `compile_program`) from `robot.py`.
- Do not use `from time import monotonic` or `getLogger(__name__)` in session modules.
- Do not move strings between locale catalogs or change test assertions.
- Do not combine steps in one PR, or mix a move with a behaviour change.
- Do not run two test suites at once on the one-CPU machine.
