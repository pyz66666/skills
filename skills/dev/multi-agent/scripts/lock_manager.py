"""Local cooperative file leases. Expiration never grants a second writer."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import time
import unicodedata


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def resource(root, name):
    path = (root / name).resolve()
    if root not in path.parents or path.is_dir() or (root / name).is_symlink():
        raise ValueError(f"expected a file inside root: {name}")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError(f"unsupported file or hard link: {name}")
    # Conservative on case-sensitive volumes too.
    key = unicodedata.normalize("NFC", path.relative_to(root).as_posix()).casefold()
    return key, path


def version(path):
    if not path.exists():
        return None
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(131072), b''):
            h.update(chunk)
    return h.hexdigest()


def run(a):
    root = a.root.resolve(strict=True)
    if not root.is_dir() or not 1 <= a.ttl <= 86400:
        raise ValueError("invalid root or ttl (1..86400 seconds)")
    store = Path.home() / '.local' / 'state' / 'codex-multi-agent'
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = store / (digest(str(root)) + '.sqlite3')
    with sqlite3.connect(db, timeout=5) as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('CREATE TABLE IF NOT EXISTS leases (id TEXT PRIMARY KEY, agent TEXT, '
                     'task TEXT, started INTEGER, expires INTEGER, files TEXT)')
        now = int(time.time())
        rows = {}
        for ident, agent, task, start, end, files in conn.execute('SELECT * FROM leases'):
            rows[ident] = dict(id=ident, agent=agent, task=task, acquired_at=start,
                               expires_at=end, expired=end <= now, files=json.loads(files))
        if a.action == 'status':
            return list(rows.values())
        if not a.agent or not a.task:
            raise ValueError("--agent and --task required")
        if a.action == 'acquire':
            if not a.file:
                raise ValueError("supply one or more --file")
            paths = dict(resource(root, name) for name in a.file)
            if len(paths) != len(a.file):
                raise ValueError("duplicate resource")
            for row in rows.values():
                if (a.agent, a.task) == (row['agent'], row['task']):
                    raise ValueError("existing batch: release before changing scope")
                if paths.keys() & row['files'].keys():
                    raise ValueError(f"busy: {row['agent']} {row['task']}")
            token = secrets.token_hex(32)
            files = {key: [str(path.relative_to(root)), version(path)] for key, path in paths.items()}
            conn.execute('INSERT INTO leases VALUES(?,?,?,?,?,?)',
                         (digest(token), a.agent, a.task, now, now+a.ttl, json.dumps(files)))
            return dict(token=token, files=files, expires_at=now+a.ttl)
        if a.action == 'recover':
            if not a.confirm_stopped or not a.id:
                raise ValueError("verify writer stopped and pass --confirm-stopped and --id")
            ident = a.id
        else:
            if not a.token:
                raise ValueError("--token required")
            ident = digest(a.token)
        row = rows.get(ident)
        if not row or (a.agent, a.task) != (row['agent'], row['task']):
            raise ValueError("unknown lease or wrong owner")
        if a.action in ('release', 'recover'):
            conn.execute('DELETE FROM leases WHERE id=?', (ident,))
            return dict(released=ident)
        if row['expired']:
            raise ValueError("expired: stop editing; reconcile before release")
        if a.action == 'renew':
            conn.execute('UPDATE leases SET expires=? WHERE id=?', (now+a.ttl, ident))
            return dict(expires_at=now+a.ttl)
        for key, (name, original) in row['files'].items():
            current, path = resource(root, name)
            if current != key or version(path) != original:
                raise ValueError(f"changed since acquisition: {name}")
        return dict(unchanged=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['acquire','status','check','renew','release','recover'])
    parser.add_argument('--root', required=True, type=Path)
    for field in ('agent','task','token','id'):
        parser.add_argument('--'+field)
    parser.add_argument('--ttl', type=int, default=900)
    parser.add_argument('--file', action='append')
    parser.add_argument('--confirm-stopped', action='store_true')
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        sys.exit(str(exc))
