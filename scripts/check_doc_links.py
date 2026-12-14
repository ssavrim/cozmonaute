"""Check that every relative link and image of the Markdown files points to an existing file.

    python scripts/check_doc_links.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r'\]\(([^)#\s]+)(#[^)]*)?\)')


def slug(title):
    text = re.sub(r'[`*_]', '', title).strip().lower()
    return re.sub(' ', '-', re.sub(r'[^\w\- ]', '', text, flags=re.U))


def anchors(path):
    """Heading slugs and explicit ids of a Markdown file."""
    text = path.read_text(encoding='utf-8')
    found = {slug(m.group(2)) for m in re.finditer(r'^(#{1,6})\s+(.+?)\s*$', text, re.M)}
    found.update(re.findall(r'<a id="([^"]+)"', text))
    return found


def main():
    broken = []
    files = [*ROOT.glob('*.md'), *ROOT.glob('docs/**/*.md')]
    cache = {}
    for path in files:
        for match in LINK.finditer(path.read_text(encoding='utf-8')):
            target, fragment = match.group(1), (match.group(2) or '')[1:]
            if re.match(r'[a-z][a-z0-9+.-]*:', target):
                continue
            resolved = (path.parent / target).resolve() if target else path
            if not resolved.exists():
                broken.append(f'{path.relative_to(ROOT)}: {target}')
            elif fragment and resolved.suffix == '.md':
                if resolved not in cache:
                    cache[resolved] = anchors(resolved)
                if fragment not in cache[resolved]:
                    broken.append(f'{path.relative_to(ROOT)}: {target}#{fragment}')
    for line in broken:
        print(line)
    print(f'{len(files)} Markdown files, {len(broken)} broken link(s)')
    return 1 if broken else 0


if __name__ == '__main__':
    sys.exit(main())
