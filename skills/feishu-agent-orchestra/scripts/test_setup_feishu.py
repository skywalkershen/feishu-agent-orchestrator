import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import setup_feishu as sf


class Onboard(unittest.TestCase):
    def test_dry_and_resume(self):
        with patch.object(sf,'profiles',side_effect=[[],[dict(name='mill-test')]]),patch.object(sf.subprocess,'run') as run:
            sf.onboard('cli','mill-test')
            sf.onboard('cli','mill-test',True)
            run.assert_not_called()

    def test_create_named_only(self):
        initial=[dict(name='prior',active=True)]
        with patch.object(sf,'profiles',side_effect=[initial,initial+[dict(name='mill-test')]]),patch.object(sf.subprocess,'run') as run:
            sf.onboard('cli','mill-test',True)
            run.assert_called_once_with(['cli','config','init','--new','--name','mill-test','--brand','feishu'],check=True)

    def test_bind(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg=Path(folder).resolve()/'config.json'
            cfg.write_text('{"sources":{"test":{}}}')
            cfg.chmod(0o600)
            reply=dict(verified=True,identities=dict(user=dict(openId='ou_example')))
            with patch.object(sf,'profiles',return_value=[dict(name='mill-test',appId='example')]),patch.object(sf.subprocess,'check_output',return_value=json.dumps(reply)):
                sf.bind('cli','mill-test',cfg)
                self.assertEqual(json.loads(cfg.read_text())['owner'],'ou_example')
                cfg.write_text('{"sources":{"test":{}},"owner":"ou_someone"}')
                with self.assertRaises(SystemExit):sf.bind('cli','mill-test',cfg)
