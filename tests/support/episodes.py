"""Helpers shared by the unit, integration and system parts of test_episodes."""
from datetime import datetime, timezone
from cozmonaute.memory import iso


START = datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()

LEA = 'personne:Léa'

NOE = 'personne:Noé'

NOW = START + 12 * 3600

def event(ident, kind, seconds=0, person=None, data=None, **extra):
    return {'id': ident, 'kind': kind, 'subject': person, 'data': data or {},
            'at': iso(START + seconds), 'source': 'robot', 'nature': 'observation', **extra}

def game(ident, seconds=0, person=LEA, name='cache_cache', won=False, shared=True):
    data = {'jeu': name}
    if won is not None:
        data['gagne'] = won
    return event(ident, 'jeu_fini' if shared else 'jeu_solo', seconds, person, data)
