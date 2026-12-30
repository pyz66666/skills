from pathlib import Path
import tempfile, os, sys, hashlib, zipfile, shutil, argparse, datetime, json

ROOT = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").expanduser().absolute()
BACK = HOME/"skills-sync-backups"
NAMES = ["skills/"+p.name for p in sorted((ROOT/"skills").glob("*/*")) if p.is_dir()] + ["AGENTS.md"]

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def check(p):
    if p.is_symlink() or (hasattr(p,"is_junction") and p.is_junction()):
        raise ValueError("Linked destination: "+str(p))

def fingerprint(p):
    check(p)
    if not p.exists(): return None
    if p.is_file(): return digest(p)
    result = {}
    def walk(folder):
        with os.scandir(folder) as entries:
            for e in entries:
                if e.is_symlink() or getattr(e.stat(follow_symlinks=False),"st_file_attributes",0)&1024:
                    raise ValueError("Linked entry: "+e.path)
                if e.is_dir(): walk(e.path)
                elif e.is_file():
                    f=Path(e.path)
                    result[f.relative_to(p).as_posix()] = digest(f)
    walk(p)
    return result

def prepare(stage,paths):
    manifest=json.loads((ROOT/"manifest.json").read_text("utf-8"))
    for rel,sha in manifest.items():
        if digest(ROOT/rel)!=sha: raise ValueError("Checksum failed: "+rel)
    for d in (ROOT/"skills").glob("*/*"):
        if not d.is_dir(): continue
        dest=stage/"skills"/d.name
        if d.name=="ppt-master":
            with zipfile.ZipFile(d/"ppt-master.zip") as z:
                expected={i.filename:hashlib.sha256(z.read(i)).hexdigest()
                          for i in z.infolist() if not i.is_dir()}
                if "SKILL.md" not in expected: raise ValueError("Missing PPT entry")
                key="skills/"+d.name
                if fingerprint(HOME/key)==expected:
                    paths.remove(key)
                    continue
                print("Extracting PPT Master...",flush=True)
                z.extractall(dest)
                if fingerprint(dest)!=expected: raise ValueError("Bad extraction")
        else:
            dest.mkdir(parents=True)
            for rel in manifest:
                f=ROOT/rel
                if d in f.parents:
                    out=dest/f.relative_to(d)
                    out.parent.mkdir(exist_ok=True,parents=True)
                    shutil.copyfile(f,out)
        if not (dest/"SKILL.md").is_file(): raise ValueError(d.name)
    if len(NAMES)!=10: raise ValueError("Incomplete distribution")
    shutil.copyfile(ROOT/"codex/AGENTS.md",stage/"AGENTS.md")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--restore",metavar="BACKUP_ID")
    ap.add_argument("--yes",action="store_true")
    ap.add_argument("--skills-only",action="store_true")
    a=ap.parse_args()
    print("Codex:",HOME)
    for p in (HOME,HOME/"skills",BACK): check(p)
    HOME.mkdir(exist_ok=True,parents=True)
    if (HOME/"AGENTS.override.md").exists(): print("Warning: AGENTS.override.md may take priority")
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        stage=Path(tmp)
        paths=NAMES[:-1] if a.skills_only else NAMES.copy()
        if a.restore:
            if not a.restore.isdecimal(): raise ValueError("Invalid backup ID")
            src=BACK/a.restore
            check(src)
            record=json.loads((src/"backup.json").read_text("utf-8"))
            paths=[n for n in paths if n in record]
            for n in paths:
                if record[n]:
                    old=src/n
                    if not old.exists(): raise ValueError(n)
                    (stage/n).parent.mkdir(exist_ok=True,parents=True)
                    if old.is_dir(): shutil.copytree(old,stage/n)
                    else: shutil.copyfile(old,stage/n)
        else: prepare(stage,paths)
        new={n:fingerprint(stage/n) for n in paths}
        changes={n:(HOME/n).exists() for n in paths if new[n]!=fingerprint(HOME/n)}
        if not changes:
            print("Already up to date.")
            return
        for n,exists in changes.items():
            print("Backup and replace" if exists else "Add",n)
        if any(changes.values()) and not a.yes and input("Continue? [y/N] ").lower()!="y":
            print("Cancelled.")
            return
        tag=datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
        target=BACK/tag
        target.mkdir(parents=True)
        (target/"backup.json").write_text(json.dumps(changes),"utf-8")
        print("Backup ID:",tag)
        moved=[]
        try:
            for n,exists in changes.items():
                out=HOME/n
                out.parent.mkdir(exist_ok=True,parents=True)
                if exists:
                    (target/n).parent.mkdir(exist_ok=True,parents=True)
                    out.rename(target/n)
                moved.append(n)
                if new[n] is not None: (stage/n).rename(out)
                if fingerprint(out)!=new[n]: raise ValueError("Verification failed: "+n)
        except BaseException:
            for n in reversed(moved):
                out=HOME/n
                if out.exists(): out.rename(stage/n)
                if changes[n]: (target/n).rename(out)
            raise
        print("Verified. Open a new Codex chat.")
if __name__=="__main__": main()
