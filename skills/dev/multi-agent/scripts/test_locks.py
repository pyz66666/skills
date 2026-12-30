"""Run directly. All data and lock databases are isolated."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / 'repo'
    root.mkdir()
    env = dict(os.environ, HOME=tmp, USERPROFILE=tmp)

    def call(action, who='A', *args, error=None):
        cmd = [sys.executable, str(Path(__file__).with_name('lock_manager.py')), action,
               '--root', str(root), '--agent', who, '--task', 'T1', *args]
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=15)
        if error:
            assert r.returncode and error in r.stderr, (r.stdout, r.stderr)
            return None
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def race(i):
        who = str(i)
        try:
            return who, call('acquire', who, '--file', who, '--file', './shared')
        except AssertionError as e:
            if 'busy:' not in str(e):
                raise
            return who, None

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(race, range(8)))
    (who, win), = [(i, x) for i, x in results if x]
    assert len(call('status')) == 1
    token = win['token']
    call('release', 'wrong', '--token', token, error='wrong owner')
    call('release', who, '--token', 'invalid', error='wrong owner')
    call('check', who, '--token', token)
    (root / 'shared').write_text('external modification')
    call('check', who, '--token', token, error='changed')
    call('renew', who, '--token', token)
    call('release', who, '--token', token)
    call('acquire', 'A', '--file', '../outside', error='inside root')
    call('acquire', 'A', '--file', 'shared', '--ttl', '1')
    time.sleep(1.1)
    row, = call('status')
    assert row['expired']
    call('acquire', 'B', '--file', 'SHARED', error='busy:')
    call('recover', 'A', '--id', row['id'], error='confirm-stopped')
    call('recover', 'A', '--id', row['id'], '--confirm-stopped')
    fresh = call('acquire', 'A', '--file', 'shared')
    call('recover', 'A', '--id', row['id'], '--confirm-stopped', error='unknown lease')
    call('release', 'A', '--token', fresh['token'])
    assert not call('status')
    print('8 contenders, one complete batch. Ownership, version, renewal, expiry, recovery and stale ID tests passed.')
