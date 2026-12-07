"""Read-only MCP server on the memory of the robots (docs/specs/memory.md, "Lecture par MCP").

An assistant that speaks the Model Context Protocol can read what Cozmo lived and believes, never write it: each call
opens the SQLite file of the robot read-only, and the server never connects to the robot. The tools are plain methods
of ``MemoryReader``, which can be used and tested without the MCP SDK; ``build_server`` exposes them through the SDK
(``pip install cozmonaute[mcp]``) and ``main`` runs the server on the standard input and output of the process.

Names of people are shared only when the setting "Share names with the assistant" is on (``partage.json`` in the
memory folder, written by the console); otherwise a person is ``personne:1``, ``personne:2``..., stable for the life of
the server. Search is a full-text index built in RAM at each call, so that nothing of it is left on disk.
"""
from cozmonaute.i18n import _
from cozmonaute import i18n
import argparse
from datetime import datetime, timezone
import functools
import importlib
import json
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import quote

from .memoire import EVENT_LABELS, PERSON_PREFIX, SCHEMA_VERSION, default_root, is_person, iso, names_shared
from .episodes import daily_reflection, public_view, segment_episodes


MAX_LIMIT = 100
MAX_QUERY = 200
_ROBOT = re.compile(r'[0-9a-f]{8}')
_WORD = re.compile(r'\w+')


class ToolError(Exception):
    """A tool cannot answer; the message is for the assistant."""


def _limit(value, default=20):
    if value is None:
        return default
    if type(value) is not int or value < 1:
        raise ToolError(_('limit must be a positive integer.'))
    return min(value, MAX_LIMIT)


def _since(value):
    """An ISO 8601 date or date-time as the fixed-width UTC text of the memory, or None."""
    if value is None or value == '':
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError as exc:
        raise ToolError(_('since: an ISO 8601 date, for example 2026-11-27 or 2026-11-27T10:00:00Z.')) from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return iso(moment.timestamp())


def _words(value):
    """The words of a JSON value, for the search index."""
    if isinstance(value, dict):
        return ' '.join(str(k).replace('_', ' ') + ' ' + _words(v) for k, v in value.items())
    if isinstance(value, list):
        return ' '.join(_words(v) for v in value)
    return '' if value is None else str(value).replace('_', ' ')


