"""Staged setup. No key prompt during discovery, no model calls, no automatic enrollment."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from worker import CLI_NAMES, HOME, digest, endpoint, exchange


BUNDLED = ("/opt/WorkBuddy/resources/app.asar.unpacked/cli/bin/codebuddy",
           "/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy")


def node_runtime(exe):
    with Path(exe).open("rb") as f:
        header = f.readline(256)
    if not header.startswith(b"#!") or b"node" not in header:
        return None
    node = shutil.which("node")
    if not node:
        raise ValueError("WorkBuddy's script needs Node.js on PATH during prepare")
    return str(Path(node).resolve(strict=True))


def executable(agent, path=None):
    name = CLI_NAMES.get(agent, ("codex", ""))[0]
    if path:
        candidates = [path]
    elif agent == "stdio":
        return None
    else:
        candidates = [shutil.which(name)]
        if agent == "workbuddy":
            candidates.extend(BUNDLED)
        if agent == "codex":
            candidates[:0] = ["/usr/lib/chatgpt/resources/codex",
                               "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"]
        if agent == "claude":
            for ext in (".vscode", ".cursor"):
                candidates.extend(sorted((Path.home()/ext/"extensions").glob(
                    "anthropic.claude-code-*/resources/native-binary/claude"),reverse=True))
    for value in candidates:
        if not value:
            continue
        p=Path(value).expanduser().resolve()
        if p.is_file() and os.access(p,os.X_OK) and p.suffix.lower() not in (".cmd",".bat"):
            return str(p)
    return None


def scan():
    print("cursor", "transcripts available" if any((Path.home()/".cursor/projects").glob("*/agent-transcripts/*/*.jsonl")) else "no transcripts found")
    for agent in ["codex", "workbuddy", "antigravity"]:
        path=executable(agent)
        print(agent, "CLI located" if path else "CLI not found",path or "")
    print("Git checkout:", subprocess.run(["git","rev-parse","--is-inside-work-tree"],
          capture_output=True).returncode==0 if shutil.which("git") else False)
    print("Service manager:", "systemd user" if shutil.which("systemctl") else "manual")
    base=Path.home()/".codex"
    for name in ("state_5","thread_history_1","queue_1"):
        print(name, "found" if (base/(name+".sqlite")).is_file() else "missing")
    print("No login, key or service changes. CLI presence does not imply desktop access.")


def private(folder):
    for p in (HOME,folder):
        p.mkdir(mode=0o700,exist_ok=True)
        if p.is_symlink() or (os.name!="nt" and (p.stat().st_mode & 0o077 or p.stat().st_uid!=os.getuid())):
            raise PermissionError("Check private profile permissions")


def save(file,cfg,replace=False):
    with tempfile.NamedTemporaryFile(mode="w",dir=file.parent,delete=False) as f:
        tmp=Path(f.name)
        json.dump(cfg,f)
        f.flush()
        os.fsync(f.fileno())
    try:
        if replace:
            os.replace(tmp,file)
        else:
            os.link(tmp,file)  # no overwrite on concurrent prepare
    finally:
        tmp.unlink(missing_ok=True)


def owner(anchor,roots):
    import uuid
    if not anchor:
        raise ValueError("Desktop requires --anchor with your isolated desktop chat UUID")
    path=Path.home()/".codex"/"state_5.sqlite"
    if path.is_symlink() or path.stat().st_uid!=os.getuid():
        raise PermissionError()
    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    try:
        db.execute("pragma trusted_schema=off")
        hit=db.execute("""select creator_user_id,creator_account_id,cwd from threads
            where id=? and source='vscode' and archived=0""",(str(uuid.UUID(anchor)),)).fetchone()
        if not hit or not all(hit[:2]) or hit[2] not in roots:
            raise PermissionError("Use an owned, active desktop chat in an approved project")
        return digest(json.dumps(list(hit[:2])))
    finally:
        db.close()


def prepare(args):
    if not args.url or not args.root:
        raise ValueError("Specify --url and at least one --root")
    endpoint(args.url)
    roots=list(dict.fromkeys(str(Path(p).expanduser().resolve(strict=True)) for p in args.root))
    if any(not Path(p).is_dir() or Path(p) in (Path.home(),Path(Path(p).anchor)) for p in roots):
        raise PermissionError("Specify dedicated project roots")
    desktop=args.agent=="codex" and not args.jsonl
    if not desktop and len(roots)!=1:
        raise ValueError("One project per CLI profile")
    write=[str(Path(p).expanduser().resolve(strict=True)) for p in args.write_root]
    if not set(write)<=set(roots):
        raise PermissionError("Write roots must be a subset of approved roots")
    exe=executable(args.agent,args.exe) if args.agent!="cursor" else None
    if not exe and (write or args.agent not in ("cursor","codex")):
        raise ValueError("Missing local provider executable")
    if desktop and write:
        check=subprocess.run([exe,"queue","--help"],capture_output=True,timeout=10)
        if check.returncode or any(k not in check.stdout for k in (b"--thread",b"--message")):
            raise RuntimeError("Desktop queue support not verified")
    caps=["watch","history"]
    cfg=dict(agent=args.agent,root=roots[0],secret=secrets.token_hex(32),url=args.url,
             exe=exe,write=bool(write),capabilities=caps)
    if args.agent=="workbuddy":
        cfg["node"]=node_runtime(exe)  # systemd need not inherit the interactive shell's NVM path
    if args.agent=="cursor":
        from cursor_reader import transcript_root
        transcripts=transcript_root(Path(roots[0]))
        if not transcripts.is_dir() or transcripts.resolve()!=transcripts:
            raise ValueError("Unable to match the approved project with a local Cursor transcript directory")
        cfg["transcripts"]=str(transcripts)
    if desktop:
        if any(not Path(r).is_relative_to(Path.home()) for r in roots):
            raise PermissionError("Desktop roots must be inside your home directory")
        cfg.update(roots=roots,ownerHash=owner(args.anchor,roots),writeRoots=write,
                   showArchived=args.archived,includeLegacy=args.legacy_readonly)
        caps.append("rounds")
        if args.media:
            caps.extend(["files","file"])
    elif args.media or args.archived or args.legacy_readonly:
        raise ValueError("Desktop options require the desktop adapter")
    if write:
        caps.append("submit")
    if getattr(args,'allow_create',False):
        if not desktop or not write:raise ValueError('Chat creation requires writable desktop roots')
        caps.append('create')
    if args.manage_queue:
        if not desktop or not write:
            raise ValueError("Queue management requires an approved writable desktop root")
        caps.append("queue")
    if getattr(args,'allow_runner',False):
        if os.name!='posix':raise ValueError('Local supervisor requires POSIX')
        caps.append('runner')
    return cfg


def main():
    p=argparse.ArgumentParser()
    p.add_argument("step",choices=["scan","prepare","activate","status","runner-on","runner-off"])
    p.add_argument("--profile",default="default")
    p.add_argument("--agent",choices=["codex","cursor",*CLI_NAMES,"stdio"],default="codex")
    p.add_argument("--url")
    p.add_argument("--root",action="append",default=[])
    p.add_argument("--write-root",action="append",default=[])
    p.add_argument("--anchor")
    p.add_argument("--exe")
    for flag in ("jsonl","archived","legacy-readonly","media","manage-queue","allow-create","allow-runner"):
        p.add_argument("--"+flag,action="store_true")
    a=p.parse_args()
    if a.step=="scan":
        return scan()
    if not re.fullmatch("[A-Za-z0-9_-]{1,64}",a.profile):
        p.error("Invalid profile name")
    folder=HOME/a.profile
    private(folder)
    file=folder/"worker.json"
    if file.is_symlink():
        raise PermissionError()
    if not file.exists():
        if a.step!="prepare":
            p.error("Run prepare first")
        cfg=prepare(a)
        save(file,cfg)
    else:
        if os.name!="nt" and (file.stat().st_mode & 0o077 or file.stat().st_uid!=os.getuid()):
            raise PermissionError("Unsafe configuration")
        cfg=json.loads(file.read_text())
        if a.step=="prepare":
            print("Resuming existing profile. No options changed. Use a new profile to change permissions.")
    if a.step in ("runner-on","runner-off"):
        if a.step=="runner-on":
            if os.name!="posix":p.error("Requires POSIX")
            from local_runner import handle
            index=handle(folder.resolve(),dict(kind="runner",action="list"))
            if not index["enabled"] or not index["settings"]["ready"]:p.error("Configure project and gateway before enabling")
        caps=[c for c in cfg["capabilities"] if c!="runner"]
        if a.step=="runner-on":caps.append("runner")
        if cfg["capabilities"]!=caps:
            cfg["capabilities"]=caps
            save(file,cfg,replace=True)
        print("Local routing updated. Restart this worker and check owner-side registration.")
    print("Worker:",cfg["agent"],"Public device ID:",digest(cfg["secret"]))
    print("Capabilities:",",".join(cfg["capabilities"]),"Key installed:",bool(cfg.get("key")))
    print("Endpoint:",cfg["url"])
    if a.step=="activate":
        if not cfg.get("key"):
            if not sys.stdin.isatty():
                p.error("Enter the worker key in a private terminal")
            cfg["key"]=getpass.getpass("Dedicated key restricted to POST /openapi/worker: ").strip()
            if not cfg["key"]:
                p.error("Missing key")
        if exchange(cfg,{"probe":True}):
            raise RuntimeError("Probe must not claim work")
        if not json.loads(file.read_text()).get("key"):
            save(file,cfg,replace=True)
        print("Authenticated. No jobs claimed. Run the service installer after local verification.")
    elif not cfg.get("key"):
        print("Next: owner enrolls this public ID, then activate with the dedicated gateway key.")


if __name__=="__main__":
    os.umask(0o077)
    try:
        main()
    except ConnectionError as exc:
        sys.exit("Probe failed. Check destination, worker-only key and device registration: "+str(exc.args[0]))
