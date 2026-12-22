"""Contract tests: do not download an image or start a real Docker engine."""
import json
import os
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

    def test_compose_uses_exact_version_and_private_reports(self):
        with patch.object(module.shutil,"which",return_value="/fake/docker"), \
                patch.dict(os.environ,{"PLAYWRIGHT_VERSION":"9.9.9","E2E_ARTIFACTS":"/wrong"}), \
                patch.object(module.subprocess,"run",return_value=subprocess.CompletedProcess([],7)) as run:
            self.assertEqual(module.run_e2e(self.frontend,self.artifacts),7)
        run.assert_called_once()
        command=run.call_args.args[0]
        self.assertEqual(command[:2],["docker","compose"])
        self.assertEqual(command[command.index("--file")+1],str(self.root/"compose.yaml"))
        self.assertEqual(command[command.index("--progress")+1],"plain")
        self.assertEqual(command[-1],"svelte-e2e")
        self.assertIn("run",command)
        self.assertIn("--rm",command)
        self.assertIn("--build",command)
        self.assertIn("--no-deps",command)
        self.assertIn("-T",command)
        self.assertNotIn("--service-ports",command)
        self.assertNotIn("--remove-orphans",command)
        env=run.call_args.kwargs["env"]
        self.assertEqual(env["PLAYWRIGHT_VERSION"],"1.58.2")
        self.assertEqual(env["E2E_ARTIFACTS"],str(self.artifacts))
        self.assertEqual(env["COMPOSE_BAKE"],"false")
        self.assertTrue(self.artifacts.is_dir())

    def test_compose_failure_is_returned_without_local_fallback(self):
        with patch.object(module.shutil,"which",return_value="/fake/docker"), \
                patch.object(module.subprocess,"run",return_value=subprocess.CompletedProcess([],3)) as run:
            self.assertEqual(module.run_e2e(self.frontend,self.artifacts),3)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:2],["docker","compose"])

    def test_interrupt_removes_only_own_one_off_container(self):
        with patch.object(module.shutil,"which",return_value="/fake/docker"), \
                patch.object(module.subprocess,"run",side_effect=[
                    KeyboardInterrupt(),subprocess.CompletedProcess([],0)]) as run:
            with self.assertRaises(KeyboardInterrupt):
                module.run_e2e(self.frontend,self.artifacts)
        self.assertEqual(run.call_count,2)
        command=run.call_args_list[0].args[0]
        name=command[command.index("--name")+1]
        self.assertEqual(run.call_args_list[1].args[0],["docker","rm","-f",name])

    def test_checkout_projects_are_distinct(self):
        first=module.compose_command(self.frontend,"one")
        second=module.compose_command(self.root/"other"/"web-svelte","two")
        self.assertNotEqual(first[first.index("--project-name")+1],second[second.index("--project-name")+1])

    def test_compose_and_dockerfile_keep_browser_isolated_and_lightweight(self):
        compose=(module.ROOT/"compose.yaml").read_text()
        self.assertIn("network_mode: none",compose)
        self.assertIn("init: true",compose)
        self.assertIn("shm_size: 1gb",compose)
        self.assertIn("context: ./web-svelte",compose)
        self.assertIn("target: /reports",compose)
        self.assertEqual(compose.count("target:"),1)
        self.assertNotIn("ports:",compose)
        self.assertNotIn("privileged:",compose)
        self.assertNotIn("env_file:",compose)
        dockerfile=(module.ROOT/"web-svelte/Dockerfile.e2e").read_text()
        self.assertIn("FROM node:22-bookworm-slim",dockerfile)
        self.assertIn("playwright install --with-deps --only-shell chromium",dockerfile)
        self.assertNotIn("mcr.microsoft.com/playwright",dockerfile)
        self.assertLess(dockerfile.index("playwright install"),dockerfile.index("COPY . ."))
        self.assertIn('"300s"',dockerfile)

    def test_missing_docker_is_not_skip(self):
        with patch.object(module.shutil,"which",return_value=None):
            with self.assertRaisesRegex(ValueError,"Docker CLI"):
                module.run_e2e(self.frontend,self.artifacts)
        self.assertFalse(self.artifacts.exists())


if __name__=="__main__":
    unittest.main()
