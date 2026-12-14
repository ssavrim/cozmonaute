"""Bounded automatic cube preparation for the existing program runner."""

from .i18n import _


def restore(session):
    preparation = session.program.preparation
    if preparation:
        for slot, factory, color in preparation.get('lights', []):
            session.cube_blinks.pop(slot, None)
            if session.cube_connections.get(slot, {}).get('factory_id') == factory and session.client:
                session._cube_light(slot, color, temporary=True)
        preparation['lights'] = []


def tick(session, now):
    run = session.program
    preparation = run.preparation
    try:
        if session.motion.stop_latched:
            session._stop_program(_('Preparation stopped.'))
            return
        problem = session._program_problem(now, run.plan, None, camera_start=run.plan.uses('search_face'), check_cube=False)
        if problem:
            session._stop_program(problem)
            return
        if preparation.get('blink_until') is not None:
            if any(session.cube_connections.get(slot, {}).get('factory_id') != factory
                   for slot, factory in run.cubes.values()):
                session._stop_program(_('A cube was disconnected. Shake it, then tap Play or Run again.'))
                return
            if now < preparation['blink_until']:
                return
            restore(session)
            run.preparation = None
            run.started_at = now
            run.reason = _('Sequence started.')
            return
        needed = run.plan.cube_numbers
        bindings = {}
        for number in sorted(needed - {None}):
            candidates = [(slot, cube['factory_id']) for slot, cube in sorted(session.cube_connections.items())
                          if session._cube_number(cube['type']) == number
                          and sum(other['factory_id'] == cube['factory_id'] for other in session.cube_connections.values()) == 1]
            if candidates:
                bindings[number] = candidates[0]
        if None in needed:
            candidates = [(slot, cube['factory_id']) for slot, cube in sorted(session.cube_connections.items())
                          if sum(other['factory_id'] == cube['factory_id'] for other in session.cube_connections.values()) == 1]
            if candidates:
                bindings[None] = candidates[0]
        missing = needed - bindings.keys()
        number = next(iter(sorted((missing or needed) - {None})), None)
        if now >= preparation['deadline']:
            session._stop_program(_('Cube {number} is asleep. Shake it, then tap Play or Run again.', number=number) if number
                                  else _('A cube is asleep. Shake it, then tap Play or Run again.'), failed=True)
            return
        if not missing:
            run.cubes = bindings
            run.cube = bindings.get(None) or next(iter(bindings.values()))
            chosen = sorted(set(bindings.values()))
            preparation['lights'] = [(slot, factory, session.cube_connections[slot].get('color', 'off'))
                                     for slot, factory in chosen]
            preparation['blink_until'] = now + session.CUBE_BLINK_S
            run.reason = _('Use the blinking cubes.') if len(chosen) > 1 else _('Use the blinking cube.')
            for slot, _factory in chosen:
                session._cube_blink(slot, now)
            return
        run.reason = _('Shake cube {number} to wake it.', number=number) if number else _('Shake a cube to wake it.')
        if any(slot not in session.cube_slots.connected for slot in session.cube_slots.reserved):
            return
        candidates = [(factory, obj) for factory, obj in session.objects.items()
                      if obj.get('type_value') in (missing - {None} if number else {1, 2, 3})
                      and now - obj['seen_at'] < 30
                      and now - session.cube_attempts.get(factory, -1e9) >= session.CUBE_CONNECT_TIMEOUT_S]
        candidates.sort(key=lambda item: (session.cube_attempts.get(item[0], -1e9), item[0]))
        if candidates:
            factory, obj = candidates[0]
            session._request_cube_connection(session.client, factory, obj['type_value'], now=now)
    except Exception:
        session._stop_program(_('Preparing the cubes failed. Shake the cubes, then try again.'), failed=True)
