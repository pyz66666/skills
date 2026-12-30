"""List project metadata paths without reading source files."""
import argparse
import json
import os
from pathlib import Path
import subprocess

SKIP = {'.git', 'node_modules', 'build', 'dist', 'target', '.gradle',
        '.venv', 'venv', '__pycache__', '.next', 'vendor', '.idea'}
BUILD = {'build.gradle', 'build.gradle.kts', 'settings.gradle', 'settings.gradle.kts',
         'package.json', 'Cargo.toml', 'go.mod', 'pyproject.toml', 'pom.xml',
         'CMakeLists.txt', 'Package.swift', 'pubspec.yaml', 'Makefile'}

def files(root):
    if not root.is_dir():
        raise NotADirectoryError(root)
    try:
        raw = subprocess.check_output(
            ['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
             '--exclude-standard', '--', '.'], stderr=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.CalledProcessError):
        import sys
        print('Git listing unavailable. Using directory exclusions only.', file=sys.stderr)
        for base, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP]
            for name in names:
                path = Path(base) / name
                if not path.is_symlink():
                    yield path.relative_to(root)
        return
    for item in set(raw.split(b'\0')):
        path = Path(os.fsdecode(item))
        if item and SKIP.isdisjoint(path.parts) and not (root/path).is_symlink() and (root/path).is_file():
            yield path

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    result = {'build_files': [], 'context_files': [], 'documentation': []}
    for path in sorted(files(parser.parse_args().root.resolve())):
        if path.name in BUILD:
            result['build_files'].append(str(path))
        elif path.name in {'AGENTS.md', 'CLAUDE.md'}:
            result['context_files'].append(str(path))
        elif path.name.lower() == 'readme.md':
            result['documentation'].append(str(path))
    result['module_candidates'] = sorted({str(Path(p).parent) for p in result['build_files']
                                          if Path(p).parent != Path('.')})
    print(json.dumps(result, ensure_ascii=False, indent=2))
