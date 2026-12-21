"""Exercise CLI boundaries and protected loopback routes with synthetic data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

import desktop_app as app
import desktop_codex as codex
from desktop_accounts import AccountError

LOGIN = b'{"tokens":{"account_id":"demo-account","access_token":"synthetic-access"}}'
FAKE_CLI = """
import json, os, pathlib, sys, time
home = pathlib.Path(os.environ['CODEX_HOME'])
assert not os.environ.get('OPENAI_API_KEY')
assert 'cli_auth_credentials_store = "file"' in (home / 'config.toml').read_text()
assert home.resolve() == pathlib.Path.cwd().resolve()
if sys.argv[1:] == ['login']:
    (home / 'auth.json').write_bytes(%r)
else:
    assert sys.argv[1:] == ['app-server','--listen','stdio://']
    assert json.loads(input())['method']=='initialize'
    print(json.dumps(dict(id=1,result={})), flush=True)
    assert json.loads(input())['method']=='initialized'
    assert json.loads(input())['method']=='account/rateLimits/read'
    (home / 'auth.json').write_bytes((home/'auth.json').read_bytes().replace(b'synthetic-access', b'synthetic-refreshed'))
    limits = dict(primary=dict(usedPercent=25, windowDurationMins=300, resetsAt=1999999999),
                  secondary=dict(usedPercent=15, windowDurationMins=10080, resetsAt=1999999999),planType='plus')
    print(json.dumps(dict(method='notice', params={})),flush=True)
    print(json.dumps(dict(id=2,result=dict(rateLimitsByLimitId=dict(codex=limits)))),flush=True)
    time.sleep(10)
""" % LOGIN


class AccountServiceTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name) / 'Codex Home'
        self.service = codex.AccountService(Path(root.name) / 'data', self.home)
        self.addCleanup(self.service.close)

    def test_isolated_login_and_quota(self):
        popen = subprocess.Popen
        def fake(command, **kwargs):
            self.assertEqual(command[0], 'mock-codex')
            return popen([sys.executable, '-c', FAKE_CLI, *command[1:]], **kwargs)

        with patch.dict(os.environ, OPENAI_API_KEY="sentinel"), \
             patch.object(codex, 'codex_executable', return_value='mock-codex'), \
             patch.object(subprocess, 'Popen', side_effect=fake):
            snapshot = self.service.handle(dict(action='login'))
            if snapshot['login'] == 'pending':
                process, folder, _ = self.service.login
                process.wait(timeout=10)
                snapshot = self.service.handle(dict(action='loginStatus'))
                self.assertFalse(Path(folder.name).exists())
            self.assertEqual(snapshot['login'], 'complete')
            account = snapshot['accounts'][0]
            self.assertFalse(account['active'])
            self.assertFalse(self.home.exists())
            snapshot = self.service.handle(dict(action='refresh'))
            row = snapshot['accounts'][0]
            self.assertEqual((row['five'], row['week']), (75, 85))
            self.assertNotIn('synthetic', json.dumps(snapshot))
            self.assertIn(b'synthetic-refreshed', self.service.store.profile_auth(account['id']))
            self.assertFalse(self.home.exists())

    def test_cancel_and_shutdown(self):
        def fake(binary, home, login):
            return subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], cwd=home)
        with patch.object(codex, 'codex_executable', return_value='mock'), patch.object(codex, '_start', fake):
            for close in (False, True):
                self.assertEqual(self.service.handle(dict(action='login'))['login'], 'pending')
                process, folder, _ = self.service.login
                if close:
                    self.service.close()
                else:
                    self.service.handle(dict(action='cancelLogin'))
                self.assertIsNotNone(process.poll())
                self.assertFalse(Path(folder.name).exists())
                self.assertFalse(self.home.exists())

    def test_missing_executable_and_invalid_actions(self):
        with patch.dict(os.environ, CODEX_CLI_PATH='relative/program'):
            with self.assertRaisesRegex(AccountError, 'cli_missing'):
                self.service.handle(dict(action='login'))
            for request in (None, {'action': 'login', 'executable': 'untrusted'}, {'action': 'run'}):
                with self.assertRaisesRegex(AccountError, 'invalid_request'):
                    self.service.handle(request)

    def test_authenticated_json_only_and_no_secret_egress(self):
        with patch.object(app, 'DATA', self.service.store.base.parent), \
             patch.dict(os.environ, CODEX_HOME=str(self.home)), app.Dashboard() as server:
            origin = 'http://' + server.expected_host
            headers = {'Origin': origin, 'Content-Type': 'application/json',
                       'Authorization': 'Bearer ' + server.token}
            thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            def post(payload, expected=200, path='/api/accounts', **overrides):
                request = Request(origin + path, data=json.dumps(payload).encode(),
                                  headers={**headers, **overrides})
                try:
                    response = app.OPENER.open(request, timeout=5)
                except HTTPError as error:
                    response = error
                with response:
                    self.assertEqual(response.code, expected)
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    content = response.read()
                    self.assertNotIn(b'example-private-key', content)
                    return json.loads(content) if expected == 200 else content
            try:
                data = dict(action='save', baseURL='https://api.example.invalid/v1', key='example-private-key')
                for override in ({'Origin': ''}, {'Origin':'https://foreign.invalid'}, {'Authorization':''},
                                 {'Content-Type':'text/plain'}, {'Host':'127.0.0.1:1'}):
                    post(data, 403, **override)
                post(data, 403, '/api/accounts?x=1')
                post({'action':'save', 'key':'x'*35000}, 400)
                self.assertFalse(server.accounts.store.registry.exists())
                profile = post(data)['accounts'][0]
                self.assertNotIn('baseURL', profile)
                pid = profile['id']
                self.assertEqual(post(dict(action='details', id=pid))['details']['baseURL'], data['baseURL'])
                post(dict(action='switch', id=pid, confirmation='wrong'), 400)
                self.assertFalse(self.home.exists())
                with patch.object(server.accounts, 'handle', side_effect=ValueError('example-private-key')):
                    self.assertEqual(post({}, 500), b'storage')
            finally:
                server.shutdown()
                thread.join(timeout=2)
