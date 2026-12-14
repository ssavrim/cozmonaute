"""Local memory of one robot: what happened, what Cozmo believes, its states and its life.

One SQLite file per robot serial number (docs/specs/memory.md). Writes go through
one worker thread, so callers that hold the robot lock never wait on the disk;
reads are short and take the memory's own lock. Without a root directory the
memory lives in RAM only (tests, or a session that was not given a folder).
"""
from cozmonaute.i18n import _, N_
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import sqlite3
import threading
import time


OUTCOME_WINDOW = 100
SCHEMA_VERSION = 4
MAX_DATA_BYTES = 4096
MAX_SUBJECT = 100
MAX_TEXT = 500
RETENTION_DAYS = 30
IMPORTANT_RETENTION_DAYS = 365
IMPORTANT = .7
MAX_EVENTS = 50000

# Closed list of the events worth remembering, with their importance (0 to 1).
EVENT_TYPES = {
    'objectif_termine': .3,
    'objet_deplace_hors_vue': .5, 'cube_retrouve': .4, 'cube_perdu': .5, 'jeu_fini': .6, 'jeu_solo': .4,
    'visage_vu': .3, 'personne_partie': .2, 'touche': .2, 'souleve': .3, 'retourne': .4,
    'retour_chargeur': .3, 'humeur': .2, 'naissance': 1., 'anniversaire': .9, 'stade': .9,
    'competence': .8, 'personne_connue': .8, 'retrouvailles': .7,
}
# How each event reads, for the interface and the assistant.
EVENT_LABELS = {
    'objectif_termine': N_('goal outcome'),
    'objet_deplace_hors_vue': N_('cube moved out of my sight'), 'cube_retrouve': N_('cube found'),
    'cube_perdu': N_('cube not found'), 'jeu_fini': N_('game finished'), 'jeu_solo': N_('solo game finished'), 'visage_vu': N_('face seen'),
    'personne_partie': N_('person left'), 'touche': N_('touched'), 'souleve': N_('picked up'), 'retourne': N_('turned over'),
    'retour_chargeur': N_('return to charger'), 'humeur': N_('mood'), 'naissance': N_('birth'),
    'anniversaire': N_('birthday'), 'stade': N_('new stage'), 'competence': N_('new skill'),
    'personne_connue': N_('new person known'), 'retrouvailles': N_('reunion'),
}
EVENT_SOURCES = ('robot', 'interface')
PERSON_PREFIX = 'personne:'
FACT_NATURES = ('observation', 'deduction', 'interpretation')
FACT_SOURCES = ('robot', 'cozmonaute', 'personne', 'assistant')
MILESTONE_TYPES = ('naissance', 'premier_visage', 'premier_cube', 'anniversaire', 'stade', 'competence', 'personne')
LIFE_FIELDS = ('naissance_a', 'nom', 'stade', 'stade_depuis', 'vacances_depuis', 'heure_coucher', 'vacances_cumul_s',
               'oubli_avant', 'activite_vacances_cumul_s')
LEARNING_SUBJECT = 'compagnon'       # curiosity and preference state of the companion (a personal learning)
LEARNING_TTL_DAYS = 30               # a context nobody visited for this long is forgotten
LEARNING_PREFIXES = ('bandit:', 'curiosite:')
# Bound of the exported state: 512 bandit contexts + 72 curiosity visits + 144 skill predictions = 728. Above it, never refused.
MAX_LEARNING_FACTS = 1024
ERASE_SCOPES = ('tout', 'personne', 'personnes', 'avant')

_HAND_SCHEMA = """
CREATE TABLE modeles_mains (
    kind TEXT NOT NULL, label TEXT NOT NULL, owner TEXT NOT NULL, created_at TEXT NOT NULL,
    action TEXT NOT NULL, landmarks TEXT NOT NULL, PRIMARY KEY (kind, label, owner));
CREATE TABLE vocabulaire_couleurs (
    owner TEXT PRIMARY KEY, created_at TEXT NOT NULL, statistiques TEXT NOT NULL);
"""
_BASE_TABLES = ('evenements', 'faits', 'etats', 'vie', 'jalons')
_SCHEMA = """
CREATE TABLE evenements (
    id INTEGER PRIMARY KEY, a TEXT NOT NULL, type TEXT NOT NULL, sujet TEXT,
    donnees TEXT NOT NULL DEFAULT '{}', source TEXT NOT NULL, importance REAL NOT NULL);
CREATE INDEX evenements_a ON evenements (a);
CREATE INDEX evenements_type ON evenements (type, a);
CREATE INDEX evenements_sujet ON evenements (sujet);
CREATE TABLE faits (
    id INTEGER PRIMARY KEY, sujet TEXT NOT NULL, predicat TEXT NOT NULL, valeur TEXT NOT NULL,
    nature TEXT NOT NULL, source TEXT NOT NULL, confiance REAL NOT NULL,
    cree_a TEXT NOT NULL, confirme_a TEXT NOT NULL, preuves TEXT NOT NULL DEFAULT '[]', expire_a TEXT,
    UNIQUE (sujet, predicat));
CREATE TABLE etats (nom TEXT PRIMARY KEY, valeur REAL NOT NULL, age REAL NOT NULL, enregistre_a TEXT NOT NULL,
    donnees TEXT);
CREATE TABLE vie (
    id INTEGER PRIMARY KEY CHECK (id = 1), naissance_a TEXT, nom TEXT, stade TEXT, stade_depuis TEXT,
    vacances_depuis TEXT, heure_coucher TEXT, vacances_cumul_s REAL NOT NULL DEFAULT 0, oubli_avant TEXT,
    activite_vacances_cumul_s REAL NOT NULL DEFAULT 0);
CREATE TABLE jalons (id INTEGER PRIMARY KEY, a TEXT NOT NULL, type TEXT NOT NULL, sujet TEXT, texte TEXT NOT NULL);
""" + _HAND_SCHEMA
_TABLES = _BASE_TABLES + ('modeles_mains', 'vocabulaire_couleurs')


def default_root():
    """The folder that holds the memory files, private to the user."""
    override = os.environ.get('COZMO_MEMORY_DIR')
    if override:
        return Path(override)
    data_home = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    return data_home / 'cozmo-console' / 'memoire'