class MemoryReader:
    def __init__(self, root=None, share_names=None, clock=time.time):
        self.root = Path(root) if root is not None else default_root()
        self.share_names = share_names            # None: read the setting at each call
        self.clock = clock
        self._aliases = {}                        # real person subject -> personne:N

    # Files

    def robots(self):
        """The robots that have a memory, the most recently changed first."""
        found = []
        try:
            files = list(self.root.iterdir())
        except OSError:
            return []
        for path in files:
            if path.suffix == '.sqlite' and _ROBOT.fullmatch(path.stem):
                changed = max((p.stat().st_mtime for p in (path, Path(str(path) + '-wal')) if p.exists()))
                found.append({'robot': path.stem, 'modifie_a': iso(changed)})
        return sorted(found, key=lambda r: r['modifie_a'], reverse=True)

    def _open(self, robot):
        if robot is None:
            robots = self.robots()
            if not robots:
                raise ToolError(_('No robot memory: Cozmo has not experienced anything with the console yet.'))
            robot = robots[0]['robot']
        elif not isinstance(robot, str) or not _ROBOT.fullmatch(robot):
            raise ToolError(_('robot: 8 hexadecimal digits, as returned by memory_robots.'))
        path = self.root / (robot + '.sqlite')
        if not path.exists():
            raise ToolError(_('No memory for robot {robot}.', robot=robot))
        try:
            db = sqlite3.connect('file:{}?mode=ro'.format(quote(str(path))), uri=True)
            db.execute('PRAGMA query_only = ON')
            if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
                db.close()
                raise ToolError(_('Unknown memory version.'))
        except sqlite3.Error as exc:
            raise ToolError(_('Unreadable memory ({error}).', error=type(exc).__name__)) from exc
        db.row_factory = sqlite3.Row
        return db

    # Names

    def _shared(self):
        return names_shared(self.root) if self.share_names is None else bool(self.share_names)

    def _mask(self, subject, shared):
        if shared or not is_person(subject):
            return subject
        if subject not in self._aliases:
            self._aliases[subject] = PERSON_PREFIX + str(len(self._aliases) + 1)
        return self._aliases[subject]

    def _unmask(self, subject, shared):
        if shared or not is_person(subject):
            return subject
        real = next((real for real, alias in self._aliases.items() if alias == subject), None)
        if real is None:
            raise ToolError(_('Unknown person: names are not shared; use a subject returned by memory_recent or memory_search.'))
        return real

    # Rows

    @staticmethod
    def _people(db):
        return [r[0] for r in db.execute(' UNION '.join('SELECT DISTINCT sujet FROM ' + table
                + " WHERE sujet LIKE 'personne:%'" for table in ('evenements', 'faits', 'jalons')))]

    def _public(self, value, shared, people):
        return public_view(value, share_names=shared, people=people, aliases=self._aliases)

    def _event(self, row, shared, people=()):
        try:
            data = json.loads(row['donnees'])
        except ValueError:
            data = {}
        return self._public({'id': row['id'], 'date': row['a'], 'type': row['type'],
                'libelle': i18n._(EVENT_LABELS.get(row['type'], row['type'].replace('_', ' '))),
                'sujet': row['sujet'], 'donnees': data, 'source': row['source'],
                'nature': 'observation', 'confiance': 1.0, 'importance': row['importance']}, shared, people)

    def _fact(self, row, shared, people=()):
        return self._public({'id': row['id'], 'sujet': row['sujet'], 'predicat': row['predicat'],
                'valeur': json.loads(row['valeur']), 'nature': row['nature'], 'source': row['source'],
                'confiance': row['confiance'], 'date': row['confirme_a'], 'cree_a': row['cree_a'],
                'preuves': json.loads(row['preuves']), 'expire_a': row['expire_a']}, shared, people)

    def _live_facts(self, db, where='', args=()):
        now = iso(self.clock())
        return db.execute('SELECT * FROM faits WHERE (expire_a IS NULL OR expire_a >= ?)' + where
                          + ' ORDER BY sujet, predicat', (now, *args)).fetchall()

    # Tools

    def episodes(self, limit=20, robot=None):
        """Derived episodes over a bounded evidence window, never observations."""
        limit = _limit(limit)
        shared, db = self._shared(), self._open(robot)
        try:
            rows = [dict(r) for r in db.execute('SELECT * FROM evenements ORDER BY a DESC, id DESC LIMIT 100')]
            for row in rows:
                row['donnees'] = json.loads(row['donnees'])
            total = db.execute('SELECT COUNT(*) FROM evenements').fetchone()[0]
            views = segment_episodes(rows, now=self.clock(), total_count=total)
            return self._public([dict(v, date=v['ended_at']) for v in reversed(views[-limit:])],
                                shared, self._people(db))
        finally:
            db.close()

    def reflections(self, limit=20, robot=None):
        """Stored daily interpretations with dates and original source event ids."""
        limit = _limit(limit)
        shared, db = self._shared(), self._open(robot)
        try:
            facts = db.execute("SELECT * FROM faits WHERE predicat LIKE 'reflexion:%' "
                               "AND nature = 'interpretation' AND (expire_a IS NULL OR expire_a >= ?) "
                               "ORDER BY predicat DESC, confirme_a DESC, id DESC LIMIT ?", (iso(self.clock()), limit)).fetchall()
            views = []
            for fact in facts:
                value, sources = json.loads(fact['valeur']), json.loads(fact['preuves'])
                if not isinstance(value, dict) or value.get('view_version') != 1 or not sources or len(sources) > 100:
                    continue
                marks = ','.join('?' for _unused in sources)
                rows = [dict(r) for r in db.execute('SELECT * FROM evenements WHERE id IN (' + marks + ')', sources)]
                if len(rows) != len(sources):
                    continue
                for row in rows:
                    row['donnees'] = json.loads(row['donnees'])
                view = daily_reflection(rows, now=self.clock(), day=value['day'], share_names=shared,
                                        complete=value.get('complete', False))
                view.update(subject=fact['sujet'], date=fact['confirme_a'], source=fact['source'],
                            confidence=fact['confiance'])
                views.append(view)
            return self._public(views, shared, self._people(db))
        finally:
            db.close()

    def recent(self, limit=20, type=None, robot=None):
        """The latest events, newest first."""
        limit = _limit(limit)
        if type is not None and type not in EVENT_LABELS:
            raise ToolError(_('Unknown type; types: {types}.', types=', '.join(sorted(EVENT_LABELS))))
        shared, db = self._shared(), self._open(robot)
        try:
            rows = db.execute('SELECT * FROM evenements' + (' WHERE type = ?' if type else '')
                              + ' ORDER BY a DESC, id DESC LIMIT ?', ((type,) if type else ()) + (limit,)).fetchall()
            people = self._people(db)
            return [self._event(row, shared, people) for row in rows]
        finally:
            db.close()

    def facts(self, subject, robot=None):
        """What Cozmo believes about a subject (cube1, chargeur, personne:1...)."""
        if not isinstance(subject, str) or not subject:
            raise ToolError(_('Missing subject.'))
        shared = self._shared()
        real = self._unmask(subject, shared)
        db = self._open(robot)
        try:
            people = self._people(db)
            return [self._fact(row, shared, people) for row in self._live_facts(db, ' AND sujet = ?', (real,))]
        finally:
            db.close()

    def search(self, query, since=None, limit=20, robot=None):
        """Events and facts whose words match all the words of the query (accents ignored, word starts match)."""
        limit, since = _limit(limit), _since(since)
        if not isinstance(query, str) or len(query) > MAX_QUERY:
            raise ToolError(_('query: text of at most {limit} characters.', limit=MAX_QUERY))
        words = _WORD.findall(query)
        if not words:
            raise ToolError(_('query: at least one word.'))
        shared, db = self._shared(), self._open(robot)
        index = sqlite3.connect(':memory:')
        try:
            index.execute("CREATE VIRTUAL TABLE t USING fts5(sorte UNINDEXED, ref UNINDEXED, texte,"
                          " tokenize = 'unicode61 remove_diacritics 2')")
            events = {row['id']: row for row in db.execute(
                'SELECT * FROM evenements' + (' WHERE a >= ?' if since else ''), (since,) if since else ())}
            facts = {row['id']: row for row in self._live_facts(db, ' AND cree_a >= ?' if since else '',
                                                                (since,) if since else ())}
            people = self._people(db)
            for ident, row in events.items():
                data = self._event(row, shared, people)['donnees']
                subject = self._mask(row['sujet'], shared) or ''
                text = ' '.join((i18n._(EVENT_LABELS.get(row['type'], '')), row['type'].replace('_', ' '),
                                 subject.replace(':', ' '), _words(data)))
                index.execute('INSERT INTO t VALUES (?, ?, ?)', ('evenement', ident, text))
            for ident, row in facts.items():
                subject = self._mask(row['sujet'], shared)
                text = ' '.join((subject.replace(':', ' '), row['predicat'].replace('_', ' '),
                                 _words(self._fact(row, shared, people)['valeur']), row['nature']))
                index.execute('INSERT INTO t VALUES (?, ?, ?)', ('fait', ident, text))
            match = ' '.join('"{}"*'.format(word) for word in words)
            hits = index.execute('SELECT sorte, ref FROM t WHERE t MATCH ? ORDER BY rank LIMIT ?',
                                 (match, limit)).fetchall()
            return [dict(self._event(events[ref], shared, people), sorte='evenement') if kind == 'evenement'
                    else dict(self._fact(facts[ref], shared, people), sorte='fait') for kind, ref in hits]
        finally:
            index.close()
            db.close()


