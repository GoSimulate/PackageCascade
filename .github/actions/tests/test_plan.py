import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ACTION = Path(__file__).resolve().parents[1] / "plan/action.yml"
ACTION_SHELL = textwrap.dedent(ACTION.read_text().split("      run: |\n", 1)[1])
BASH = shutil.which("bash")


def shell_path(path: Path) -> str:
    if os.name == "nt":
        return subprocess.check_output([BASH, "-c", 'cygpath -u "$1"', "--", str(path)], text=True).strip()
    return str(path)


class PlanActionTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="plan action ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.fixture = self.root / "plan.json"
        self.output = self.root / "github-output"
        self.cli = self.root / "stub-cli"
        self.cli.write_text(textwrap.dedent('''\
            #!/usr/bin/env bash
            set -euo pipefail
            while [ "$#" -gt 0 ]; do
              if [ "$1" = --outfile ]; then
                cp "$PLAN_FIXTURE" "$2"
                exit 0
              fi
              shift
            done
            exit 2
            '''), newline="\n")
        curl = self.bin / "curl"
        curl.write_text(textwrap.dedent('''\
            #!/usr/bin/env bash
            set -euo pipefail
            while [ "$#" -gt 0 ]; do
              if [ "$1" = --output ]; then
                cp "$PLAN_STUB_EXECUTABLE" "$2"
                exit 0
              fi
              shift
            done
            exit 2
            '''), newline="\n")
        curl.chmod(0o755)

    def run_plan(self, document: str) -> subprocess.CompletedProcess[str]:
        self.fixture.write_text(document)
        return subprocess.run(
            [BASH, "-c", 'export PATH="$PLAN_TEST_BIN:$PATH"\n' + ACTION_SHELL], cwd=self.root, env=os.environ | {
                "PLAN_TEST_BIN": shell_path(self.bin),
                "RUNNER_OS": "Linux",
                "RUNNER_ARCH": "X64",
                "RUNNER_TEMP": shell_path(self.root),
                "GITHUB_OUTPUT": shell_path(self.output),
                "PACKAGECASCADE_VERSION": "v0.4.4",
                "PACKAGECASCADE_SOLUTION": "src/Fixture.slnx",
                "PACKAGECASCADE_REPOSITORY": "",
                "PACKAGECASCADE_CONFIGURATION": "",
                "PACKAGECASCADE_RELEASE_URL": "https://example.invalid/releases/download",
                "PLAN_STUB_EXECUTABLE": shell_path(self.cli),
                "PLAN_FIXTURE": shell_path(self.fixture),
            }, capture_output=True, text=True, timeout=10,
        )

    def read_outputs(self) -> dict[str, str]:
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines())

    def host_path(self, path: str) -> Path:
        if os.name == "nt":
            path = subprocess.check_output([BASH, "-c", 'cygpath -w "$1"', "--", path], text=True).strip()
        return Path(path)

    def test_nonempty_plan_sets_true_and_preserves_plan_path(self) -> None:
        document = {"Packages": [{"PackageId": "Fixture", "Version": "1.0.0"}]}
        result = self.run_plan(json.dumps(document))
        self.assertEqual(0, result.returncode, result.stderr)
        outputs = self.read_outputs()
        self.assertEqual("true", outputs["has-packages"])
        self.assertEqual(document, json.loads(self.host_path(outputs["plan-path"]).read_text()))

    def test_empty_plan_sets_false_without_failing(self) -> None:
        result = self.run_plan('{"Packages": []}')
        self.assertEqual(0, result.returncode, result.stderr)
        outputs = self.read_outputs()
        self.assertEqual("false", outputs["has-packages"])
        self.assertEqual({"Packages": []}, json.loads(self.host_path(outputs["plan-path"]).read_text()))

    def test_invalid_plan_fails_without_publishing_outputs(self) -> None:
        for document in ('not JSON', '{}', '{"Packages": null}', '{"Packages": {}}', '[]'):
            with self.subTest(document=document):
                result = self.run_plan(document)
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
