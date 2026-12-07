"""List Markdown lines that still look French (a review aid, not a gate).

    python scripts/check_english.py [FILE_OR_FOLDER ...]

A line counts when, outside code spans and code blocks, it holds French guillemets or two or more
common French function words. Quoted French interface labels in the user guide are fine.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRENCH_WORDS = re.compile(r"\b(le|la|les|des|du|une|un|est|sont|avec|pour|dans|qui|que|sur|par|ne|pas|ou|et|au|aux|ce|cette|il|elle)\b", re.I)


def french_lines(path):
    in_code = False
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if line.strip().startswith('```'):
            in_code = not in_code
            continue
        if in_code:
            continue
        text = re.sub(r'`[^`]*`', '', line)
        text = re.sub(r'\]\([^)]*\)', ']', text)
        if '«' in text or '»' in text or len(FRENCH_WORDS.findall(text)) >= 3:
            yield number, line.strip()[:110]


def main(argv):
    targets = [Path(a) for a in argv] or [ROOT / 'README.md', ROOT / 'DESIGN.md', ROOT / 'docs']
    total = 0
    for target in targets:
        for path in ([target] if target.is_file() else sorted(target.rglob('*.md'))):
            lines = list(french_lines(path))
            if lines:
                print(f'{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}: {len(lines)} line(s), first {lines[0]}')
                total += len(lines)
    print(f'{total} line(s) that look French')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
