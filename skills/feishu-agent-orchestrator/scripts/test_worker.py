import json
import secrets
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from worker import Worker, endpoint


class ContractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "project"
        self.root.mkdir()
        self.tid = str(uuid.uuid4())
        self.cfg = dict(root=str(self.root), exe="example", agent="codex",
                        sessions=str(self.home), secret=secrets.token_hex(32), write=True)
        self.w = Worker(self.cfg, self.home)
        self.addCleanup(self.w.db.close)
        self.job = dict(device=self.w.device, chat=self.tid, mode="queue", text="hello",
                        kind="submit", request=str(uuid.uuid4()))
        self.record(self.root, self.tid)
        self.record(self.home, str(uuid.uuid4()))

    def record(self, root, tid):
        rows = [("session_meta", dict(cwd=str(root), id=tid)),
                ("event_msg", dict(type="task_started", turn_id="a")),
                ("response_item", dict(type="message", role="user", content=[dict(type="input_text",text="one")])),
                ("response_item", dict(type="reasoning", text="secret")),
                ("event_msg", dict(type="task_complete", turn_id="a"))]
        (self.home / (tid+".jsonl")).write_text("".join(json.dumps(dict(timestamp="2025-01-01T00:00:00Z",type=t,payload=p))+"\n" for t,p in rows))

    def test_isolation(self):
        rows = self.w.handle(dict(self.job,kind="watch"))["rows"]
        self.assertEqual([r["id"] for r in rows], [self.tid])
        h = self.w.handle(dict(self.job,kind="history"))
        self.assertEqual(h["state"], "completed")
        self.assertEqual([x["text"] for x in h["messages"]], ["one"])
        with self.assertRaises(PermissionError):
            self.w.handle(dict(self.job,device="other"))
        with self.assertRaises(KeyError):
            self.w.handle(dict(self.job,chat="outside"))

    def test_dedup(self):
        with patch("worker.subprocess.run") as call:
            self.assertTrue(self.w.handle(self.job)["ok"])
            self.assertTrue(self.w.handle(self.job)["recovered"])
            self.assertFalse(self.w.handle(dict(self.job,text="other"))["ok"])
            call.assert_called_once()
            self.assertIn("--message=hello",call.call_args.args[0])

    def test_uncertain(self):
        with patch("worker.subprocess.run",side_effect=TimeoutError) as call:
            with self.assertRaises(TimeoutError):
                self.w.handle(self.job)
            self.assertEqual(self.w.handle(self.job)["reason"],"unknown")
            call.assert_called_once()

    def test_readonly(self):
        self.cfg["write"] = False
        self.assertFalse(self.w.handle(self.job)["ok"])

    def test_buddy_resume(self):
        self.w.agent="workbuddy"
        result=SimpleNamespace(stdout=b'{"result":"ok","session_id":"one"}')
        with patch("worker.subprocess.run",return_value=result) as call:
            self.w.buddy("first")
            self.w.buddy("second")
            self.assertEqual(call.call_args.args[0][-2:], ["--resume","one"])
            self.assertEqual(self.w.catalog()["buddy"][1],"completed")

    def test_stdio(self):
        self.w.agent="stdio"
        self.cfg["capabilities"]=["watch"]
        with patch("worker.subprocess.run",return_value=SimpleNamespace(stdout=b'{"rows":[]}')) as call:
            self.w.handle(dict(device=self.w.device,kind="watch"))
            self.assertNotIn(self.cfg["secret"].encode(),call.call_args.kwargs["input"])
            with self.assertRaises(PermissionError):
                self.w.handle(self.job)

    def test_delegation(self):
        direct = dict(type="FunctionCallOutput", namespace="codex_app", kind="delegation",
                      id="handoff", name="send_message_to_thread", is_steer=True,
                      output="<codex_delegation><source_thread_id>"+str(uuid.uuid4())+
                             "</source_thread_id><input>Review &amp; verify</input></codex_delegation>")
        event = dict(type="item_completed", item=direct, turn_id="a")
        entries = [("response_item", direct), ("event_msg", event), ("event_msg", event),
                   ("event_msg", dict(event, item=dict(direct, id="other", kind="private")))]
        with (self.home / (self.tid+".jsonl")).open("a") as f:
            for kind, obj in entries:
                f.write(json.dumps(dict(type=kind, payload=obj, timestamp="2025-01-01T00:00:01Z"))+"\n")
        history = self.w.handle(dict(self.job, kind="history"))["messages"]
        self.assertEqual(len(history), 2)
        self.assertEqual(history[-1]["role"], "Agent")
        self.assertTrue(history[-1]["steer"])
        self.assertEqual(history[-1]["text"], "Review & verify")

    def test_transport(self):
        for url in ["http://example.org/openapi/worker","https://example.org/openapi/mac","https://example.org/openapi/worker?key=x"]:
            with self.assertRaises(ValueError):
                endpoint(url)
        self.assertEqual(endpoint("https://example.org/openapi/worker").hostname,"example.org")



    def test_active_callback_for_cli_adapter(self):
        import threading,time,live_reply,agent_question
        self.cfg.update(liveReplies=True,capabilities=['watch','history','submit'])
        self.w.agent='workbuddy'
        self.w.active_reply_turn='round-A'
        self.w.db.execute("update buddy set state='inProgress'")
        got=[]
        env=dict(ORCHESTRA_REPLY_PROFILE=str(self.home),ORCHESTRA_REPLY_CHAT='buddy',ORCHESTRA_REPLY_TURN='round-A')
        waiting=threading.Thread(target=agent_question.ask,args=({'title':'Version?','options':['A','B']},got.append,env),daemon=True)
        waiting.start()
        self.addCleanup(waiting.join,4)
        for _ in range(80):
            if live_reply.pending(self.home):break
            time.sleep(.03)
        job=dict(self.job,chat='buddy')
        self.assertEqual(self.w.handle(dict(job,kind='watch'))['rows'][0]['state'],'needsInput')
        q=self.w.handle(dict(job,kind='history'))['question']
        answer=dict(job,mode='direct',question=q['key'],turn=q['turn'],answers={'choice':'B'},text='',files=[])
        with patch('worker.subprocess.run') as launch:
            self.assertEqual(self.w.handle(answer)['delivery'],'answered')
            self.assertTrue(self.w.handle(answer)['recovered'])
            launch.assert_not_called()
        self.assertEqual(got,[{'answer':'B'}])

if __name__ == "__main__":
    unittest.main()
