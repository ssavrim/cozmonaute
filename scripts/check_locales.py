"""Check that every translatable server message has a translation in every language.

    python scripts/check_locales.py            # report, exit 1 on a problem
    python scripts/check_locales.py --list     # also list the messages found

Server messages are the literal first arguments of ``_()`` and ``N_()`` in ``cozmonaute/**/*.py``.
Packaged sequence labels are English source messages stored in JSON and translated at output.
The interface catalog (``locales/<code>/ui.json``) is checked by ``tests/integration/test_i18n_ui.py`` or the
interface tests, whichever extracts the strings of the web interface.
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'cozmonaute'
LOCALES = PACKAGE / 'locales'
PLACEHOLDER = re.compile(r'\{([a-zA-Z_][a-zA-Z0-9_]*)\}')


def server_messages():
    """{message: [file:line, ...]} for every literal message passed to _() or N_()."""
    found = {}
    for path in sorted(PACKAGE.rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('_', 'N_')
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                found.setdefault(node.args[0].value, []).append(f'{path.relative_to(ROOT)}:{node.lineno}')
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('_', 'N_')
                    and node.args and not isinstance(node.args[0], ast.Constant)):
                found.setdefault('<dynamic>', []).append(f'{path.relative_to(ROOT)}:{node.lineno}')
    for path in sorted((PACKAGE / 'resources/sequences').glob('*.json')):
        document = json.loads(path.read_text(encoding='utf-8'))
        entries = [document, *document.get('aliases', [])]
        for entry in entries:
            if isinstance(entry.get('label'), str):
                found.setdefault(entry['label'], []).append(f'{path.relative_to(ROOT)}:label')
    return found


def catalog(code):
    merged = {}
    for path in sorted((LOCALES / code).glob('*.json')):
        if path.name != 'ui.json':
            merged.update(json.loads(path.read_text(encoding='utf-8')))
    return merged


def main(argv):
    problems = []
    messages = server_messages()
    for place in messages.pop('<dynamic>', []):
        problems.append(f'{place}: _() or N_() needs a string literal, not an expression')
    codes = sorted(p.name for p in LOCALES.iterdir() if p.is_dir())
    for code in codes:
        translations = catalog(code)
        for message, places in sorted(messages.items()):
            if message not in translations:
                problems.append(f'[{code}] missing: {message!r} ({places[0]})')
            elif set(PLACEHOLDER.findall(message)) != set(PLACEHOLDER.findall(translations[message])):
                problems.append(f'[{code}] placeholders differ: {message!r}')
        for message in sorted(set(translations) - set(messages)):
            problems.append(f'[{code}] unused entry: {message!r}')
    if '--list' in argv:
        for message, places in sorted(messages.items()):
            print(f'{places[0]}\t{message}')
    print(f'{len(messages)} server messages, {len(codes)} language(s), {len(problems)} problem(s)')
    for line in problems:
        print(' ', line)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
