"""Opt-in reader for exported local Cursor project transcripts. No IDE database access."""
import json
import os
from pathlib import Path
import re

ID=re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def transcript_root(project):
    name=re.sub(r"[^a-zA-Z0-9-]", "-", str(project).lstrip("/"))
    return Path.home()/".cursor"/"projects"/name/"agent-transcripts"


def read_project(root):
    root=Path(root)
    if not root.is_dir() or root.resolve()!=root:
        return {}
    result={}
    for f in root.glob("*/*.jsonl"):
        if not ID.fullmatch(f.stem) or f.parent.name!=f.stem or f.resolve()!=f:
            continue
        try:
            info=f.stat()
            if not f.is_file() or info.st_nlink!=1 or (hasattr(os,"getuid") and info.st_uid!=os.getuid()):
                continue
            items=[]
            with f.open(encoding="utf8") as stream:
                for n,line in enumerate(stream):
                    try:
                        a=json.loads(line)
                    except ValueError:
                        continue
                    role={"assistant":"Cursor","user":"我"}.get(a.get("role"))
                    if not role:
                        continue
                    parts=a.get("message",{}).get("content",[])
                    body="\n".join(x["text"] for x in parts if isinstance(x,dict) and x.get("type")=="text" and isinstance(x.get("text"),str))
                    if role=="我":
                        body="\n".join(re.findall(r"<user_query>(.*?)</user_query>",body,re.S))
                    body=re.sub(r"<(?:thinking|reasoning)>.*?</(?:thinking|reasoning)>","",body,flags=re.S).strip()
                    if body and not re.search(r"<(?:thinking|reasoning)>",body):
                        # The projection may not include per-message timestamps.
                        items.append((n,role,body,None,""))
            if items:
                result[f.stem]=(items,"unknown","",int(info.st_mtime))
        except (ValueError,OSError,TypeError,KeyError,AttributeError):
            continue
    return result
