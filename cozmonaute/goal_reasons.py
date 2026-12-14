"""Best-effort console annotations for autonomous goals."""
from itertools import islice
import queue
import re
import threading
import weakref

from . import i18n
from .event_journal import Level
from .i18n import _, N_
from .memoire import OUTCOME_WINDOW
from .protection import REASONS

MAX_CITED = 3
MAX_SCANNED = OUTCOME_WINDOW
_TOKEN = re.compile(r'[a-z0-9_]{1,32}')
_STATUSES = {
    'success': N_('success'),
    'failed': N_('failed'),
    'interrupted': N_('interrupted'),
}
_CAUSES = {
    'stop': N_('stop requested'),
    'picked_up': N_('picked up'),
    'falling': N_('falling'),
    'link_lost': N_('link lost'),
    'controller_error': N_('controller error'),
    'companion_stopped': N_('companion stopped'),
    'suppressed': N_('suppressed'),
    'replaced': N_('replaced'),
    'not_started': N_('not started'),
    'revoked': N_('revoked'),
    'exploration_finished': N_('exploration finished'),
    'route_finished': N_('route finished'),
    'obstacles': N_('obstacles'),
    'exploration_stopped': N_('exploration stopped'),
    'cube_found': N_('cube found'),
    'cube_not_found': N_('cube not found'),
    'face_in_view': N_('face in view'),
    'face_lost': N_('face lost'),
    'face_detected': N_('face detected'),
    'timeout': N_('timeout'),
    'search_stopped': N_('search stopped'),
    'dispatched': N_('dispatched'),
    'game_finished': N_('game finished'),
    'game_aborted': N_('game aborted'),
    'game_stopped': N_('game stopped'),
    'measurement': N_('measurement'),
    'trial_stopped': N_('trial stopped'),
    'contact': N_('contact'),
    'no_contact': N_('no contact'),
    'hand_activity_cleared': N_('hand activity cleared'),
    'movement_window_elapsed': N_('movement window elapsed'),
    'motion_halted': N_('motion halted'),
    'move_cancelled': N_('move cancelled'),
    'drive_cancelled': N_('drive cancelled'),
    'entered_sleep': N_('entered sleep'),
    'transition_cancelled': N_('transition cancelled'),
    'transition_replaced': N_('transition replaced'),
    'first_contact': N_('first contact'),
    'on_charger': N_('on charger'),
    'return_cancelled': N_('return cancelled'),
    'return_failed': N_('return failed'),
    'return_stopped': N_('return stopped'),
    'exit_completed': N_('exit completed'),
    'exit_failed': N_('exit failed'),
    'exit_stopped': N_('exit stopped'),
    'relocalisation_completed': N_('relocalisation completed'),
    'relocalisation_failed': N_('relocalisation failed'),
    'relocalisation_stopped': N_('relocalisation stopped'),
}


def _matches(row, goal, reaction):
    data = row.get('donnees') if isinstance(row, dict) else None
    if not isinstance(data, dict) or data.get('goal') != goal:
        return False
    status = data.get('status')
    if not isinstance(status, str) or status not in _STATUSES or type(row.get('id')) is not int:
        return False
    return reaction is None or data.get('reaction') == reaction


def cited_outcomes(rows, goal, reaction=None):
    """Up to MAX_CITED newest matching rows (rows are newest first)."""
    matches = (row for row in islice(rows, MAX_SCANNED) if _matches(row, goal, reaction))
    return list(islice(matches, MAX_CITED))


def goal_journal_line(goal, rows, reaction=None, cube_taken=0):
    """Only structured decision inputs and associated history, never brain.reason."""
    label = goal if isinstance(goal, str) and _TOKEN.fullmatch(goal) else _('unknown goal')
    if isinstance(reaction, str) and _TOKEN.fullmatch(reaction):
        label += '/' + reaction
    cited = cited_outcomes(rows, goal, reaction) if rows is not None else []
    if cited:
        counts = {status: sum(row['donnees']['status'] == status for row in cited) for status in _STATUSES}
        latest = cited[0]['donnees']
        cause = latest.get('cause')
        message = (_CAUSES.get(cause) or REASONS.get(cause)) if isinstance(cause, str) else None
        history = _('related outcomes: {success} succeeded, {failed} failed, {interrupted} interrupted; '
                    'latest {status} ({cause}); records {records}',
                    status=i18n._(_STATUSES[latest['status']]), cause=i18n._(message) if message else _('unknown cause'),
                    records=', '.join('#%d' % row['id'] for row in cited), **counts)
    elif rows is None:
        history = _('outcome history unavailable')
    elif not rows:
        history = _('no earlier outcome recorded')
    else:
        history = _('no match among the last {limit} outcomes', limit=MAX_SCANNED)
    if reaction == 'cube_again' and type(cube_taken) is int and cube_taken >= 2:
        return _('Goal {goal}: cube taken {count} times this week. {history}',
                 goal=label, count=cube_taken, history=history)
    return _('Goal {goal}: {history}', goal=label, history=history)


class GoalJournal:
    """Bound the backlog and keep translation and emission off the control thread."""

    def __init__(self, journal):
        self.pending = queue.Queue(maxsize=32)
        self.worker = threading.Thread(target=self._run, args=(self.pending, journal),
                                       daemon=True, name='goal-journal')
        self.worker.start()
        # The worker owns neither the session nor this wrapper.
        self._stop = weakref.finalize(self, self._shutdown, self.pending)

    def offer(self, goal, rows, reaction, cube_taken, choice=None):
        try:
            own = choice if choice and choice.goal == goal else None
            self.pending.put_nowait((goal, rows, reaction, cube_taken, own and own.scores.copy(),
                                     own and own.bonus.copy(), own and own.curious,
                                     own and own.remembered))
        except Exception:
            # Drop annotations on overload or queue failure.
            pass

    @staticmethod
    def _run(pending, journal):
        while True:
            item = pending.get()
            try:
                if item is None:
                    return
                goal, rows, reaction, taken, scores, bonus, curious, remembered = item
                line = goal_journal_line(goal, rows, reaction, taken)
                if scores:
                    summary = ', '.join(
                        f"{arm}={_('untried') if score == 'new' else format(score, '.3f')}"
                        for arm, score in sorted(scores.items()))
                    line = _('{line} | UCB scores: {scores}', line=line, scores=summary)
                    if remembered:
                        line = _('{line} | scores include earlier sessions', line=line)
                if bonus:
                    detail = ', '.join(f'{arm}=+{total:.3f} ({novelty:.2f}+{surprise:.2f})'
                                       for arm, (total, novelty, surprise) in sorted(bonus.items()))
                    line = _('{line} | curiosity (novelty+surprise): {detail}', line=line, detail=detail)
                    if curious:
                        line = _('{line} | curiosity changed the choice', line=line)
                journal.emit('console', Level.EVENT, line)
            except Exception:
                # A malformed record or closed sink must not disable later annotations.
                pass
            finally:
                pending.task_done()

    @staticmethod
    def _shutdown(pending):
        # No producers remain. Discard queued annotations at shutdown.
        while True:
            try:
                pending.get_nowait()
                pending.task_done()
            except queue.Empty:
                pending.put_nowait(None)
                return

    def close(self):
        self._stop()
        self.worker.join(timeout=.2)
