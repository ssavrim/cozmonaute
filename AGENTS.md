# Cozmonaute agent instructions

This file is the shared source of repository instructions for Codex and Claude
Code. Edit it to update the instructions; `CLAUDE.md` imports `@AGENTS.md`.
These instructions apply throughout the repository; more specific instructions
in a subdirectory take precedence for that subtree.

## Project context

Cozmonaute is a local Python 3.12+ browser application that controls a physical
Cozmo robot through a pinned PyCozmo (zayfod's, plus the changes listed in
[docs/specs/pycozmo/](docs/specs/pycozmo/README.md)). Read [README.md](README.md) for setup
and supported behavior. Before changing the interface, read [DESIGN.md](DESIGN.md).
Consult the relevant contracts in [docs/specs/](docs/specs/) and distinguish
implemented behavior from proposals and trials still awaiting hardware validation.

## Setup and commands

Run commands from the repository root.

| Purpose | Command |
| --- | --- |
| Initialize the pinned submodule after cloning | `git submodule update --init --recursive` |
| Install locked Python dependencies | `uv sync` |
| Install frontend build dependencies | `npm ci --ignore-scripts` |
| Start the local console | `uv run cozmonaute` |
| Run all Python tests | `uv run python -m unittest discover -s tests` |
| Run unit tests (seconds) | `uv run python -m unittest discover -s tests/unit -t tests` |
| Run integration tests | `uv run python -m unittest discover -s tests/integration -t tests` |
| Run system tests (simulated robot) | `uv run python -m unittest discover -s tests/system -t tests` |
| Run the tests of the additions to PyCozmo | `uv run pytest tests/pycozmo_ext` |
| Run a focused Python test file | `uv run python -m unittest discover -s tests -p 'test_protection.py'` |
| Run interface tests | `node tests/test_interface.js` |
| Build TypeScript and check types | `npm run build:js` |
| Check shipped JavaScript matches TypeScript | `npm run check:js` |
| Rebuild styles | `npm run build:css` |
| Check server translation catalogs | `uv run python scripts/check_locales.py` |
| Check documentation links | `uv run python scripts/check_doc_links.py` |

Python tests live in three levels; put a new test class in the lowest level it fits:

- `tests/unit/`: one module or class in memory, with fakes. No `RobotSession`, thread, socket, child process
  or database file (a temporary file is fine). Seconds for the whole level.
- `tests/integration/`: parts wired together in process: a real `RobotSession` with a fake robot client,
  threads, the HTTP server or realtime channel, memory databases on disk, child processes.
- `tests/system/`: the application end to end against `cozmonaute.simulator` over the real UDP protocol.

Fakes, fixtures and sample data used by more than one test file go in `tests/support/`, never imported from
another test file. Tests import them as `from support.robot import FakeRobot` (`tests/` is the top-level
directory of the discovery).

Use the focused test command with the relevant filename during development.
For application changes, run the Python suite; for frontend changes, also run
the interface tests and JavaScript consistency check. For documentation-only
changes, check links. Report which checks ran and any failures or unavailable
dependencies. Automated checks do not establish validation on a physical robot.

## Sources and generated files

- Edit TypeScript in `frontend/ts/`; API declarations live in
  `frontend/ts/globals.d.ts`. Never hand-edit `cozmonaute/static/*.js`.
  Run `npm run build:js` and include the regenerated JavaScript in the change.
- After modifying `frontend/styles.css` or CSS classes in
  `cozmonaute/static/`, run `npm run build:css` and include the resulting
  `cozmonaute/static/style.css`. The application ships these assets and must
  work without Node tooling or a CDN at runtime.
- `RobotSession` (`cozmonaute/robot.py`) is split into one mixin per domain under
  `cozmonaute/session/`; follow [its conventions](cozmonaute/session/__init__.py).
- Add or change built-in choreographies in
  [cozmonaute/resources/sequences/](cozmonaute/resources/sequences/README.md).
- What Cozmonaute adds to PyCozmo is in `cozmonaute/pycozmo_ext/`; put new additions there, and change
  PyCozmo itself only through a pull request on the fork.
- Use `uv add <package>` for Python dependency changes and keep `uv.lock`
  consistent. Preserve the pinned `third_party/pycozmo` submodule revision
  unless the task specifically requires changing the fork or its pin.

## Robot behavior and data

- Preserve the shared motion protection, Stop priority, explicit Resume after
  Stop, and the 600 ms wheel-command timeout. Consult
  [the motion contract](docs/specs/motion-protection.md) before changing motor
  paths; use the existing motion gate and its bounded exceptions.
- Keep automated verification on fakes or the simulator. Physical trials follow
  the supervised protocols in [docs/protocols/](docs/protocols/).
- Preserve explicit consent, local storage and erasure for personal learnings.
  The memory MCP server stays read-only and does not connect to the robot.
  Keep observations, deductions and interpretations distinguishable.
- Keep original application resources and secrets out of Git. The ignored
  `resources/`, APK/OBB files, `.env`, local databases and personal data are
  not distributable project assets.

## Language and documentation

- Keep repository documentation and source messages in English; French is a
  translation. Follow the existing Python `_()` / `N_()` and frontend `t()` /
  `data-i18n` mechanisms. Use literal source strings and named placeholders,
  and update the applicable catalogs in `cozmonaute/locales/fr/`.
- Update the relevant documentation when behavior or setup changes. Keep this
  file concise and durable; link to detailed contracts rather than copying
  them or recording temporary task progress here.

## Instruction file references

- [Codex: custom instructions with AGENTS.md](https://developers.openai.com/codex/guides/agents-md/)
- [Claude Code: project memory and imports](https://code.claude.com/docs/en/memory)
- [Claude Code: best practices](https://code.claude.com/docs/en/best-practices)
