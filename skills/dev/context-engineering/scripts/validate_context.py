"""Check managed blocks only. Paths are relative to the project root."""
import argparse
from pathlib import Path
import re
from urllib.parse import unquote
from scan_project import files

def check(root, rel):
    doc = root / rel
    if rel.is_absolute() or '..' in rel.parts or doc.resolve() != doc or not doc.is_file():
        yield f'{rel}: invalid document path'
        return
    role = 'root' if rel == Path('AGENTS.md') else 'module'
    start, end = [f'<!-- context-engineering:{role}:{s} -->' for s in ('start','end')]
    active = done = False
    seen = set()
    for number, line in enumerate(doc.read_text(encoding='utf-8').splitlines(), 1):
        where = f'{rel}:{number}'
        if line.startswith('<!-- context-engineering:'):
            if line == start and not active and not done:
                active = True
            elif line == end and active:
                active, done = False, True
            else:
                yield f'{where}: unexpected marker'
            continue
        if not active:
            continue
        for url in re.findall(r'\]\(([^)\s]+)\)', line):
            if re.match(r'^[a-zA-Z][\w+.-]*:|^[/#]', url):
                continue
            path = (doc.parent / unquote(re.split('[?#]', url)[0])).resolve()
            if root not in (path, *path.parents) or not path.exists():
                yield f'{where}: missing or external target {url}'
            if (path, url.partition('#')[2]) in seen:
                yield f'{where}: repeated target {url}'
            seen.add((path, url.partition('#')[2]))
    if active:
        yield f'{rel}: missing closing marker'
    elif not done:
        print(f'{rel}: no managed block, skipped')
    else:
        print(f'{rel}: checked')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('docs', nargs='*', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    docs = args.docs or sorted(p for p in files(root) if p.name == 'AGENTS.md')
    if not docs:
        parser.error('No AGENTS.md found')
    errors = [error for doc in docs for error in check(root, doc)]
    for error in errors:
        print(error)
    raise SystemExit(int(bool(errors)))