SHARING_FILE = 'partage.json'


def names_shared(root=None):
    """Whether the person chose to share the names with an assistant (off when unset or unreadable)."""
    try:
        return json.loads((Path(root if root is not None else default_root()) / SHARING_FILE).read_text()) \
            .get('noms') is True
    except (OSError, ValueError, AttributeError):
        return False


def set_names_shared(shared, root=None):
    """Write the sharing setting, private to the user (the console does it from its settings)."""
    root = Path(root if root is not None else default_root())
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    tmp = root / (SHARING_FILE + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(json.dumps({'noms': bool(shared)}))
    tmp.replace(root / SHARING_FILE)


def iso(timestamp):
    """A fixed-width UTC timestamp, so that text order is time order."""
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


def from_iso(text):
    """Seconds since the epoch of a memory timestamp, or None when it cannot be read."""
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except (AttributeError, TypeError, ValueError):
        return None


def _subject(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > MAX_SUBJECT:
        raise ValueError(_('Invalid subject'))
    return value


def person_subject(label):
    """The subject under which a person (a face label) is remembered."""
    if not isinstance(label, str) or not label.strip():
        raise ValueError(_('Invalid person'))
    return _subject(PERSON_PREFIX + label.strip())


def is_person(subject):
    return isinstance(subject, str) and subject.startswith(PERSON_PREFIX)


def _json(value, limit=MAX_DATA_BYTES):
    text = json.dumps(value if value is not None else {}, ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False)
    if len(text.encode()) > limit:
        raise ValueError(_('Data too large'))
    return text


class Memoire:
    def __init__(self, root=None, clock=time.time):
        self.root = Path(root) if root is not None else None
        self.clock = clock
        self.lock = threading.RLock()
        self.db = None
        self.path = None
        self.robot = None
        self.state = 'closed'
        self.message = None
        # When the robot was last alive in this memory before it was opened (seconds since the epoch), or None.
        self.last_activity = None
        self._queue = None
        self._worker = None
        self.recent_outcomes = None
        self.curiosity_limit = 0
        self._curiosity_charges = ()
        self._opening = 0
        self._episodes_cache = None
        self._reflection_cache = None
        self._view_generation = 0

    # Opening and closing

    def open(self, serial):
        """Open (or create) the memory of the robot with this serial number.

        Returns a token that `close(token=...)` accepts, so a late caller only closes its own opening."""
        if type(serial) is not int or not 0 < serial < 2**32:
            raise ValueError(_('Invalid serial number'))
        self.close()
        robot = '{:08x}'.format(serial)
        with self.lock:
            message = None
            if self.root is None:
                db, path = self._connect(':memory:'), None
            else:
                self.root.mkdir(parents=True, exist_ok=True)
                os.chmod(self.root, 0o700)
                path = self.root / (robot + '.sqlite')
                try:
                    db = self._connect(path)
                except MigrationError as exc:
                    self.state = 'closed'
                    self.message = _('Memory migration failed: {error}', error=exc)
                    raise
                except (sqlite3.DatabaseError, UnsupportedMemory) as exc:
                    aside = path.with_name('{}.invalide-{}.sqlite'.format(robot, int(self.clock())))
                    for suffix in ('', '-wal', '-shm'):
                        source = Path(str(path) + suffix)
                        if source.exists():
                            source.replace(Path(str(aside) + suffix))
                    db = self._connect(path)
                    message = (_('Unreadable memory ({error}): set aside, Cozmo starts again with an empty memory.', error=type(exc).__name__))
            self.db, self.path, self.robot = db, path, robot
            self.state = 'open' if path is not None else 'memory'
            self.message = message
            # Read before anything of this connection is written, and before old events are forgotten.
            self.last_activity = self._latest(db)
            self._queue = queue.Queue()
            self._worker = threading.Thread(target=self._write_loop, args=(self._queue, db), daemon=True,
                                            name='memoire')
            self._worker.start()
            self._forget_locked(self.clock())
            self._refresh_outcomes(db)
            self._opening += 1
            return self._opening

    @staticmethod
    def _latest(db):
        """The latest date written in the memory: an event, the saved states or a milestone."""
        row = db.execute('SELECT max(a) FROM (SELECT max(a) AS a FROM evenements UNION ALL'
                         ' SELECT max(enregistre_a) FROM etats UNION ALL SELECT max(a) FROM jalons)').fetchone()
        return from_iso(row[0]) if row and row[0] else None

    def _connect(self, path):
        if path != ':memory:':
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            os.close(fd)
            os.chmod(path, 0o600)
        db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        try:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if version == 0 and not tables:
                if path != ':memory:':
                    db.execute('PRAGMA journal_mode = WAL')
                db.executescript('BEGIN;' + _SCHEMA + 'PRAGMA user_version = {};COMMIT;'.format(SCHEMA_VERSION))
            elif version in (1, 2, 3) and set(_BASE_TABLES) <= tables:
                # Validate and back up before touching the user's known schema.
                try:
                    if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                        raise sqlite3.DatabaseError('quick_check')
                    backup_path = Path(path).with_suffix('.v{}.sqlite'.format(version))
                    if not backup_path.exists():
                        fd = os.open(backup_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                        os.close(fd)
                        try:
                            with sqlite3.connect(str(backup_path)) as backup:
                                db.backup(backup)
                        except Exception:
                            backup_path.unlink(missing_ok=True)
                            raise
                    db.execute('BEGIN IMMEDIATE')
                    if version == 1:
                        self._migrate_v1(db)
                    if version <= 2:
                        self._migrate_v2(db)
                    self._migrate_v3(db)
                    db.execute('COMMIT')
                except Exception as exc:
                    try:
                        if db.in_transaction:
                            db.execute('ROLLBACK')
                    finally:
                        # Even a failed rollback must not enter the invalid-file recovery path.
                        # Closing this connection below also rolls back an unfinished transaction.
                        raise MigrationError(str(exc)) from exc
            elif version != SCHEMA_VERSION or not set(_TABLES) <= tables:
                raise UnsupportedMemory('version {}'.format(version))
            elif db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise sqlite3.DatabaseError('quick_check')
            db.execute('PRAGMA foreign_keys = ON')
            # With the WAL journal, a sync at each write is not needed to keep the file sound: a power cut may lose
            # the last events. A sync at each write took 50 ms on a slow disk.
            db.execute('PRAGMA synchronous = NORMAL')
        except BaseException:
            db.close()
            raise
        return db

    @staticmethod
    def _migrate_v1(db):
        db.execute('ALTER TABLE vie ADD COLUMN vacances_cumul_s REAL NOT NULL DEFAULT 0')
        db.execute('ALTER TABLE etats ADD COLUMN donnees TEXT')
        db.execute('PRAGMA user_version = 2')

    @staticmethod
    def _migrate_v2(db):
        db.execute('ALTER TABLE vie ADD COLUMN oubli_avant TEXT')
        db.execute('ALTER TABLE vie ADD COLUMN activite_vacances_cumul_s REAL NOT NULL DEFAULT 0')
        # Legacy files have no reference counter: avoid subtracting holidays predating their last activity.
        db.execute('UPDATE vie SET activite_vacances_cumul_s = vacances_cumul_s')
        db.execute('PRAGMA user_version = 3')

    @staticmethod
    def _migrate_v3(db):
        # executescript commits implicitly; keep the caller's transaction intact.
        for statement in _HAND_SCHEMA.split(';'):
            if statement.strip():
                db.execute(statement)
        db.execute('PRAGMA user_version = 4')

    @staticmethod
    def _note_activity(db, at):
        """Save the holiday counter at the latest activity reference, before inserting its row."""
        latest = Memoire._latest(db)
        if latest is None or from_iso(at) >= latest:
            row = db.execute('SELECT vacances_cumul_s, vacances_depuis FROM vie WHERE id = 1').fetchone()
            if row:
                # Include the part of an active holiday already elapsed at this reference.
                baseline = row[0] + (max(0.0, from_iso(at) - from_iso(row[1])) if row[1] else 0.0)
                db.execute('UPDATE vie SET activite_vacances_cumul_s = ? WHERE id = 1', (baseline,))

    def close(self, wait=True, token=None):
        """Write what is pending, then close. Without wait, the worker closes on its own.
        With a token, close only if the memory is still the one that this token opened."""
        with self.lock:
            if token is not None and token != self._opening:
                return
            q, worker = self._queue, self._worker
            self._queue = self._worker = None
            self.recent_outcomes = None
            self._curiosity_charges = ()
            if q is None:
                return
            q.put(None)
        if wait and worker is not threading.current_thread():
            worker.join(timeout=5)

    def _write_loop(self, q, db):
        """Run the writes of one opened memory, then close its database."""
        while True:
            item = q.get()
            try:
                if item is None:
                    with self.lock:
                        db.close()
                        if self.db is db:
                            self.db = None
                            self.state = 'closed'
                    return
                with self.lock:
                    try:
                        item(db)
                    except Exception as exc:
                        if db.in_transaction:
                            db.execute('ROLLBACK')
                        self.message = _('Unable to write to memory: {error}', error=exc)
            finally:
                q.task_done()

    def flush(self, timeout=5):
        """Wait until every pending write is done (tests, shutdown)."""
        with self.lock:
            q = self._queue
        if q is None:
            return True
        done = threading.Event()
        q.put(lambda _db: done.set())
        return done.wait(timeout)

    def _submit(self, write):
        with self.lock:
            if self._queue is None:
                raise MemoryClosed(_('Memory closed'))
            self._queue.put(write)

    def _read(self, query, args=()):
        with self.lock:
            if self.db is None:
                raise MemoryClosed(_('Memory closed'))
            cursor = self.db.execute(query, args)
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]

    @property
    def is_open(self):
        return self.db is not None

    def snapshot(self):
        with self.lock:
            return {'state': self.state, 'robot': self.robot, 'message': self.message}

    # Events

    def record(self, kind, subject=None, data=None, source='robot'):
        """Remember an event; returns at once, the write is done by the worker."""
        if kind not in EVENT_TYPES:
            raise ValueError(_('Unknown event type'))
        if source not in EVENT_SOURCES:
            raise ValueError(_('Unknown source'))
        row = (iso(self.clock()), kind, _subject(subject), _json(data), source, EVENT_TYPES[kind])
        def write(db):
            db.execute('BEGIN')
            self._note_activity(db, row[0])
            cursor = db.execute('INSERT INTO evenements (a, type, sujet, donnees, source, importance) VALUES (?, ?, ?, ?, ?, ?)', row)
            db.execute('COMMIT')
            if kind == 'objectif_termine':
                self._refresh_outcomes(db, (cursor.lastrowid, row[0], row[3]))
        self._submit(write)

    def _refresh_outcomes(self, db, inserted=None):
        """Publish a new window after commit. Readers never acquire the DB lock."""
        if db is not self.db or self._queue is None:
            return
        try:
            if inserted is None or self.recent_outcomes is None:
                rows = self.events(limit=OUTCOME_WINDOW, kind='objectif_termine')
                if self.curiosity_limit:
                    # Keep the latest paid decisions even when unrelated reactions fill the window.
                    paid = db.execute("SELECT id, a, donnees FROM evenements WHERE type='objectif_termine' "
                                      "AND json_extract(donnees, '$.curiosity.curious') = 1 "
                                      "ORDER BY a DESC, id DESC LIMIT ?", (self.curiosity_limit,))
                    self._curiosity_charges = tuple({'id': key, 'a': at, 'donnees': json.loads(payload)}
                                                    for key, at, payload in paid)
            else:
                ident, at, payload = inserted
                rows = [{'id': ident, 'a': at, 'donnees': json.loads(payload)}, *self.recent_outcomes]
                if self.curiosity_limit and (rows[0]['donnees'].get('curiosity') or {}).get('curious'):
                    self._curiosity_charges = (rows[0], *self._curiosity_charges)[:self.curiosity_limit]
                rows.sort(key=lambda row: (row['a'], row['id']), reverse=True)
            self.recent_outcomes = tuple(rows[:OUTCOME_WINDOW])
        except Exception:
            # This optional projection must never fail a write or opening.
            self.recent_outcomes = None

    def curiosity_history(self):
        rows = self.recent_outcomes
        if rows is None:
            return None
        ids = {row['id'] for row in rows}
        return rows + tuple(dict(row, budget_only=True) for row in self._curiosity_charges if row['id'] not in ids)

    def events(self, limit=20, kind=None, since=None, subject=None):
        """The latest events, newest first."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError(_('Invalid limit'))
        where, args = self._event_filter(kind, since, subject)
        rows = self._read('SELECT id, a, type, sujet, donnees, source, importance FROM evenements'
                          + where + ' ORDER BY a DESC, id DESC LIMIT ?', args + [limit])
        for row in rows:
            row['donnees'] = json.loads(row['donnees'])
        return rows

    def count(self, kind=None, since=None, subject=None):
        where, args = self._event_filter(kind, since, subject)
        return self._read('SELECT COUNT(*) AS n FROM evenements' + where, args)[0]['n']

    @staticmethod
    def _event_filter(kind, since, subject):
        clauses, args = [], []
        if kind is not None:
            clauses.append('type = ?')
            args.append(kind)
        if since is not None:
            clauses.append('a >= ?')
            args.append(iso(since))
        if subject is not None:
            clauses.append('sujet = ?')
            args.append(subject)
        return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), args

    # Facts

    def people(self):
        """The person subjects that the memory holds, in label order."""
        rows = self._read(' UNION '.join('SELECT DISTINCT sujet FROM ' + table + ' WHERE substr(sujet, 1, ?) = ?'
                                         for table in ('evenements', 'faits', 'jalons')) +
                          ' UNION SELECT DISTINCT owner AS sujet FROM modeles_mains'
                          ' UNION SELECT owner AS sujet FROM vocabulaire_couleurs ORDER BY sujet',
                          (len(PERSON_PREFIX), PERSON_PREFIX) * 3)
        return [row['sujet'] for row in rows]

    def set_fact(self, subject, predicate, value, nature, source, confidence, evidence=(), expires=None, *,
                 once=False, view_generation=None):
        """Create or update the fact (subject, predicate). An interpretation never replaces
        an observation or a deduction."""
        subject = _subject(subject)
        if subject is None or not isinstance(predicate, str) or not 0 < len(predicate) <= MAX_SUBJECT:
            raise ValueError(_('Invalid fact'))
        if nature not in FACT_NATURES or source not in FACT_SOURCES:
            raise ValueError(_('Unknown nature or source'))
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            raise ValueError(_('Invalid confidence'))
        if source == 'assistant' and nature != 'interpretation':
            raise ValueError(_('Anything from the assistant is an interpretation'))
        evidence = [int(i) for i in evidence]
        now = iso(self.clock())
        row = (subject, predicate, _json(value), nature, source, float(confidence), now, now, _json(evidence),
               iso(expires) if expires is not None else None)

        def write(db):
            if view_generation is not None and view_generation != (self._opening, self._view_generation):
                return
            if view_generation is not None and any(
                    not db.execute('SELECT 1 FROM evenements WHERE id = ?', (ident,)).fetchone()
                    for ident in evidence):
                return
            existing = db.execute('SELECT nature FROM faits WHERE sujet = ? AND predicat = ?',
                                  (subject, predicate)).fetchone()
            if existing and once:
                return
            if existing and nature == 'interpretation' and existing[0] != 'interpretation':
                return
            db.execute(
                'INSERT INTO faits (sujet, predicat, valeur, nature, source, confiance, cree_a, confirme_a, preuves,'
                ' expire_a) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (sujet, predicat) DO UPDATE SET'
                ' valeur = excluded.valeur, nature = excluded.nature, source = excluded.source,'
                ' confiance = excluded.confiance, confirme_a = excluded.confirme_a, preuves = excluded.preuves,'
                ' expire_a = excluded.expire_a', row)
        self._submit(write)

    def facts(self, subject):
        rows = self._read('SELECT sujet, predicat, valeur, nature, source, confiance, cree_a, confirme_a, preuves,'
                          ' expire_a FROM faits WHERE sujet = ? ORDER BY predicat', (subject,))
        for row in rows:
            row['valeur'], row['preuves'] = json.loads(row['valeur']), json.loads(row['preuves'])
        return rows

    def episodic(self, *, wait=True):
        """Lazy internal views over at most 100 events; callers mask before display.

        Cache validity includes the robot, remaining evidence and civil UTC day.
        Only completed UTC days are persisted once per subject/day. Today's
        interpretation stays transient, never fed back as event evidence.
        """
        from .episodes import as_fact, daily_reflection, segment_episodes
        from datetime import datetime, timezone
        import copy

        if wait:
            self.flush()
        # A writer may erase or change robots between two independent reads.
        with self.lock:
            generation = (self._opening, self._view_generation)
            now = self.clock()
            rows = self.events(limit=100)
            total = self.count()
            robot = self.robot
        day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
        key = (robot, generation, day, total, tuple((e['id'], e['a']) for e in rows))
        cached = self._episodes_cache
        if cached is None or cached[0] != key:
            views = segment_episodes(rows, now=now, total_count=total)
            self._episodes_cache = (key, views)
        else:
            views = cached[1]
        # Partition by the recorded subject: never infer a person from proximity.
        groups = {}
        existing = {(r['sujet'], r['predicat']) for r in self._read(
            "SELECT sujet, predicat FROM faits WHERE predicat LIKE 'reflexion:%'")}
        for row in rows:
            subject = row['sujet'] if is_person(row['sujet']) else 'episodes'
            groups.setdefault((subject, row['a'][:10]), []).append(row)
        transient = []
        for (subject, evidence_day), evidence in groups.items():
            predicate = 'reflexion:' + evidence_day
            if evidence_day > day or (evidence_day < day and (subject, predicate) in existing):
                continue
            reflection = daily_reflection(evidence, now=now, day=evidence_day, complete=(total == len(rows)))
            if reflection['sources']:
                if evidence_day == day:
                    reflection.update(subject=subject, date=max(e['a'] for e in evidence), transient=True)
                    transient.append(reflection)
                else:
                    self.set_fact(predicate=predicate, once=True, view_generation=generation,
                                  **as_fact(reflection, subject=subject))
        if wait:
            self.flush()
        if generation != (self._opening, self._view_generation):
            return {'episodes': [], 'reflections': []}
        facts = self._read("SELECT sujet, predicat, valeur, nature, source, confiance, confirme_a, preuves "
                           "FROM faits WHERE predicat LIKE 'reflexion:%' AND nature = 'interpretation' "
                           "ORDER BY predicat DESC, confirme_a DESC, id DESC LIMIT 100")
        reflection_key = (key, tuple((f['sujet'], f['predicat'], f['valeur'], f['preuves'], f['confirme_a'])
                                     for f in facts))
        reflection_cached = self._reflection_cache
        if generation != (self._opening, self._view_generation):
            return {'episodes': [], 'reflections': []}
        if reflection_cached and reflection_cached[0] == reflection_key:
            return {'episodes': copy.deepcopy(views),
                    'reflections': copy.deepcopy(reflection_cached[1])}
        reflections = transient
        for fact in facts:
            value = json.loads(fact['valeur'])
            sources = json.loads(fact['preuves'])
            if not isinstance(value, dict) or value.get('view_version') != 1 or not sources or len(sources) > 100:
                continue
            # Reconstruct only from retained original evidence, not from fact prose.
            marks = ','.join('?' for _unused in sources)
            evidence = self._read('SELECT id, a, type, sujet, donnees, source FROM evenements '
                                  'WHERE id IN (' + marks + ')', sources)
            if len(evidence) != len(sources):
                continue
            for row in evidence:
                row['donnees'] = json.loads(row['donnees'])
            reflection = daily_reflection(evidence, now=now, day=value['day'],
                                          complete=value.get('complete', False))
            reflection.update(subject=fact['sujet'], date=fact['confirme_a'],
                              confidence=fact['confiance'], source=fact['source'])
            reflections.append(reflection)
        self._reflection_cache = (reflection_key, copy.deepcopy(reflections))
        if generation != (self._opening, self._view_generation):
            return {'episodes': [], 'reflections': []}
        return {'episodes': copy.deepcopy(views), 'reflections': reflections}

    def save_voice(self, personality, vocabulary, enabled=True):
        """Versioned voice facts; names belong to their person and follow erasure.

        One word per fact avoids the normal fact size cap without weakening it.
        The transaction replaces vocabulary and identity together.
        """
        from dataclasses import asdict
        from .parole import Vocabulary
        from .vocalises import Personality
        personality = Personality(**personality)
        vocabulary = Vocabulary.from_dict(vocabulary)
        if type(enabled) is not bool:
            raise ValueError(_('Invalid voice setting.'))
        now = iso(self.clock())
        values = [('voix', 'identite_vocale', {'version': 1, 'personality': asdict(personality),
                                             'enabled': enabled})]
        for index, word in enumerate(vocabulary.words):
            subject = word.person_id if word.category == 'name' and is_person(word.person_id) else 'voix'
            value = asdict(word)
            if word.category == 'name':
                if not is_person(subject):
                    raise ValueError(_('Invalid name subject.'))
                # Names live only in subjects, which the read-only server masks.
                value = {'exposures': word.exposures, 'first_use': word.first_use,
                         'last_use': word.last_use, 'repetitions': int(word.repeated)}
            values.append((subject, f'vocabulaire_vocal:{index:05d}', value))

        def word_key(subject, value):
            word = self._voice_word(subject, value)
            return word['category'], word['person_id'], word['text']

        def write(db):
            db.execute('BEGIN')
            # Match words by identity and text, not their changing list index.
            # Exposures and settings must not make old learning survive erasure.
            previous = {}
            for row in db.execute("SELECT sujet, predicat, valeur, cree_a FROM faits WHERE "
                                  "predicat LIKE 'vocabulaire_vocal:%' OR "
                                  "(sujet = 'voix' AND predicat = 'identite_vocale')"):
                try:
                    value = json.loads(row[2])
                except (ValueError, TypeError):
                    continue
                if row[1] == 'identite_vocale':
                    if isinstance(value, dict) and 'version' in value and value['version'] != 1:
                        raise ValueError(_('Unknown voice version: memory kept.'))
                    key = ('identity',)
                else:
                    try:
                        key = word_key(row[0], value)
                    except (ValueError, TypeError, KeyError):
                        continue
                previous[key] = row[3]
            rows = []
            for subject, predicate, value in values:
                key = ('identity',) if predicate == 'identite_vocale' else word_key(subject, value)
                rows.append((subject, predicate, _json(value), 'observation', 'cozmonaute',
                             1., previous.get(key, now), now, '[]'))
            db.execute("DELETE FROM faits WHERE predicat LIKE 'vocabulaire_vocal:%' OR "
                       "(sujet = 'voix' AND predicat = 'identite_vocale')")
            db.executemany('INSERT INTO faits (sujet, predicat, valeur, nature, source, confiance, cree_a,'
                           ' confirme_a, preuves) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', rows)
            db.execute('COMMIT')
        self._submit(write)

    @staticmethod
    def _voice_word(subject, value):
        from .parole import Vocabulary
        if not isinstance(value, dict):
            raise ValueError(_('Invalid stored word.'))
        if is_person(subject):
            # Also read older name facts, without trusting their duplicated name.
            value = {'text': subject[len(PERSON_PREFIX):], 'category': 'name', 'person_id': subject,
                     'exposures': value['exposures'], 'first_use': value['first_use'],
                     'last_use': value['last_use'],
                     'repeated': bool(value['repetitions']) if 'repetitions' in value else value['repeated']}
        return Vocabulary.from_dict({'version': 1, 'words': [value]}).to_dict()['words'][0]

    def load_voice(self):
        from .parole import Vocabulary
        from .vocalises import Personality
        rows = self._read("SELECT sujet, predicat, valeur FROM faits WHERE predicat LIKE 'vocabulaire_vocal:%' "
                          "OR (sujet = 'voix' AND predicat = 'identite_vocale') ORDER BY predicat")
        identity = next((json.loads(row['valeur']) for row in rows if row['predicat'] == 'identite_vocale'), None)
        if identity is None:
            return None
        if (not isinstance(identity, dict) or type(identity.get('version')) is not int
                or identity['version'] != 1 or type(identity.get('enabled')) is not bool):
            raise ValueError(_('Unknown voice version.'))
        Personality(**identity['personality'])
        vocabulary = Vocabulary.from_dict({'version': 1, 'words': [self._voice_word(row['sujet'], json.loads(row['valeur'])) for row in rows
                                            if row['predicat'].startswith('vocabulaire_vocal:')]})
        return {**identity, 'vocabulary': vocabulary.to_dict()}

    def save_motor_learning(self, state):
        """Atomically store bounded raw evidence in existing facts (schema unchanged).

        Chunks obey the usual fact size limit. They are replaced together, so a
        restart never replays a mixture of two versions of the learned model.
        """
        payload = _json(state, limit=262144)
        chunks = [payload[i:i + 700] for i in range(0, len(payload), 700)]
        now = iso(self.clock())
        rows = [('corps', f'apprentissage:{i:04d}', _json(chunk), 'observation',
                 'cozmonaute', 1., now, now, '[]') for i, chunk in enumerate(chunks)]

        def write(db):
            db.execute('BEGIN')
            db.execute("DELETE FROM faits WHERE sujet = 'corps' AND predicat LIKE 'apprentissage:%'")
            db.executemany('INSERT INTO faits (sujet, predicat, valeur, nature, source, confiance, cree_a,'
                           ' confirme_a, preuves) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', rows)
            db.execute('COMMIT')
        self._submit(write)

    def load_motor_learning(self):
        chunks = [row['valeur'] for row in self.facts('corps')
                  if row['predicat'].startswith('apprentissage:')]
        return json.loads(''.join(chunks)) if chunks else None

    def save_hand_template(self, kind, label, owner, action, landmarks, *, consent=False):
        """Store validated landmark coordinates only, never camera or face data."""
        if consent is not True:
            raise ValueError(_('Your explicit consent is required for this learning.'))
        from .gestes_mains import GestureClassifier
        from .signes import SignClassifier
        factories = {'gesture': GestureClassifier, 'sign': SignClassifier}
        if kind not in factories or not isinstance(label, str) or not 0 < len(label) <= 60:
            raise ValueError(_('Invalid hand model.'))
        owner = _subject(owner)
        if not is_person(owner) or not isinstance(action, str) or len(action) > 60:
            raise ValueError(_('Invalid person or action.'))
        model = factories[kind].from_dict(landmarks)
        data = model.to_dict()
        if set(data['templates']) != {label}:
            raise ValueError(_('Exactly one model is expected.'))
        payload = _json(data, limit=1048576)
        row = (kind, label, owner, iso(self.clock()), action, payload)
        self._submit(lambda db: db.execute('INSERT OR REPLACE INTO modeles_mains VALUES (?, ?, ?, ?, ?, ?)', row))

    def hand_templates(self, owner=None):
        rows = self._read('SELECT * FROM modeles_mains' + (' WHERE owner = ?' if owner else '') +
                          ' ORDER BY owner, kind, label', (owner,) if owner else ())
        for row in rows:
            row['landmarks'] = json.loads(row['landmarks'])
        return rows

    def delete_hand_template(self, kind, label, owner):
        def write(db):
            db.execute('DELETE FROM modeles_mains WHERE kind = ? AND label = ? AND owner = ?', (kind, label, owner))
            self._compact_learning(db)
        self._submit(write)

    def _compact_learning(self, db):
        db.execute('VACUUM')
        if self.path is not None:
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')

    def save_colour_vocabulary(self, owner, data, *, consent=False, compact=False):
        if consent is not True:
            raise ValueError(_('Your explicit consent is required for this learning.'))
        from .couleurs import ColourVocabulary
        owner = _subject(owner)
        if not is_person(owner):
            raise ValueError(_('Invalid person.'))
        vocabulary = ColourVocabulary.from_dict(data)
        payload = _json(vocabulary.to_dict(), limit=262144)
        row = (owner, iso(self.clock()), payload)
        def write(db):
            if vocabulary.names:
                db.execute('INSERT INTO vocabulaire_couleurs VALUES (?, ?, ?) '
                           'ON CONFLICT(owner) DO UPDATE SET statistiques = excluded.statistiques', row)
            else:
                db.execute('DELETE FROM vocabulaire_couleurs WHERE owner = ?', (owner,))
            if compact:
                self._compact_learning(db)
        self._submit(write)

    def colour_vocabularies(self):
        rows = self._read('SELECT * FROM vocabulaire_couleurs ORDER BY owner')
        for row in rows:
            row['statistiques'] = json.loads(row['statistiques'])
        return rows

    # Companion learning (goal bandit and curiosity)

    def save_companion_learning(self, entries, prefixes=LEARNING_PREFIXES):
        """Replace the learned companion state, {predicate: (value, confidence)}, in one transaction.

        Only the predicates under `prefixes` are replaced: a part that is disabled keeps what it stored.

        Facts of nature `deduction` and source `cozmonaute` (computed from recorded outcomes, never observed).
        Only a changed entry is rewritten, so one that nobody revisits keeps its date and expires by itself."""
        if len(entries) > MAX_LEARNING_FACTS:
            raise ValueError(_('Data too large'))
        rows = {}
        for predicate, (value, confidence) in entries.items():
            if (not isinstance(predicate, str) or not predicate.startswith(LEARNING_PREFIXES)
                    or not 0 < len(predicate) <= MAX_SUBJECT or type(confidence) not in (int, float)
                    or not 0 <= confidence <= 1):
                raise ValueError(_('Invalid fact'))
            rows[predicate] = (_json(value), float(confidence))
        now = self.clock()

        def write(db):
            db.execute('BEGIN')
            stored = {row[0]: row[1:] for row in db.execute(
                'SELECT predicat, valeur, confiance FROM faits WHERE sujet = ?', (LEARNING_SUBJECT,))}
            for predicate in stored.keys() - rows.keys():
                if not predicate.startswith(tuple(prefixes)):
                    continue
                db.execute('DELETE FROM faits WHERE sujet = ? AND predicat = ?', (LEARNING_SUBJECT, predicate))
            for predicate, (value, confidence) in rows.items():
                if stored.get(predicate) == (value, confidence):
                    continue
                db.execute(
                    'INSERT INTO faits (sujet, predicat, valeur, nature, source, confiance, cree_a, confirme_a,'
                    " preuves, expire_a) VALUES (?, ?, ?, 'deduction', 'cozmonaute', ?, ?, ?, '[]', ?)"
                    ' ON CONFLICT (sujet, predicat) DO UPDATE SET valeur = excluded.valeur, nature = excluded.nature,'
                    ' source = excluded.source, confiance = excluded.confiance, confirme_a = excluded.confirme_a,'
                    ' expire_a = excluded.expire_a',
                    (LEARNING_SUBJECT, predicate, value, confidence, iso(now), iso(now),
                     iso(now + LEARNING_TTL_DAYS * 86400)))
            db.execute('COMMIT')
        self._submit(write)

    def load_companion_learning(self):
        """{predicate: (value, confidence)} of the fresh learned companion state, or None when it cannot be trusted.

        Expired entries are skipped. Anything but a deduction of Cozmonaute (other nature or source, dated in the future, unreadable)
        makes the whole state untrusted: the caller starts from nothing, as without this memory."""
        now = self.clock()
        try:
            rows = self._read('SELECT predicat, valeur, nature, source, confiance, confirme_a, expire_a FROM faits'
                              ' WHERE sujet = ?', (LEARNING_SUBJECT,))
            found = {}
            for row in rows:
                confirmed, expires = from_iso(row['confirme_a']), from_iso(row['expire_a'])
                if (not row['predicat'].startswith(LEARNING_PREFIXES) or row['nature'] != 'deduction'
                        or row['source'] != 'cozmonaute' or confirmed is None or expires is None
                        or confirmed > now + 60 or expires > now + (LEARNING_TTL_DAYS + 1) * 86400
                        or not 0 <= row['confiance'] <= 1):
                    return None
                if expires < now:
                    continue            # stale: forgotten on its own
                found[row['predicat']] = (json.loads(row['valeur']), row['confiance'])
            return found
        except (ValueError, TypeError):
            return None

    # Character states

    def save_states(self, states, details=None):
        """states: {name: (value, age_seconds)}; replaces saved character states together."""
        rows = []
        for name, (value, age) in states.items():
            if not isinstance(name, str) or not 0 < len(name) <= MAX_SUBJECT:
                raise ValueError(_('Invalid state name'))
            if not -1 <= float(value) <= 1 or not float(age) >= 0:
                raise ValueError(_('Invalid state value'))
            rows.append((name, float(value), float(age)))
        details = {name: _json(value, limit=262144) for name, value in (details or {}).items()}
        if set(details) - {row[0] for row in rows}:
            raise ValueError(_('Details without a state'))
        now = iso(self.clock())

        def write(db):
            db.execute('BEGIN')
            self._note_activity(db, now)
            db.execute("DELETE FROM etats WHERE nom != 'jalons_effaces'")
            db.executemany('INSERT OR REPLACE INTO etats (nom, valeur, age, enregistre_a, donnees) VALUES (?, ?, ?, ?, ?)',
                           [row + (now, details.get(row[0])) for row in rows])
            db.execute('COMMIT')
        self._submit(write)

    def load_states(self):
        """{name: (value, age_seconds, saved_at_text)}"""
        return {row['nom']: (row['valeur'], row['age'], row['enregistre_a'])
                for row in self._read('SELECT nom, valeur, age, enregistre_a FROM etats')}

    def state_details(self, name):
        """Full needs histories and decision budgets, saved atomically with numeric states."""
        rows = self._read('SELECT donnees FROM etats WHERE nom = ?', (name,))
        return json.loads(rows[0]['donnees']) if rows and rows[0]['donnees'] else None

    # Life and milestones

    def life(self):
        rows = self._read('SELECT ' + ', '.join(LIFE_FIELDS) + ' FROM vie WHERE id = 1')
        return rows[0] if rows else None

    def set_life(self, **fields):
        if not fields or set(fields) - set(LIFE_FIELDS):
            raise ValueError(_('Unknown life field'))
        for name, value in fields.items():
            if name in ('vacances_cumul_s', 'activite_vacances_cumul_s'):
                if type(value) not in (int, float) or not 0 <= value < float('inf'):
                    raise ValueError(_('Invalid holiday duration'))
                continue
            if value is not None and (not isinstance(value, str) or len(value) > MAX_SUBJECT):
                raise ValueError(_('Invalid life value'))
        names = sorted(fields)

        def write(db):
            db.execute('INSERT OR IGNORE INTO vie (id) VALUES (1)')
            db.execute('UPDATE vie SET ' + ', '.join(name + ' = ?' for name in names) + ' WHERE id = 1',
                       [fields[name] for name in names])
        self._submit(write)

    @property
    def is_newborn(self):
        """No life recorded yet: the robot has not been born in this memory."""
        life = self.life()
        return life is None or not life['naissance_a']

    def add_milestone(self, kind, text, subject=None, at=None):
        if kind not in MILESTONE_TYPES or not isinstance(text, str) or not 0 < len(text) <= MAX_TEXT:
            raise ValueError(_('Invalid milestone'))
        row = (iso(self.clock()) if at is None else iso(from_iso(at)), kind, _subject(subject), text)
        def write(db):
            db.execute('BEGIN')
            self._note_activity(db, row[0])
            db.execute('INSERT INTO jalons (a, type, sujet, texte) VALUES (?, ?, ?, ?)', row)
            db.execute('COMMIT')
        self._submit(write)

    def milestones(self):
        return self._read('SELECT a, type, sujet, texte FROM jalons ORDER BY a, id')

    # Forgetting and erasing

    def forget(self):
        """Apply the retention rules now (also done when the memory opens)."""
        now = self.clock()
        def write(db):
            # Also invalidate snapshots read while this asynchronous operation
            # was queued but its transaction had not run yet.
            self._view_generation += 1
            self._episodes_cache = self._reflection_cache = None
            self._forget(db, now)
            self._refresh_outcomes(db)
        with self.lock:
            self._view_generation += 1
            self._episodes_cache = self._reflection_cache = None
            self._submit(write)

    def _forget_locked(self, now):
        self._forget(self.db, now)

    @staticmethod
    def _invalidate_views(db):
        # Delete session-owned reflections entirely if any source disappeared.
        # Other view producers retain their existing affected_view_facts contract.
        for ident, value, evidence in db.execute("SELECT id, valeur, preuves FROM faits "
                                                "WHERE predicat LIKE 'reflexion:%'").fetchall():
            parsed = json.loads(value)
            if not isinstance(parsed, dict) or parsed.get('view_version') != 1:
                continue
            if any(not db.execute('SELECT 1 FROM evenements WHERE id = ?', (i,)).fetchone()
                   for i in json.loads(evidence)):
                db.execute('DELETE FROM faits WHERE id = ?', (ident,))

    @staticmethod
    def _forget(db, now):
        db.execute('BEGIN')
        db.execute('DELETE FROM evenements WHERE (importance < ? AND a < ?) OR a < ?',
                   (IMPORTANT, iso(now - RETENTION_DAYS * 86400), iso(now - IMPORTANT_RETENTION_DAYS * 86400)))
        db.execute('DELETE FROM evenements WHERE id IN (SELECT id FROM evenements ORDER BY importance ASC, a ASC'
                   ' LIMIT max(0, (SELECT COUNT(*) FROM evenements) - ?))', (MAX_EVENTS,))
        db.execute('DELETE FROM faits WHERE expire_a IS NOT NULL AND expire_a < ?', (iso(now),))
        Memoire._invalidate_views(db)
        for fact_id, evidence in db.execute("SELECT id, preuves FROM faits WHERE nature = 'deduction'").fetchall():
            ids = json.loads(evidence)
            if ids:
                kept = [i for i in ids if db.execute('SELECT 1 FROM evenements WHERE id = ?', (i,)).fetchone()]
                if not kept:
                    db.execute('DELETE FROM faits WHERE id = ?', (fact_id,))
                elif kept != ids:
                    db.execute('UPDATE faits SET preuves = ? WHERE id = ?', (json.dumps(kept), fact_id))
        db.execute('COMMIT')

    def erase(self, scope, subject=None, before=None, timeout=10, wait=True):
        """Erase everything, one person, every person, or what is older than `before`; waits until done unless
        `wait` is false. Erasing everything makes the next connection a birth."""
        if scope not in ERASE_SCOPES:
            raise ValueError(_('Unknown scope'))
        if scope == 'personne':
            subject = _subject(subject)
            if subject is None:
                raise ValueError(_('Missing person'))
        if scope == 'avant' and type(before) not in (int, float):
            raise ValueError(_('Missing date'))
        done = threading.Event()
        erased_at = iso(self.clock())

        def write(db):
            try:
                self._view_generation += 1
                self._episodes_cache = self._reflection_cache = None
                db.execute('BEGIN')
                if scope == 'tout':
                    for table in _TABLES:
                        db.execute('DELETE FROM ' + table)
                    db.execute('INSERT INTO vie (id, oubli_avant) VALUES (1, ?)', (erased_at,))
                elif scope == 'personne':
                    for table in ('modeles_mains', 'vocabulaire_couleurs'):
                        db.execute('DELETE FROM ' + table + ' WHERE owner = ?', (subject,))
                    for table in ('evenements', 'faits', 'jalons'):
                        db.execute('DELETE FROM ' + table + ' WHERE sujet = ?', (subject,))
                elif scope == 'personnes':
                    for table in ('modeles_mains', 'vocabulaire_couleurs'):
                        db.execute('DELETE FROM ' + table)
                    for table in ('evenements', 'faits', 'jalons'):
                        db.execute('DELETE FROM ' + table + " WHERE substr(sujet, 1, ?) = ?",
                                   (len(PERSON_PREFIX), PERSON_PREFIX))
                else:
                    limit = iso(before)
                    for table in ('modeles_mains', 'vocabulaire_couleurs'):
                        db.execute('DELETE FROM ' + table + ' WHERE created_at < ?', (limit,))
                    db.execute('INSERT OR IGNORE INTO vie (id) VALUES (1)')
                    db.execute('UPDATE vie SET oubli_avant = max(coalesce(oubli_avant, ?), ?) WHERE id = 1',
                               (limit, limit))
                    db.execute('DELETE FROM evenements WHERE a < ?', (limit,))
                    db.execute("DELETE FROM faits WHERE cree_a < ? AND NOT "
                               "(sujet = 'voix' AND predicat = 'identite_vocale')", (limit,))
                    erased = [(row[0], row[1]) for row in db.execute(
                        'SELECT type, sujet FROM jalons WHERE a < ?', (limit,))]
                    db.execute('DELETE FROM jalons WHERE a < ?', (limit,))
                    previous = db.execute("SELECT donnees FROM etats WHERE nom = 'jalons_effaces'").fetchone()
                    metadata = json.loads(previous[0]) if previous else {}
                    signatures = {tuple(item) for item in metadata.get('signatures', [])}
                    signatures.update(erased)
                    metadata = {'before': max(before, metadata.get('before', before)),
                                'signatures': list(signatures)}
                    db.execute('INSERT OR REPLACE INTO etats VALUES (?, ?, ?, ?, ?)',
                               ('jalons_effaces', 0, 0, iso(self.clock()), _json(metadata, limit=262144)))
                self._invalidate_views(db)
                db.execute('COMMIT')
                self._refresh_outcomes(db)
                db.execute('VACUUM')
                if self.path is not None:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            finally:
                done.set()
        with self.lock:
            self._view_generation += 1
            self._episodes_cache = self._reflection_cache = None
            self._submit(write)
        if wait and not done.wait(timeout):
            raise TimeoutError(_('Erasure took too long'))


class MemoryClosed(RuntimeError):
    pass


class UnsupportedMemory(Exception):
    pass


class MigrationError(RuntimeError):
    """A known memory could not be upgraded; leave it in place and retry later."""
