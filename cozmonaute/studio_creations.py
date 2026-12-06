"""Local assistant programs. Display names never become filesystem paths."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import uuid

from .programs import MAX_DOCUMENT_BYTES, parse_assistant_program

MAX_CREATIONS = 100
ID_RE = re.compile(r'[a-f0-9]{32}')


class StudioCreationStore:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()

    def _path(self, ident):
        if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
            raise ValueError('Création inconnue.')
        path = self.root / (ident + '.json')
        if path.is_symlink():
            raise ValueError('Fichier de création invalide.')
        return path

    def get(self, ident):
        with self.lock:
            path = self._path(ident)
            try:
                with path.open('rb') as stream:
                    raw = stream.read(MAX_DOCUMENT_BYTES + 1)
            except FileNotFoundError as exc:
                raise ValueError('Création introuvable. Actualise la liste.') from exc
            return parse_assistant_program(raw)[0]

    def list(self):
        """Valid creations only: one damaged or foreign file never hides the others."""
        with self.lock:
            paths = sorted((path for path in self.root.glob('*.json') if ID_RE.fullmatch(path.stem)),
                           key=lambda path: path.stat().st_mtime, reverse=True)[:MAX_CREATIONS * 2]
            result = []
            for path in paths:
                try:
                    document = self.get(path.stem)
                    _, plan = parse_assistant_program(json.dumps(document, ensure_ascii=False))
                    created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                except (ValueError, OSError):
                    continue
                result.append({'id': path.stem, 'name': document['name'], 'step_count': plan.max_steps,
                               'created_at': created})
            return sorted(result, key=lambda item: (item['created_at'], item['id']), reverse=True)

    def save(self, raw):
        document, _ = parse_assistant_program(raw)
        with self.lock:
            entries = self.list()
            if len(entries) >= MAX_CREATIONS:
                raise ValueError('100 créations au plus. Supprime une création avant d’en ajouter.')
            names = {item['name'].casefold() for item in entries}
            base = document['name'].strip()
            name, number = base, 2
            while name.casefold() in names:
                suffix = f' ({number})'
                name = base[:80 - len(suffix)] + suffix
                number += 1
            document['name'] = name
            raw = json.dumps(document, ensure_ascii=False, allow_nan=False).encode('utf-8')
            parse_assistant_program(raw)
            self.root.mkdir(parents=True, exist_ok=True)
            ident = uuid.uuid4().hex
            temp = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.root, prefix='.studio-', delete=False) as stream:
                    temp = stream.name
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, self._path(ident))
            finally:
                if temp and os.path.exists(temp):
                    os.unlink(temp)
            return next(item for item in self.list() if item['id'] == ident)

    def delete(self, ident):
        """Remove by id without reading the file, so a damaged entry can still be cleared."""
        with self.lock:
            if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
                raise ValueError('Création inconnue.')
            try:
                (self.root / (ident + '.json')).unlink()
            except FileNotFoundError as exc:
                raise ValueError('Création introuvable. Actualise la liste.') from exc
            return True
