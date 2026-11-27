"""Local memory of one robot: what happened, what Cozmo believes, its states and its life.

One SQLite file per robot serial number (docs/specs/memoire.md). Writes go through
one worker thread, so callers that hold the robot lock never wait on the disk;
reads are short and take the memory's own lock. Without a root directory the
memory lives in RAM only (tests, or a session that was not given a folder).
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import sqlite3
import threading
import time


SCHEMA_VERSION = 1
MAX_DATA_BYTES = 4096
MAX_SUBJECT = 100
MAX_TEXT = 500
RETENTION_DAYS = 30
IMPORTANT_RETENTION_DAYS = 365
IMPORTANT = .7
MAX_EVENTS = 50000

# Closed list of the events worth remembering, with their importance (0 to 1).
EVENT_TYPES = {
    'objet_deplace_hors_vue': .5, 'cube_retrouve': .4, 'cube_perdu': .5, 'jeu_fini': .6,
    'visage_vu': .3, 'personne_partie': .2, 'touche': .2, 'souleve': .3, 'retourne': .4,
    'retour_chargeur': .3, 'humeur': .2, 'naissance': 1., 'anniversaire': .9, 'stade': .9,
    'competence': .8, 'personne_connue': .8, 'retrouvailles': .7,
}
# How each event reads, for the interface and the assistant.
EVENT_LABELS = {
    'objet_deplace_hors_vue': 'cube déplacé hors de ma vue', 'cube_retrouve': 'cube retrouvé',
    'cube_perdu': 'cube introuvable', 'jeu_fini': 'partie terminée', 'visage_vu': 'visage vu',
    'personne_partie': 'personne partie', 'touche': 'touché', 'souleve': 'soulevé', 'retourne': 'retourné',
    'retour_chargeur': 'retour au chargeur', 'humeur': 'humeur', 'naissance': 'naissance',
    'anniversaire': 'anniversaire', 'stade': 'nouveau stade', 'competence': 'nouvelle compétence',
    'personne_connue': 'nouvelle personne connue', 'retrouvailles': 'retrouvailles',
}
EVENT_SOURCES = ('robot', 'interface')
PERSON_PREFIX = 'personne:'
FACT_NATURES = ('observation', 'deduction', 'interpretation')
FACT_SOURCES = ('robot', 'cozmonaute', 'personne', 'assistant')
MILESTONE_TYPES = ('naissance', 'premier_visage', 'premier_cube', 'anniversaire', 'stade', 'competence', 'personne')
LIFE_FIELDS = ('naissance_a', 'nom', 'stade', 'stade_depuis', 'vacances_depuis', 'heure_coucher')
ERASE_SCOPES = ('tout', 'personne', 'personnes', 'avant')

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
CREATE TABLE etats (nom TEXT PRIMARY KEY, valeur REAL NOT NULL, age REAL NOT NULL, enregistre_a TEXT NOT NULL);
CREATE TABLE vie (
    id INTEGER PRIMARY KEY CHECK (id = 1), naissance_a TEXT, nom TEXT, stade TEXT, stade_depuis TEXT,
    vacances_depuis TEXT, heure_coucher TEXT);
CREATE TABLE jalons (id INTEGER PRIMARY KEY, a TEXT NOT NULL, type TEXT NOT NULL, sujet TEXT, texte TEXT NOT NULL);
"""
_TABLES = ('evenements', 'faits', 'etats', 'vie', 'jalons')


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
        raise ValueError('Sujet invalide')
    return value


def person_subject(label):
    """The subject under which a person (a face label) is remembered."""
    if not isinstance(label, str) or not label.strip():
        raise ValueError('Personne invalide')
    return _subject(PERSON_PREFIX + label.strip())


def is_person(subject):
    return isinstance(subject, str) and subject.startswith(PERSON_PREFIX)