def _report_errors(tool, sdk_error):
    """A tool whose ToolError reaches the assistant as an error with its message."""
    @functools.wraps(tool)
    def wrapper(*args, **kwargs):
        try:
            return tool(*args, **kwargs)
        except ToolError as exc:
            raise sdk_error(str(exc)) from exc
    return wrapper


def build_server(reader):
    """The MCP server (``mcp`` package, 2.x) with the read-only tools of a reader."""
    module = importlib.import_module('mcp.server.mcpserver')
    errors = importlib.import_module('mcp.server.mcpserver.exceptions')
    server = module.MCPServer(
        'cozmonaute-memoire',
        instructions=(
            "Read-only memory of a Cozmo robot, kept by the Cozmonaute console: events it lived (an observation by "
            "the robot) and facts it believes, each with its source, nature (observation, deduction, interpretation), "
            "confidence and UTC date. Never present an interpretation or a deduction as something observed. People "
            "are personne:N unless their owner chose to share the names."))
    r = reader

    def memory_robots() -> list[dict]:
        """Robots that have a memory, the most recently changed first; the first one is used by default."""
        return r.robots()

    def memory_recent(limit: int = 20, type: str | None = None, robot: str | None = None) -> list[dict]:
        """Latest events (at most 100), newest first, optionally of one type (e.g. objet_deplace_hors_vue, jeu_fini,
        visage_vu, touche)."""
        return r.recent(limit, type, robot)

    def memory_search(query: str, since: str | None = None, limit: int = 20, robot: str | None = None) -> list[dict]:
        """Full-text search (French, accents ignored) over the events and facts, optionally since an ISO date."""
        return r.search(query, since, limit, robot)

    def memory_facts(sujet: str, robot: str | None = None) -> list[dict]:
        """What the robot believes about a subject: cube1, cube2, cube3, chargeur, or a person (personne:N)."""
        return r.facts(sujet, robot)

    def memory_episodes(limit: int = 20, robot: str | None = None) -> list[dict]:
        """Episodes derived from at most 100 events, with sources, date, nature and confidence."""
        return r.episodes(limit, robot)

    def memory_reflections(limit: int = 20, robot: str | None = None) -> list[dict]:
        """Daily interpretations saved by the session; never present these as observations."""
        return r.reflections(limit, robot)

    for tool in (memory_robots, memory_recent, memory_search, memory_facts, memory_episodes, memory_reflections):
        server.add_tool(_report_errors(tool, errors.ToolError))
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=_("Read-only MCP server for Cozmo's memory (standard input and output)."))
    parser.add_argument('--dossier', help=_("Memory directory (defaults to the console's directory)"))
    args = parser.parse_args(argv)
    try:
        server = build_server(MemoryReader(args.dossier))
    except ImportError:
        parser.exit(1, _('The MCP package (2.x) is missing: pip install cozmonaute[mcp]\n'))
    server.run()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
