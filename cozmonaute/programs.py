"""Independent, bounded program data and run state. No Scratch code or eval."""
from copy import deepcopy
from collections import deque
from dataclasses import dataclass, field
import math
import re
import json

from .sequences import ANIMATIONS, SOUNDS
from .i18n import _

MAX_STEPS = 128
MAX_SECONDS = 60
MAX_DOCUMENT_BYTES = 65536
COLORS = ('red', 'green', 'blue', 'white', 'off')
SENSORS = ('battery_voltage', 'head_deg', 'lift_mm', 'face_visible')
TESTS = ('lt', 'le', 'eq', 'ne', 'ge', 'gt')


def parse_assistant_program(raw):
    """One strict parser for assistant proposals and imported Studio files."""
    if not isinstance(raw, (str, bytes)) or len(raw.encode('utf-8') if isinstance(raw, str) else raw) > MAX_DOCUMENT_BYTES:
        raise ValueError(_('JSON file too large (64 KiB at most).'))
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(_('Repeated JSON field: {name}', name=key))
            result[key] = value
        return result
    try:
        document = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(document, dict) or type(document.get('version')) is not int or document['version'] != 1:
            raise ValueError(_('A version 1 Studio sequence is required.'))
        plan = compile_program(document)
        # Reject unpaired Unicode surrogates before storage or an HTTP response.
        json.dumps(document, ensure_ascii=False, allow_nan=False).encode('utf-8')
        return document, plan
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError(_('Invalid JSON file.')) from exc


def numeric(value, low=-1000000, high=1000000, label=None, integer=False):
    if (type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value)
            or integer and type(value) is not int):
        raise ValueError(_('{label}: a value between {low} and {high} is required.', label=label if label is not None else _('Value'), low=low, high=high))
    return value


@dataclass(frozen=True)
class CompiledProgram:
    name: str
    steps: tuple
    cube_required: bool
    face_required: bool
    motion: bool
    initial_variables: dict = field(default_factory=dict)
    conditional: bool = False
    drives: bool = False

    @property
    def cube_numbers(self):
        def visit(items):
            result = set()
            for step in items:
                if step['op'] in ('cube', 'wait_tap'):
                    result.add(step.get('cube'))
                elif step['op'] == 'if':
                    result.update(visit(step['then']) | visit(step['else']))
            return result
        return visit(self.steps)

    def uses(self, operation):
        def visit(items):
            return any(step['op'] == operation or (step['op'] == 'if'
                       and (visit(step['then']) or visit(step['else']))) for step in items)
        return visit(self.steps)

    @property
    def max_steps(self):
        def count(items):
            return sum(1 + max(count(s['then']), count(s['else'])) if s['op'] == 'if' else 1 for s in items)
        return count(self.steps)

    def summary(self):
        return {'name': self.name, 'expanded_steps': self.max_steps,
                'conditional': self.conditional, 'variable_count': len(self.initial_variables),
                'cube_required': self.cube_required, 'face_required': self.face_required,
                'motion': self.motion, 'drives': self.drives, 'max_seconds': MAX_SECONDS}


