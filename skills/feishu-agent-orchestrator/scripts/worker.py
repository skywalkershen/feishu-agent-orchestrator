"""Owner-scoped outbound worker. No local HTTP listener or shell commands."""
import argparse
import base64
import getpass
import gzip
import hashlib
import html
from datetime import datetime
import http.client
import math
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path.home() / ".feishu-orchestra"
KEY = re.compile(r"[A-Za-z0-9_-]{1,96}")
BUDDY_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_-]{0,127}")
CHUNK = 384 * 1024


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


CLI_NAMES = {"workbuddy": ("codebuddy", "WorkBuddy"), "claude": ("claude", "Claude Code"),
             "antigravity": ("agy", "Antigravity")}


def fresh(job):
    fields = [key for key in ("expiresAt", "expires_at") if key in job]
    if not fields:
        return True  # v17 uses the gateway's own lease
    if len(fields) != 1:
        return False
    value = job[fields[0]]
    if type(value) not in (int, float) or not 0 < value < 10**14 or not math.isfinite(value):
        return False
    return (value / 1000 if value >= 10**12 else value) > time.time()


def endpoint(url):
    u = urlsplit(url)
    if (u.scheme != "https" or not u.hostname or u.username or u.password
            or u.query or u.fragment or not u.path.endswith("/openapi/worker")):
        raise ValueError("expected an HTTPS worker endpoint")
    return u


def exchange(cfg, body):
    u = endpoint(cfg["url"])
    conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=15)
    try:
        conn.request("POST", u.path, json.dumps(dict(body, secret=cfg["secret"])),
                     {"Authorization": "Bearer " + cfg["key"], "Content-Type": "application/json"})
        res = conn.getresponse()
        if res.status != 200:
            raise ConnectionError(res.status)
        data = json.loads(res.read(1800000))
        result = data.get("data", data)
        if not isinstance(result.get("jobs"), list):
            raise PermissionError()
        return result["jobs"]
    finally:
        conn.close()


def incoming(event):
    """Use only projected, completed delegations, not raw function results or compactions."""
    item = event.get("item")
    if (event.get("type") != "item_completed" or not isinstance(item, dict)
            or item.get("type") != "FunctionCallOutput" or item.get("namespace") != "codex_app"
            or item.get("kind") != "delegation" or item.get("name") not in ("create_thread", "send_message_to_thread")):
        return None
    raw = item.get("output")
    if not isinstance(raw, str):
        return None
    match = re.fullmatch(r"\s*<codex_delegation>\s*<source_thread_id>([0-9a-f-]{36})</source_thread_id>"
                         r"\s*<input>(.*?)</input>\s*</codex_delegation>\s*", raw, re.S)
    if not match or not match[2].strip():
        return None
    try:
        if str(uuid.UUID(match[1])) != match[1]:
            return None
    except ValueError:
        return None
    text = re.sub(r"&(?:amp|lt|gt|quot|apos);", lambda m: html.unescape(m[0]), match[2]).strip()
    return text, dict(steer=item.get("is_steer") is True, source=match[1][:8],
                      origin="新建会话" if item["name"] == "create_thread" else "跨会话")


