import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

from signing_certificate import signing_command


SCRIPT = Path(__file__).resolve().parents[1] / "publish/publish.py"


def create_package(path: Path, name: str) -> None:
    with ZipFile(path, "w") as archive:
        archive.writestr(f"{name}.nuspec", f'''<?xml version="1.0"?>
<package><metadata><id>{name}</id><version>1.0.0</version>
<authors>Fixture</authors><description>Local test package</description>
</metadata></package>''')
        archive.writestr("lib/netstandard2.0/_._", "")


class FeedServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FeedHandler)
        self.uploads: list[tuple[str, str, bytes]] = []
        self.responses: dict[str, int] = {}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class FeedHandler(BaseHTTPRequestHandler):
    server: FeedServer

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        feed = self.path.split("/")[1]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "version": "3.0.0",
            "resources": [
                {"@id": f"{self.server.url}/{feed}/push", "@type": "PackagePublish/2.0.0"},
                {"@id": f"{self.server.url}/{feed}/symbols", "@type": "SymbolPackagePublish/4.9.0"},
            ],
        }).encode())

    def do_PUT(self) -> None:
        if self.headers.get("Transfer-Encoding") == "chunked":
            chunks = []
            while size := int(self.rfile.readline().split(b";", 1)[0], 16):
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)
            self.rfile.readline()
            body = b"".join(chunks)
        else:
            body = self.rfile.read(int(self.headers["Content-Length"]))
        path = self.path.rstrip("/")
        self.server.uploads.append((path, self.headers.get("X-NuGet-ApiKey", ""), body))
        self.send_response(self.server.responses.get(path, 201))
        self.end_headers()


class PublishTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.packages = [self.root / "First.1.0.0.nupkg", self.root / "Second.1.0.0.nupkg"]
        for path, name in zip(self.packages, ("First", "Second")):
            create_package(path, name)
        self.result = self.root / "result.json"
        self.result.write_text(json.dumps({
            "PackagePaths": [str(path) for path in self.packages] + [str(self.root / "First.1.0.0.snupkg")],
            "CreatedTags": ["First-v1.0.0", "Second-v1.0.0"],
        }))
        self.server = FeedServer()
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.feeds = [
            {"source": f"{self.server.url}/one/index.json", "api-key": "first-fixture-key"},
            {"source": f"{self.server.url}/two/index.json", "api-key": "second-fixture-key"},
        ]
        sources = "".join(
            f'<add key="feed{index}" value="{feed["source"]}" allowInsecureConnections="true" />'
            for index, feed in enumerate(self.feeds)
        )
        (self.root / "NuGet.Config").write_text(
            f'<configuration><packageSources><clear />{sources}</packageSources></configuration>'
        )

    def publish(
        self, feeds: str | None = None, skip_duplicate: str = "true", fail_on_nothing: str = "false",
        sign_command: str = "",
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["uv", "run", "--script", str(SCRIPT)], cwd=self.root,
            env=os.environ | {
                "PACKAGECASCADE_RESULT_PATH": str(self.result),
                "PACKAGECASCADE_FEEDS": json.dumps(self.feeds) if feeds is None else feeds,
                "PACKAGECASCADE_SIGN_COMMAND": sign_command,
                "PACKAGECASCADE_SKIP_DUPLICATE": skip_duplicate,
                "PACKAGECASCADE_FAIL_ON_NOTHING_TO_PUBLISH": fail_on_nothing,
                "GITHUB_ACTIONS": "false",
            }, capture_output=True, text=True, timeout=60,
        )

    def test_publishes_only_result_packages_to_each_feed_with_its_key(self) -> None:
        create_package(self.root / "Unrelated.1.0.0.nupkg", "Unrelated")
        feeds = "\n".join(f'- source: "{feed["source"]}"\n  api-key: {feed["api-key"]}' for feed in self.feeds)

        result = self.publish(feeds)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual([
            ("/one/push", "first-fixture-key"), ("/one/push", "first-fixture-key"),
            ("/two/push", "second-fixture-key"), ("/two/push", "second-fixture-key"),
        ], [(path, key) for path, key, _ in self.server.uploads])
        for (_, _, body), package in zip(self.server.uploads, self.packages * 2):
            self.assertIn(package.read_bytes(), body)
        self.assertNotIn("fixture-key", result.stdout + result.stderr)

    def test_publishes_companion_symbols_to_each_feed(self) -> None:
        symbols = self.root / "First.1.0.0.snupkg"
        create_package(symbols, "First")
        with ZipFile(symbols, "a") as archive:
            archive.writestr("lib/netstandard2.0/First.pdb", b"symbol-fixture")

        result = self.publish()

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        uploads = [(path, key, body) for path, key, body in self.server.uploads if path.endswith("/symbols")]
        self.assertEqual([
            ("/one/symbols", "first-fixture-key"),
            ("/two/symbols", "second-fixture-key"),
        ], [(path, key) for path, key, _ in uploads])
        for _, _, body in uploads:
            self.assertIn(symbols.read_bytes(), body)

    def test_invalid_sign_command_fails_before_any_upload_without_echoing_arguments(self) -> None:
        for command in ("[]", '["tool", 123]', '["", "hidden-signing-secret"]',
                        '["tool", "hidden-signing-secret"', "tool --password hidden-signing-secret"):
            with self.subTest(command=command):
                result = self.publish(sign_command=command)

                self.assertNotEqual(0, result.returncode)
                self.assertEqual([], self.server.uploads)
                self.assertNotIn("hidden-signing-secret", result.stdout + result.stderr)

    def test_failed_signing_hook_stops_before_any_upload(self) -> None:
        script = self.root / "failing signer.py"
        script.write_text("import sys\nraise SystemExit(7)\n")

        result = self.publish(sign_command=json.dumps([sys.executable, str(script)]))

        self.assertEqual(7, result.returncode, result.stdout + result.stderr)
        self.assertEqual([], self.server.uploads)

    def test_successful_hook_without_a_signature_is_rejected_before_any_upload(self) -> None:
        script = self.root / "unsigned signer.py"
        script.write_text("import sys\nraise SystemExit(0)\n")

        result = self.publish(sign_command=json.dumps([sys.executable, str(script)]))

        self.assertNotEqual(0, result.returncode)
        self.assertIn("NU3004", result.stdout + result.stderr)
        self.assertEqual([], self.server.uploads)

    @unittest.skipUnless(sys.platform == "win32", "Uses a temporary Windows certificate trust store entry")
    def test_signs_and_verifies_real_packages_before_publishing_to_each_feed(self) -> None:
        with signing_command(self.root) as command:
            result = self.publish(sign_command=json.dumps(command))

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(4, len(self.server.uploads))
        for package in self.packages:
            with ZipFile(package) as archive:
                self.assertIn(".signature.p7s", archive.namelist())
        for (_, _, body), package in zip(self.server.uploads, self.packages * 2):
            self.assertIn(package.read_bytes(), body)

    @unittest.skipUnless(sys.platform == "win32", "Uses a temporary Windows certificate trust store entry")
    def test_later_signing_failure_prevents_upload_of_already_signed_packages(self) -> None:
        self.packages[1].write_bytes(b"invalid package archive")

        with signing_command(self.root) as command:
            result = self.publish(sign_command=json.dumps(command))

        self.assertNotEqual(0, result.returncode)
        with ZipFile(self.packages[0]) as archive:
            self.assertIn(".signature.p7s", archive.namelist())
        self.assertEqual([], self.server.uploads)

    def test_feed_failure_stops_before_later_feeds(self) -> None:
        self.server.responses["/one/push"] = 403

        result = self.publish()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(["/one/push"], [path for path, _, _ in self.server.uploads])
        self.assertNotIn("fixture-key", result.stdout + result.stderr)

    def test_duplicate_versions_are_skipped_by_default(self) -> None:
        self.server.responses["/one/push"] = 409

        result = self.publish()

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(4, len(self.server.uploads))

    def test_duplicate_versions_can_fail_the_action(self) -> None:
        self.server.responses["/one/push"] = 409

        result = self.publish(skip_duplicate="false")

        self.assertNotEqual(0, result.returncode)
        self.assertEqual(1, len(self.server.uploads))

    def test_invalid_feed_list_fails_before_any_upload(self) -> None:
        for invalid in ("[]", '[{"source": "valid"}, {"api-key": "hidden-fixture-key"}]', 'source: "hidden-fixture-key'):
            with self.subTest(feeds=invalid):
                result = self.publish(invalid)

                self.assertNotEqual(0, result.returncode)
                self.assertEqual([], self.server.uploads)
                self.assertNotIn("hidden-fixture-key", result.stdout + result.stderr)

    def test_missing_package_fails_before_any_upload(self) -> None:
        self.packages[1].unlink()

        result = self.publish()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual([], self.server.uploads)

    def test_empty_package_list_succeeds_without_uploads(self) -> None:
        self.result.write_text('{"PackagePaths": [], "CreatedTags": []}')

        result = self.publish()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([], self.server.uploads)
        self.assertIn("No packages to publish.", result.stdout)

    def test_empty_package_list_can_fail_without_uploads(self) -> None:
        self.result.write_text('{"PackagePaths": [], "CreatedTags": []}')

        result = self.publish(fail_on_nothing="true")

        self.assertEqual(1, result.returncode)
        self.assertEqual([], self.server.uploads)
        self.assertIn("No packages to publish.", result.stdout)

    def test_missing_package_list_fails(self) -> None:
        self.result.write_text('{}')

        result = self.publish()

        self.assertNotEqual(0, result.returncode)
        self.assertEqual([], self.server.uploads)


if __name__ == "__main__":
    unittest.main()
