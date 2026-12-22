"""Contract tests: do not download an image or start a real Docker engine."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import svelte_e2e_docker as module


class DockerE2ETests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name).resolve()
        self.frontend=self.root/"web-svelte"
        self.package=self.frontend/"node_modules/@playwright/test/package.json"
        self.package.parent.mkdir(parents=True)
        self.package.write_text(json.dumps({"version":"1.58.2"}))
        self.artifacts=self.root/"reports"/"e2e"

    def test_exact_installed_version_and_matching_lock(self):
        self.assertEqual(module.playwright_version(self.frontend),"1.58.2")
        lock=self.frontend/"package-lock.json"
        lock.write_text(json.dumps({"packages":{"node_modules/@playwright/test":{"version":"1.58.2"}}}))
        self.assertEqual(module.playwright_version(self.frontend),"1.58.2")
        lock.write_text(json.dumps({"packages":{"node_modules/@playwright/test":{"version":"1.57.0"}}}))
        with self.assertRaisesRegex(ValueError,"npm ci"):
            module.playwright_version(self.frontend)

    def test_missing_and_nonstable_package_is_rejected(self):
        self.package.write_text(json.dumps({"version":"1.58.2-next.1"}))
        with self.assertRaisesRegex(ValueError,"стабильная"):
            module.playwright_version(self.frontend)
        self.package.unlink()
        with self.assertRaisesRegex(ValueError,"npm install"):
            module.playwright_version(self.frontend)

    def test_exact_built_image_and_no_host_mounts_or_network(self):
        image="sha256:"+"a"*64
        calls=[]
        def fake_run(command,**kwargs):
            calls.append(command)
            if command[:2]==["docker","build"]:
                Path(command[command.index("--iidfile")+1]).write_text(image)
                return subprocess.CompletedProcess(command,0)
            return subprocess.CompletedProcess(command,7)
        with patch.object(module.shutil,"which",return_value="/fake/docker"), \
                patch.object(module.subprocess,"run",side_effect=fake_run):
            self.assertEqual(module.run_e2e(self.frontend,self.artifacts),7)
        self.assertEqual(len(calls),2)
        build,run=calls
        self.assertEqual(build[-1],str(self.frontend))
        self.assertIn("PLAYWRIGHT_VERSION=1.58.2",build)
        self.assertEqual(run[-1],image)
        self.assertEqual(run[run.index("--network")+1],"none")
        self.assertIn("--rm",run)
        self.assertIn("--init",run)
        self.assertEqual(run[run.index("--mount")+1],f"type=bind,source={self.artifacts},target=/reports")
        self.assertNotIn(str(self.frontend),run)
        self.assertNotIn("-p",run)
        self.assertTrue(self.artifacts.is_dir())

    def test_build_failure_never_runs_browser(self):
        with patch.object(module.shutil,"which",return_value="/fake/docker"), \
                patch.object(module.subprocess,"run",return_value=subprocess.CompletedProcess([],3)) as run:
            self.assertEqual(module.run_e2e(self.frontend,self.artifacts),3)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:2],["docker","build"])

    def test_missing_docker_is_not_skip(self):
        with patch.object(module.shutil,"which",return_value=None):
            with self.assertRaisesRegex(ValueError,"Docker CLI"):
                module.run_e2e(self.frontend,self.artifacts)
        self.assertFalse(self.artifacts.exists())


if __name__=="__main__":
    unittest.main()