class Worker:
    def __init__(self, cfg, folder):
        self.cfg, self.folder = cfg, folder
        self.device = digest(cfg["secret"])
        self.cache = {}
        self.agent = cfg["agent"]
        self.active_reply_turn = ""
        self.root = Path(cfg["root"]).resolve(strict=True)
        if not self.root.is_dir() or self.root in (Path.home(), Path(self.root.anchor)):
            raise ValueError("choose a dedicated project")
        self.sessions = Path(cfg.get("sessions", Path.home() / ".codex" / "sessions"))
        self.lock = threading.Lock()
        self.db = sqlite3.connect(folder / "state.sqlite", check_same_thread=False)
        self.db.executescript("""
          create table if not exists receipts (id text primary key, body text, status text);
          create table if not exists messages (id integer primary key,role text,body text,ts int);
          create table if not exists buddy (id integer primary key, sid text, state text);
          insert or ignore into buddy values(1,'','idle');
          update buddy set state='unknown' where state='inProgress';
        """)

    def codex(self):
        found = {}
        for p in self.sessions.glob("**/*.jsonl"):
            if p.is_symlink() or self.sessions.resolve() not in p.resolve().parents:
                continue
            try:
                st = p.stat()
                stamp = (st.st_size, st.st_mtime_ns)
                if self.cache.get(p, (None,))[0] != stamp:
                    with p.open(encoding="utf8") as f:
                        meta = json.loads(f.readline(1048576))
                        m = meta["payload"]
                        if meta["type"] != "session_meta" or Path(m["cwd"]).resolve() != self.root:
                            continue
                        tid = str(uuid.UUID(m["id"]))
                        state, items, turn = "unknown", [], ""
                        directives = set()
                        for line in f:
                            try:
                                record = json.loads(line)
                            except ValueError:
                                continue
                            a = record.get("payload") or {}
                            if record["type"] == "event_msg":
                                msg = incoming(a)
                                if msg:
                                    key = a["item"].get("id")
                                    if key and key not in directives:
                                        directives.add(key)
                                        ts = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00"))
                                        items.append((len(items), "Agent", msg[0], int(ts.timestamp()*1000),
                                                      a.get("turn_id") or turn, msg[1]))
                                    continue
                                kind = a.get("type")
                                if kind == "task_started":
                                    turn, state = a.get("turn_id", ""), "inProgress"
                                elif not a.get("turn_id") or a["turn_id"] == turn:
                                    state = {"task_complete": "completed", "turn_aborted": "interrupted",
                                             "task_failed": "failed"}.get(kind, state)
                            if record["type"] != "response_item" or a.get("type") != "message":
                                continue
                            role = {"user": "我", "assistant": "进度" if a.get("phase") == "commentary" else "Codex"}.get(a.get("role"))
                            if not role:
                                continue
                            body = "\n".join(c.get("text", "") for c in a["content"]
                                             if c.get("type") in ("input_text", "output_text"))
                            if body and not body.startswith(("<environment_context>", "# AGENTS.md instructions", "<permissions instructions>")):
                                ts = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00"))
                                items.append((len(items), role, body, int(ts.timestamp()*1000), turn))
                        self.cache[p] = (stamp, (tid, items, state, turn))
                _, (tid, items, state, turn) = self.cache[p]
                if state == "inProgress" and time.time()-st.st_mtime > 600:
                    state = "unknown"
                if items:
                    found[tid] = (items, state, turn, int(st.st_mtime))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
        return found

    def catalog(self):
        if self.agent == "cursor":
            from cursor_reader import read_project
            return read_project(self.cfg["transcripts"])
        if self.agent == "codex":
            return self.codex()
        with self.lock:
            sid, state = self.db.execute("select sid,state from buddy").fetchone()
            items = list(self.db.execute("select id,role,body,ts,'' from messages order by id"))
        return {"buddy" if self.agent == "workbuddy" else self.agent: (items, state, self.active_reply_turn if state=="inProgress" else "", items[-1][3]//1000 if items else 0)}

    def submit(self, tid, job, cwd=None):
        if not fresh(job):
            return dict(ok=False, reason="stale")
        msg = job["text"].strip()
        req = str(uuid.UUID(job["request"]))
        if (not self.cfg.get("write") or job.get("mode") != "queue" or job.get("files")
                or not msg or len(msg) > 6000 or job.get("answers")):
            return {"ok": False, "reason": "invalid"}
        fingerprint = digest(json.dumps([tid, msg]))
        with self.lock, self.db:
            old = self.db.execute("select body,status from receipts where id=?", (req,)).fetchone()
            if old:
                if old == (fingerprint, "queued"):
                    return dict(ok=True, delivery="queued", recovered=True)
                return dict(ok=False, reason="unknown" if old[0] == fingerprint else "invalid")
            if self.agent in CLI_NAMES:
                if msg.startswith(("-", "/")):
                    return dict(ok=False, reason="invalid")
                if self.db.execute("select state from buddy").fetchone()[0] in ("inProgress", "unknown"):
                    return dict(ok=False, reason="stale")
                self.db.execute("update buddy set state='inProgress'")
                self.db.execute("insert into messages(role,body,ts) values('我',?,?)", (msg, int(time.time()*1000)))
            self.db.execute("insert into receipts values(?,?,'pending')", (req, fingerprint))
        if self.agent in CLI_NAMES:
            threading.Thread(target=self.buddy, args=(msg,), daemon=True).start()
        else:
            subprocess.run([self.cfg["exe"], "queue", "--thread", tid, "--message="+msg],
                           cwd=cwd or self.root, check=True, timeout=14, capture_output=True, stdin=subprocess.DEVNULL)
        with self.lock, self.db:
            self.db.execute("update receipts set status='queued' where id=?", (req,))
        return dict(ok=True, delivery="queued")

    def buddy(self, msg):
        with self.lock:
            sid = self.db.execute("select sid from buddy").fetchone()[0]
        args = [self.cfg["exe"], "-p", msg, "--output-format", "json"]
        if self.agent=="workbuddy" and self.cfg.get("node"):
            args.insert(0,self.cfg["node"])
        if self.agent in ("workbuddy", "claude"):
            args.extend(["--permission-mode", "default"])
        if sid:
            args.extend(["--resume", sid])
        try:
            extra={}
            if self.cfg.get("liveReplies") is True and self.agent in ("workbuddy","antigravity"):
                self.active_reply_turn=str(uuid.uuid4())
                extra["env"]=dict(os.environ,ORCHESTRA_REPLY_CHAT="buddy" if self.agent=="workbuddy" else self.agent,
                                  ORCHESTRA_REPLY_TURN=self.active_reply_turn,ORCHESTRA_REPLY_PROFILE=str(self.folder))
            proc = subprocess.run(args, cwd=self.root, capture_output=True, check=True, **extra,
                                  stdin=subprocess.DEVNULL, timeout=1800)
            result = json.loads(proc.stdout)
            if self.agent == "antigravity":
                if result.get("status") != "SUCCESS":
                    raise ValueError()
                answer, next_sid = result["response"], result["conversation_id"]
            else:
                answer, next_sid = result["result"], result["session_id"]
            if (not isinstance(answer, str) or not (BUDDY_SESSION if self.agent=="workbuddy" else KEY).fullmatch(next_sid)
                    or result.get("is_error") or (sid and next_sid != sid)):
                raise ValueError()
            state, sid = "completed", next_sid
        except Exception:
            state, answer = "failed", "未取得有效的 CLI 回执，请在该设备核对。"
        with self.lock, self.db:
            self.db.execute("update buddy set sid=?,state=?", (sid, state))
            self.db.execute("insert into messages(role,body,ts) values(?,?,?)", (CLI_NAMES[self.agent][1], answer, int(time.time()*1000)))

    def handle(self, job):
        if job.get("device") != self.device:
            raise PermissionError()
        kind = job["kind"]
        if kind == "diagnostic":
            return {"device": self.device, "ok": True}
        if kind=='runner':
            if 'runner' not in self.cfg['capabilities'] or not fresh(job):raise PermissionError()
            from local_runner import handle
            return handle(self.folder,job,self.device)
        if self.agent=="cursor" and kind not in ("history","watch"):
            raise PermissionError()
        if kind == "submit" and not fresh(job):
            return dict(ok=False, reason="stale")
        if self.agent == "stdio":
            if kind not in self.cfg["capabilities"]:
                raise PermissionError()
            out = subprocess.run([self.cfg["exe"]], cwd=self.root, input=json.dumps(job).encode(),
                                 check=True, capture_output=True, timeout=15)
            response=json.loads(out.stdout)
            if kind=="submit" and job.get("mode")=="direct" and response.get("ok") and response.get("delivery")!="answered":
                return dict(ok=False,reason="unknown")
            return response
        catalog = self.catalog()
        import live_reply
        enabled=self.cfg.get("write") and "submit" in self.cfg.get("capabilities",[]) and self.cfg.get("liveReplies") is True
        waiting=live_reply.pending(self.folder) if enabled else {}
        if kind == "watch":
            labels = dict(completed="已完成", inProgress="执行中", failed="失败", interrupted="已停止", idle="空闲")
            rows = [dict(id=k, pid="root", project=self.root.name, arch=False, time=t,
                         title=next((v[2][:65] for v in items if v[1] in ("我","Agent")), CLI_NAMES.get(self.agent, ("", "Cursor" if self.agent=="cursor" else "Codex"))[1]),
                         state=s, status=labels.get(s, "待核实"), queued=0)
                    for k,(items,s,turn,t) in catalog.items()]
            for row in rows:
                q=waiting.get((row["id"],catalog[row["id"]][2]))
                if q:row.update(state="needsInput",status="需要输入",replyKey=q["key"])
            mark = digest(json.dumps([rows, [(k,len(v[0]),v[2]) for k,v in catalog.items()]]))
            return {"mark":mark} if mark == job.get("since") else dict(mark=mark, rows=rows, detail=mark)
        tid = job["chat"]
        items, state, turn, _ = catalog[tid]
        if kind == "submit":
            if job.get("mode")=="direct":
                if not enabled:return dict(ok=False,reason="readonly")
                if not turn or turn!=job.get("turn"):return dict(ok=False,reason="stale")
                return live_reply.submit(self.folder,tid,job)
            if job.get("question") is not None:return dict(ok=False,reason="noSteer")
            return self.submit(tid, job)
        if kind == "history":
            end = min(len(items), int(job.get("before") or len(items)))
            start = max(0,end-30)
            messages = [dict(id=str(i), role=r, text=t[:20000], ts=ts, refs=[], current=bool(k and k==turn), roundKey=k,
                             **(extra[0] if extra else {}))
                        for i,r,t,ts,k,*extra in items[start:end]]
            q=waiting.get((tid,turn)) if not job.get("before") and not job.get("target") else None
            return dict(messages=messages, assets={}, turn=turn, question=q, state="needsInput" if q else state, older=str(start) if start else "")
        raise PermissionError()

    def loop(self, lane):
        delay, answer = 1, {}
        while True:
            try:
                jobs = exchange(self.cfg, dict(answer, lane=lane))
                answer, delay = {}, 1
                if not jobs:
                    time.sleep(2)
                    continue
                item = jobs[0]
                try:
                    value = self.handle(json.loads(item["request"]))
                    raw = gzip.compress(json.dumps(value, ensure_ascii=False).encode())
                    if len(raw) > 1050000:
                        raise ValueError()
                except Exception:
                    raw = gzip.compress(b'{"error":"unavailable"}')
                answer = dict(id=item["id"], answer=base64.b64encode(raw).decode())
            except Exception as e:
                print("Relay unavailable:", type(e).__name__, file=sys.stderr, flush=True)
                time.sleep(delay)
                delay = min(delay*2, 60)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["init", "doctor", "run"])
    p.add_argument("--profile", default="default", type=lambda v: v if KEY.fullmatch(v) else p.error("invalid profile"))
    p.add_argument("--agent", choices=["codex",*CLI_NAMES,"stdio"], default="codex")
    p.add_argument("--root", type=Path)
    p.add_argument("--exe", type=Path)
    p.add_argument("--allow-submit", action="store_true")
    args = p.parse_args()
    folder = HOME / args.profile
    file = folder / "worker.json"
    if args.action == "init":
        if not args.root or not args.root.is_dir():
            p.error("--root must be a project directory")
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        if os.name != "nt" and folder.stat().st_mode & 0o077:
            p.error("private profile directory required")
        exe = str(args.exe.resolve(strict=True)) if args.exe else shutil.which(CLI_NAMES.get(args.agent, ("codex", ""))[0])
        if (args.agent=="stdio" and not args.exe) or (args.allow_submit and not exe):
            p.error("supply a trusted local executable")
        if exe and Path(exe).suffix.lower() in {".cmd",".bat"}:
            p.error("use a native executable")
        caps = ["watch", "history"] + (["submit"] if args.allow_submit else [])
        url = input("HTTPS worker endpoint: ").strip()
        endpoint(url)
        cfg = dict(url=url, agent=args.agent, root=str(args.root.resolve()), secret=secrets.token_hex(32),
                   exe=exe, key=getpass.getpass("Worker-only API key: ").strip(), write=args.allow_submit, capabilities=caps)
        if not cfg["key"]:
            p.error("missing key")
        with os.fdopen(os.open(file, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600), "w") as f:
            json.dump(cfg, f)
        print("Register this public device ID:", digest(cfg["secret"]))
        print("Capabilities:", ",".join(caps))
        return
    if file.is_symlink() or (os.name!="nt" and file.stat().st_mode & 0o077):
        p.error("unsafe profile")
    cfg = json.loads(file.read_text())
    if args.action == "doctor":
        print("Device:", digest(cfg["secret"]), "Agent:", cfg["agent"])
        print("Root exists:", Path(cfg["root"]).is_dir(), "Write enabled:", cfg["write"])
        exchange(cfg, {"probe": True})
        print("Authenticated. No jobs claimed.")
        return
    if cfg.get("roots"):
        raise SystemExit("Use linux_worker.py for a desktop profile")
    Worker(cfg, folder).loop("control")


if __name__ == "__main__":
    main()
