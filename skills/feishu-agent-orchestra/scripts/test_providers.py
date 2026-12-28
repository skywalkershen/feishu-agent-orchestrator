import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import setup_worker as setup
from worker import Worker, CLI_NAMES


class Providers(unittest.TestCase):
    def test_cli_identity_and_resume(self):
        for agent in ("antigravity","workbuddy"):
            name=CLI_NAMES[agent][1]
            with self.subTest(agent=agent), tempfile.TemporaryDirectory() as folder:
                cfg=dict(agent=agent,root=folder,exe="fixture",secret="fake")
                w=Worker(cfg,Path(folder))
                result=dict(status="SUCCESS",conversation_id="abc",response="ok") if agent=="antigravity" else dict(session_id="abc", result="ok")
                with patch("worker.subprocess.run",return_value=SimpleNamespace(stdout=json.dumps(result))) as cli:
                    w.buddy("one")
                    w.buddy("two")
                    self.assertEqual(cli.call_args.args[0][-2:],["--resume","abc"])
                    self.assertEqual(w.db.execute("select role from messages limit 1").fetchone()[0],name)
                    self.assertNotIn("--dangerously-skip-permissions",cli.call_args.args[0])
                w.db.close()

    def test_bundled_workbuddy(self):
        with tempfile.TemporaryDirectory() as temp:
            exe=Path(temp)/"codebuddy"
            exe.write_text("#!/usr/bin/env node\n")
            exe.chmod(0o700)
            with patch.object(setup,"BUNDLED",(str(exe),)),patch("setup_worker.shutil.which",return_value=None):
                self.assertEqual(setup.executable("workbuddy"),str(exe.resolve()))
                with self.assertRaises(ValueError): setup.node_runtime(exe)
            cfg=dict(agent="workbuddy",root=temp,exe=str(exe),node="/example/bin/node",secret="fake")
            w=Worker(cfg,Path(temp))
            self.addCleanup(w.db.close)
            response=SimpleNamespace(stdout=json.dumps(dict(session_id="local:abc-1",result="ok")))
            with patch("worker.subprocess.run",return_value=response) as cli:
                w.buddy("one")
                w.buddy("two")
                self.assertEqual(cli.call_args.args[0][:2],[cfg["node"],str(exe)])
                self.assertEqual(cli.call_args.args[0][-2:],["--resume","local:abc-1"])

    def test_cursor_transcripts(self):
        import uuid
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            chat=str(uuid.uuid4())
            p=root/chat
            p.mkdir()
            rows=[dict(role="user",message=dict(content=[dict(type="text",text="<user_query>hello</user_query>")])),
                  dict(role="assistant",message=dict(content=[dict(type="tool_use",text="hidden"),dict(type="text",text="ok")]))]
            (p/(chat+".jsonl")).write_text("\n".join(json.dumps(r) for r in rows))
            w=Worker(dict(agent="cursor",secret="fixture",root=str(root),transcripts=str(root)),root)
            self.addCleanup(w.db.close)
            history=w.handle(dict(device=w.device,chat=chat,kind="history"))
            self.assertEqual([m["text"] for m in history["messages"]],["hello","ok"])
            with self.assertRaises(PermissionError):
                w.handle(dict(device=w.device,chat=chat,kind="submit"))

    def test_resume_and_key(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(setup,"HOME",Path(temp)/"data"):
            file=setup.HOME/"default"/"worker.json"
            project=Path(temp)/"project A"
            project.mkdir()
            args=["setup","prepare","--agent","codex","--jsonl","--root",str(project),"--url","https://example.org/openapi/worker"]
            with patch("sys.argv",args),patch("builtins.print"):
                setup.main()
                old=file.read_bytes()
                setup.main()
                self.assertEqual(old,file.read_bytes())
            with patch("sys.argv",["setup","activate"]),patch("builtins.print"),patch("sys.stdin.isatty",return_value=True),patch("setup_worker.getpass.getpass",return_value="fixture") as prompt,patch("setup_worker.exchange",return_value=[]):
                setup.main()
                setup.main()
                prompt.assert_called_once()
            self.assertEqual(json.loads(old)["secret"],json.loads(file.read_bytes())["secret"])
