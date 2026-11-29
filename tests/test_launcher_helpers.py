"""Run real helper subprocesses through both packaged launcher symlinks.

The test queue is isolated and delivery is replaced with a local stub.
No network request or real upload is made.
"""
from contextlib import ExitStack
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from unittest.mock import patch

import upload_queue
import wifi

SOURCE = Path(__file__).resolve().parents[1] / 'app' / 'zerogotchi'


class LauncherHelpers(unittest.TestCase):
    def test_startup_check_and_queued_upload_via_packaged_symlinks(self):
        for launcher in ('usr/bin/zerogotchi', 'usr/share/APPLaunch/bin/zerogotchi'):
            with self.subTest(launcher=launcher), tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
                root = Path(temporary)
                runtime = root / 'usr/lib/zerogotchi'
                runtime.mkdir(parents=True)
                shutil.copy2(SOURCE, runtime / 'zerogotchi')
                link = root / launcher
                link.parent.mkdir(parents=True)
                link.symlink_to(os.path.relpath(runtime/'zerogotchi', link.parent))
                (runtime/'updater.py').write_text(
                    'import json,sys\n'
                    'assert sys.argv[1:]==["--startup-check"]\n'
                    'print(json.dumps(dict(current="0.4.26",latest="0.4.27",available=True,size=123)))\n')
                (runtime/'upload_queue.py').write_text(
                    'import sys\n'
                    f'sys.path.insert(0,{str(SOURCE.parent)!r})\n'
                    'import upload_queue\n'
                    'assert sys.argv[1:]==["--drain"]\n'
                    'upload_queue.online=lambda:True\n'
                    'upload_queue.deliver=lambda job:"Fixture delivered locally"\n'
                    'upload_queue.drain()\n')
                stack.enter_context(patch.dict(os.environ, XDG_DATA_HOME=str(root/'data'),
                                               XDG_CONFIG_HOME=str(root/'config')))
                stack.enter_context(patch.object(wifi,'DATA',root/'data/zerogotchi'))
                stack.enter_context(patch.object(wifi,'CONFIG',root/'config/zerogotchi'))
                survey = root/'fixture.csv'
                survey.write_text('local fixture only\n')
                identity = upload_queue.enqueue('wigle',survey)
                self.assertEqual(upload_queue.jobs()[0]['state'],'pending')
                ui = runpy.run_path(str(link),run_name='launcher_fixture')
                app = ui['App'](None,None,None)
                try:
                    self.assertIsNotNone(app.startup_process)
                    app.startup_process.wait(timeout=5)
                    app.poll_startup_update(0)
                    with self.subTest(helper="startup updater"):
                        self.assertEqual(app.title,'Update available')
                        self.assertEqual(app.items[0][0],'Update')
                    app.online = True
                    app.poll_upload_queue(1)
                    self.assertIsNotNone(app.queue_process)
                    self.assertEqual(app.queue_process.wait(timeout=5),0)
                    job = upload_queue.jobs()[0]
                    self.assertEqual(job['id'],identity)
                    self.assertEqual(job['state'],'sent')
                    self.assertEqual(job['attempts'],1)
                    self.assertEqual(job['result'],'Fixture delivered locally')
                finally:
                    app.stop_startup_check()
                    if app.queue_process is not None:
                        app.queue_process.wait(timeout=5)
                    app.survey_executor.shutdown(wait=True)