def compile_program(document):
    def keys(value, expected):
        if not isinstance(value, dict) or set(value) != set(expected):
            raise ValueError(_('Invalid program fields: {fields}', fields=', '.join(expected)))

    if (not isinstance(document, dict) or document.get('format') != 'cozmo-rea.program'
            or type(document.get('version')) is not int or document['version'] not in (1, 2)):
        raise ValueError(_('Unsupported program format.'))
    version = document['version']
    keys(document, ('format', 'version', 'name', 'steps', 'variables') if version == 2 else ('format', 'version', 'name', 'steps'))
    variables = document.get('variables', {})
    if not isinstance(variables, dict) or len(variables) > 12:
        raise ValueError(_('At most 12 numeric variables are accepted.'))
    for key, value in variables.items():
        if not isinstance(key, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,23}', key):
            raise ValueError(_('Variable: 1 to 24 lowercase letters, digits or underscores, starting with a letter.'))
        numeric(value, label=_('Variable {name}', name=key))
    name = document['name']
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError(_('Program name: 1 to 80 characters.'))
    nodes = 0
    cube_required = face_required = motion = conditional = drives = False

    def operand(value, sensor=False):
        nonlocal face_required
        if isinstance(value, dict):
            if set(value) == {'var'} and isinstance(value['var'], str) and value['var'] in variables:
                return
            if sensor and set(value) == {'sensor'} and isinstance(value['sensor'], str) and value['sensor'] in SENSORS:
                face_required |= value['sensor'] == 'face_visible'
                return
            raise ValueError(_('Unknown variable or sensor reference.'))
        numeric(value)

    def number(value, low, high, label, integer=False):
        if version == 2 and isinstance(value, dict):
            operand(value)
            # Budget against the longest possible duration, not the initial variable value.
            return high
        return numeric(value, low, high, label, integer)

    def visit(items, depth=0, empty=False):
        nonlocal nodes, cube_required, face_required, motion, conditional, drives
        if not isinstance(items, list) or not (0 if empty else 1) <= len(items) <= MAX_STEPS or depth > 3:
            raise ValueError(_('Empty or too long list, or structures nested too deeply.'))
        steps, budget_ms = [], 0
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('op'), str):
                raise ValueError(_('A step must have an operation.'))
            op = item['op']
            delay = 100  # At least one scheduler turn per command.
            if op == 'repeat':
                keys(item, ('op', 'count', 'steps'))
                numeric(item['count'], 1, 20, _('Repetitions'), integer=True)
                for _repeat in range(item['count']):
                    child, budget = visit(item['steps'], depth + 1)
                    steps.extend(child); budget_ms += budget
                    if budget_ms > MAX_SECONDS * 1000:
                        raise ValueError(_('The program exceeds the 60-second budget.'))
                continue
            if version == 2 and op == 'if':
                keys(item, ('op', 'condition', 'then', 'else'))
                condition = item['condition']
                keys(condition, ('left', 'test', 'right'))
                if not isinstance(condition['test'], str) or condition['test'] not in TESTS:
                    raise ValueError(_('Unknown comparison.'))
                operand(condition['left'], sensor=True); operand(condition['right'], sensor=True)
                yes, yes_budget = visit(item['then'], depth + 1, empty=True)
                no, no_budget = visit(item['else'], depth + 1, empty=True)
                normalized = {**deepcopy(item), 'then': yes, 'else': no}
                delay += max(yes_budget, no_budget)
                conditional = True
            elif version == 2 and op in ('set', 'change'):
                keys(item, ('op', 'variable', 'value'))
                if not isinstance(item['variable'], str) or item['variable'] not in variables:
                    raise ValueError(_('Unknown variable to change.'))
                operand(item['value'])
            elif op in ('wait', 'wait_tap', 'wait_face', 'search_face'):
                keys(item, ('op', 'ms', 'cube') if op == 'wait_tap' and 'cube' in item else ('op', 'ms'))
                delay += number(item['ms'], 100, 10000, _('Duration in ms'), integer=True)
            elif op == 'speech':
                keys(item, ('op', 'text'))
                if not isinstance(item['text'], str) or not item['text'].strip() or len(item['text']) > 140:
                    raise ValueError(_('Speech: text of 1 to 140 characters is required.'))
                delay += 30000  # Up to 15 s synthesis, then up to 15 s audio.
            elif op == 'drive':
                keys(item, ('op', 'left', 'right', 'ms'))
                number(item['left'], -50, 50, _('Left wheel in mm/s'))
                number(item['right'], -50, 50, _('Right wheel in mm/s'))
                delay += number(item['ms'], 100, 500, _('Wheel duration in ms'), integer=True)
            elif op == 'head':
                keys(item, ('op', 'degrees'))
                number(item['degrees'], -25, 44, _('Head in degrees'))
                delay += 3000
            elif op == 'lift':
                keys(item, ('op', 'mm'))
                number(item['mm'], 32, 92, _('Lift in mm'))
                delay += 3000
            elif op in ('face', 'sound'):
                keys(item, ('op', 'name'))
                choices = ANIMATIONS if op == 'face' else SOUNDS
                if not isinstance(item['name'], str) or item['name'] not in choices:
                    raise ValueError(_('Only the built-in eyes and sounds are accepted in a program.'))
                delay += 2500 if op == 'face' else 1000
            elif op in ('backpack', 'cube'):
                keys(item, ('op', 'color', 'cube') if op == 'cube' and 'cube' in item else ('op', 'color'))
                if not isinstance(item['color'], str) or item['color'] not in COLORS:
                    raise ValueError(_('Unknown color.'))
            else:
                raise ValueError(_('Unknown operation: {op}', op=op))
            if op in ('cube', 'wait_tap') and 'cube' in item:
                numeric(item['cube'], 1, 3, _('Cube number'), integer=True)
            nodes += 1
            if nodes > MAX_STEPS:
                raise ValueError(_('The program exceeds 128 steps after repetition, branches included.'))
            budget_ms += delay
            if budget_ms > MAX_SECONDS * 1000:
                raise ValueError(_('The program exceeds the 60-second budget.'))
            steps.append(normalized if op == 'if' else deepcopy(item))
            cube_required |= op in ('cube', 'wait_tap')
            face_required |= op in ('wait_face', 'search_face')
            motion |= op in ('drive', 'head', 'lift', 'search_face')
            drives |= op in ('drive', 'search_face')
        return steps, budget_ms
    steps, _budget = visit(document['steps'])
    return CompiledProgram(name.strip(), tuple(steps), cube_required, face_required, motion,
                           deepcopy(variables), conditional, drives)