def _json(value, limit=MAX_DATA_BYTES):
    text = json.dumps(value if value is not None else {}, ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False)
    if len(text.encode()) > limit:
        raise ValueError('Données trop volumineuses')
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
        self._opening = 0

    # Opening and closing

    def open(self, serial):
        """Open (or create) the memory of the robot with this serial number.

        Returns a token that `close(token=...)` accepts, so a late caller only closes its own opening."""
        if type(serial) is not int or not 0 < serial < 2**32:
            raise ValueError('Numéro de série invalide')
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
                except (sqlite3.DatabaseError, UnsupportedMemory) as exc:
                    aside = path.with_name('{}.invalide-{}.sqlite'.format(robot, int(self.clock())))
                    for suffix in ('', '-wal', '-shm'):
                        source = Path(str(path) + suffix)
                        if source.exists():
                            source.replace(Path(str(aside) + suffix))
                    db = self._connect(path)
                    message = ('Mémoire illisible ({}) : mise de côté, Cozmo repart avec une mémoire vide.'
                               .format(type(exc).__name__))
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

    def close(self, wait=True, token=None):
        """Write what is pending, then close. Without wait, the worker closes on its own.
        With a token, close only if the memory is still the one that this token opened."""
        with self.lock:
            if token is not None and token != self._opening:
                return
            q, worker = self._queue, self._worker
            self._queue = self._worker = None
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
                    except sqlite3.Error as exc:
                        if db.in_transaction:
                            db.execute('ROLLBACK')
                        self.message = 'Écriture en mémoire impossible : {}'.format(exc)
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
                raise MemoryClosed('Mémoire fermée')
            self._queue.put(write)

    def _read(self, query, args=()):
        with self.lock:
            if self.db is None:
                raise MemoryClosed('Mémoire fermée')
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
            raise ValueError('Type d’événement inconnu')
        if source not in EVENT_SOURCES:
            raise ValueError('Source inconnue')
        row = (iso(self.clock()), kind, _subject(subject), _json(data), source, EVENT_TYPES[kind])
        self._submit(lambda db: db.execute(
            'INSERT INTO evenements (a, type, sujet, donnees, source, importance) VALUES (?, ?, ?, ?, ?, ?)', row))

    def events(self, limit=20, kind=None, since=None, subject=None):
        """The latest events, newest first."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Limite invalide')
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
                                         for table in ('evenements', 'faits', 'jalons')) + ' ORDER BY sujet',
                          (len(PERSON_PREFIX), PERSON_PREFIX) * 3)
        return [row['sujet'] for row in rows]

    def set_fact(self, subject, predicate, value, nature, source, confidence, evidence=(), expires=None):
        """Create or update the fact (subject, predicate). An interpretation never replaces
        an observation or a deduction."""
        subject = _subject(subject)
        if subject is None or not isinstance(predicate, str) or not 0 < len(predicate) <= MAX_SUBJECT:
            raise ValueError('Fait invalide')
        if nature not in FACT_NATURES or source not in FACT_SOURCES:
            raise ValueError('Nature ou source inconnue')
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            raise ValueError('Confiance invalide')
        if source == 'assistant' and nature != 'interpretation':
            raise ValueError('Ce qui vient de l’assistant est une interprétation')
        evidence = [int(i) for i in evidence]
        now = iso(self.clock())
        row = (subject, predicate, _json(value), nature, source, float(confidence), now, now, _json(evidence),
               iso(expires) if expires is not None else None)

        def write(db):
            existing = db.execute('SELECT nature FROM faits WHERE sujet = ? AND predicat = ?',
                                  (subject, predicate)).fetchone()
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

    # Character states

    def save_states(self, states):
        """states: {name: (value, age_seconds)}; replaces what was saved."""
        rows = []
        for name, (value, age) in states.items():
            if not isinstance(name, str) or not 0 < len(name) <= MAX_SUBJECT:
                raise ValueError('Nom d’état invalide')
            if not -1 <= float(value) <= 1 or not float(age) >= 0:
                raise ValueError('Valeur d’état invalide')
            rows.append((name, float(value), float(age)))
        now = iso(self.clock())

        def write(db):
            db.execute('BEGIN')
            db.execute('DELETE FROM etats')
            db.executemany('INSERT INTO etats (nom, valeur, age, enregistre_a) VALUES (?, ?, ?, ?)',
                           [row + (now,) for row in rows])
            db.execute('COMMIT')
        self._submit(write)

    def load_states(self):
        """{name: (value, age_seconds, saved_at_text)}"""
        return {row['nom']: (row['valeur'], row['age'], row['enregistre_a'])
                for row in self._read('SELECT nom, valeur, age, enregistre_a FROM etats')}

    # Life and milestones

    def life(self):
        rows = self._read('SELECT ' + ', '.join(LIFE_FIELDS) + ' FROM vie WHERE id = 1')
        return rows[0] if rows else None

    def set_life(self, **fields):
        if not fields or set(fields) - set(LIFE_FIELDS):
            raise ValueError('Champ de vie inconnu')
        for value in fields.values():
            if value is not None and (not isinstance(value, str) or len(value) > MAX_SUBJECT):
                raise ValueError('Valeur de vie invalide')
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

    def add_milestone(self, kind, text, subject=None):
        if kind not in MILESTONE_TYPES or not isinstance(text, str) or not 0 < len(text) <= MAX_TEXT:
            raise ValueError('Jalon invalide')
        row = (iso(self.clock()), kind, _subject(subject), text)
        self._submit(lambda db: db.execute('INSERT INTO jalons (a, type, sujet, texte) VALUES (?, ?, ?, ?)', row))

    def milestones(self):
        return self._read('SELECT a, type, sujet, texte FROM jalons ORDER BY a, id')

    # Forgetting and erasing

    def forget(self):
        """Apply the retention rules now (also done when the memory opens)."""
        now = self.clock()
        self._submit(lambda db: self._forget(db, now))

    def _forget_locked(self, now):
        self._forget(self.db, now)

    @staticmethod
    def _forget(db, now):
        db.execute('BEGIN')
        db.execute('DELETE FROM evenements WHERE (importance < ? AND a < ?) OR a < ?',
                   (IMPORTANT, iso(now - RETENTION_DAYS * 86400), iso(now - IMPORTANT_RETENTION_DAYS * 86400)))
        db.execute('DELETE FROM evenements WHERE id IN (SELECT id FROM evenements ORDER BY importance ASC, a ASC'
                   ' LIMIT max(0, (SELECT COUNT(*) FROM evenements) - ?))', (MAX_EVENTS,))
        db.execute('DELETE FROM faits WHERE expire_a IS NOT NULL AND expire_a < ?', (iso(now),))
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
            raise ValueError('Portée inconnue')
        if scope == 'personne':
            subject = _subject(subject)
            if subject is None:
                raise ValueError('Personne manquante')
        if scope == 'avant' and type(before) not in (int, float):
            raise ValueError('Date manquante')
        done = threading.Event()

        def write(db):
            try:
                db.execute('BEGIN')
                if scope == 'tout':
                    for table in _TABLES:
                        db.execute('DELETE FROM ' + table)
                elif scope == 'personne':
                    for table in ('evenements', 'faits', 'jalons'):
                        db.execute('DELETE FROM ' + table + ' WHERE sujet = ?', (subject,))
                elif scope == 'personnes':
                    for table in ('evenements', 'faits', 'jalons'):
                        db.execute('DELETE FROM ' + table + " WHERE substr(sujet, 1, ?) = ?",
                                   (len(PERSON_PREFIX), PERSON_PREFIX))
                else:
                    limit = iso(before)
                    db.execute('DELETE FROM evenements WHERE a < ?', (limit,))
                    db.execute('DELETE FROM faits WHERE cree_a < ?', (limit,))
                    db.execute('DELETE FROM jalons WHERE a < ?', (limit,))
                db.execute('COMMIT')
                db.execute('VACUUM')
                if self.path is not None:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            finally:
                done.set()
        self._submit(write)
        if wait and not done.wait(timeout):
            raise TimeoutError('Effacement trop long')


class MemoryClosed(RuntimeError):
    pass


class UnsupportedMemory(Exception):
    pass
