import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "push-tags/push_tags.py"


class PushTagsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repository = self.root / "repository"
        self.remote = self.root / "remote.git"
        subprocess.run(["git", "init", "--bare", str(self.remote)], check=True, capture_output=True)
        subprocess.run(["git", "init", str(self.repository)], check=True, capture_output=True)
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("commit", "--allow-empty", "-m", "First")
        self.git("remote", "add", "release", str(self.remote))
        self.git("tag", "First-v1.0.0")
        self.git("tag", "Second-v1.0.0")
        self.git("tag", "Unrelated-v1.0.0")
        self.result = self.root / "result.json"
        self.result.write_text(json.dumps({"CreatedTags": ["First-v1.0.0", "Second-v1.0.0"]}))

    def git(self, *arguments: str) -> str:
        return subprocess.check_output(["git", "-C", str(self.repository), *arguments], text=True).strip()

    def remote_tags(self) -> list[str]:
        return subprocess.check_output([
            "git", "-C", str(self.remote), "tag", "--list",
        ], text=True).splitlines()

    def push(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["uv", "run", "--script", str(SCRIPT)], cwd=self.root,
            env=os.environ | {
                "PACKAGECASCADE_RESULT_PATH": str(self.result),
                "PACKAGECASCADE_REPOSITORY": str(self.repository),
                "PACKAGECASCADE_REMOTE": "release",
            }, capture_output=True, text=True, timeout=30,
        )

    def test_pushes_only_recorded_tags_to_selected_remote(self) -> None:
        result = self.push()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(["First-v1.0.0", "Second-v1.0.0"], self.remote_tags())

    def test_conflicting_remote_tag_rejects_the_entire_push(self) -> None:
        self.git("push", "release", "refs/tags/First-v1.0.0")
        self.git("commit", "--allow-empty", "-m", "Second")
        self.git("tag", "-f", "First-v1.0.0")

        result = self.push()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(["First-v1.0.0"], self.remote_tags())

    def test_follow_tags_setting_does_not_push_unrecorded_annotated_tags(self) -> None:
        self.git("config", "push.followTags", "true")
        self.git("tag", "-a", "Unrecorded-v1.0.0", "-m", "Unrecorded release")

        result = self.push()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(["First-v1.0.0", "Second-v1.0.0"], self.remote_tags())

    def test_invalid_tag_does_not_push_any_tags(self) -> None:
        self.result.write_text(json.dumps({"CreatedTags": ["First-v1.0.0", "invalid:tag"]}))

        result = self.push()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual([], self.remote_tags())

    def test_missing_local_tag_does_not_push_any_tags(self) -> None:
        self.git("tag", "-d", "Second-v1.0.0")

        result = self.push()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual([], self.remote_tags())

    def test_empty_tag_list_succeeds_without_pushing_other_local_tags(self) -> None:
        self.result.write_text('{"CreatedTags": []}')

        result = self.push()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([], self.remote_tags())

    def test_missing_tag_list_fails(self) -> None:
        self.result.write_text('{}')

        result = self.push()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual([], self.remote_tags())


if __name__ == "__main__":
    unittest.main()