class ProgramRun:
    def __init__(self):
        self.plan = None
        self.state, self.reason = 'idle', _('No sequence is running.')
        self.index = -1
        self.current = None
        self.started_at = self.step_at = self.deadline = None
        self.cube = None  # (slot, factory_id), resolved only at start.
        self.cubes = {}
        self.preparation = None
        self.results = []
        self.cleanup_errors = []
        self.variables = {}
        self.pending = deque()
        self.current_detail = {}

    @property
    def active(self):
        return self.state == 'running'

    def start(self, plan, now, cube=None):
        if self.active:
            raise ValueError(_('A sequence is already running.'))
        self.__init__()
        self.plan, self.started_at, self.cube = deepcopy(plan), now, cube
        self.variables = deepcopy(plan.initial_variables)
        self.pending = deque(deepcopy(plan.steps))
        self.state, self.reason = 'running', _('Sequence started.')

    def refuse(self, plan, reason):
        """Keep a preflight refusal readable without starting or dispatching a step."""
        if self.active:
            raise ValueError(_('A sequence is already running.'))
        self.__init__()
        self.plan, self.state, self.reason = deepcopy(plan), 'refused', reason

    def begin_step(self, now):
        if not self.active or self.current is not None:
            return None
        self.index += 1
        self.current = self.pending.popleft()
        if self.current['op'] not in ('if', 'set', 'change'):
            for key, value in self.current.items():
                if isinstance(value, dict):
                    resolved = self.variables[value['var']]
                    if key == 'ms' and type(resolved) is float and resolved.is_integer():
                        resolved = int(resolved)
                    self.current[key] = resolved
            # Recheck every resolved argument together before any command is sent.
            compile_program({'format': 'cozmo-rea.program', 'version': 1,
                             'name': self.plan.name, 'steps': [self.current]})
        self.step_at = now
        self.reason = _('Step {step} of at most {maximum}: {op}', step=self.index + 1, maximum=self.plan.max_steps, op=self.current['op'])
        return self.current

    def _value(self, value, observations):
        if isinstance(value, dict):
            if 'var' in value:
                value = self.variables[value['var']]
            else:
                name = value['sensor']
                value = observations.get(name)
                if value is None:
                    raise ValueError(_('Sensor unavailable: {name}', name=name))
        return numeric(value)

    def execute_control(self, observations):
        item = self.current
        if item['op'] == 'if':
            condition = item['condition']
            left = self._value(condition['left'], observations)
            right = self._value(condition['right'], observations)
            result = {'lt': left < right, 'le': left <= right, 'eq': left == right,
                      'ne': left != right, 'ge': left >= right, 'gt': left > right}[condition['test']]
            self.pending.extendleft(reversed(deepcopy(item['then' if result else 'else'])))
            self.current_detail = {'condition_result': result}
            return 'condition_true' if result else 'condition_false'
        value = self._value(item['value'], observations)
        variable = item['variable']
        if item['op'] == 'change':
            value = numeric(self.variables[variable] + value, label=_('Result of {name}', name=variable))
        self.variables[variable] = value
        self.current_detail = {'variable': variable, 'value': value}
        return 'variable_updated'

    def complete_step(self, evidence):
        self.results.append({'step': self.index + 1, 'op': self.current['op'], 'evidence': evidence, **self.current_detail})
        self.current_detail = {}
        self.current, self.deadline = None, None
        if not self.pending:
            self.state, self.reason = 'finished', _('Sequence finished.')

    def stop(self, reason, failed=False):
        if self.active:
            self.state, self.reason = ('failed' if failed else 'cancelled'), reason
            self.current, self.deadline = None, None

    def snapshot(self):
        return {'state': self.state, 'active': self.active, 'reason': self.reason,
                'name': self.plan.name if self.plan else '', 'step': max(0, self.index + 1),
                'total_steps': self.plan.max_steps if self.plan else 0,
                'conditional': self.plan.conditional if self.plan else False,
                'variables': deepcopy(self.variables),
                'current_op': self.current['op'] if self.current else None,
                'cube_id': self.cube[0] if self.cube else None,
                'results': deepcopy(self.results), 'cleanup_errors': list(self.cleanup_errors)}
