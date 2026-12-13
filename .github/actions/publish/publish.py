# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.4"]
# ///

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Feed:
    source: str
    api_key: str


def read_feeds(value: str) -> list[Feed]:
    try:
        entries = yaml.safe_load(value)
    except yaml.YAMLError:
        # Parser errors can include the input, which contains credentials.
        raise ValueError("feeds must be a valid YAML list") from None
    if not isinstance(entries, list) or not entries:
        raise ValueError("feeds must be a non-empty YAML list")
    feeds = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {"source", "api-key"}:
            raise ValueError("Each feed must contain source and an optional api-key")
        source, api_key = entry.get("source"), entry.get("api-key", "")
        if not isinstance(source, str) or not source.strip() or not isinstance(api_key, str):
            raise ValueError("Feed source must be a non-empty string and api-key must be a string")
        feeds.append(Feed(source, api_key))
    return feeds


def read_packages(path: Path) -> list[Path]:
    result = json.loads(path.read_text(encoding="utf-8"))
    paths = result.get("PackagePaths") if isinstance(result, dict) else None
    if not isinstance(paths, list) or not all(isinstance(item, str) and item for item in paths):
        raise ValueError("Apply result must contain a PackagePaths list of file paths")
    packages = [Path(item).resolve() for item in paths if item.lower().endswith(".nupkg")]
    if paths and not packages:
        raise ValueError("Apply result contains no package archives")
    if not all(package.is_file() for package in packages):
        raise ValueError("An apply result package archive is missing")
    return packages


def read_sign_command(value: str) -> list[str]:
    if not value.strip():
        return []
    try:
        command = yaml.safe_load(value)
    except yaml.YAMLError:
        # Signing arguments can contain credentials; do not include parser diagnostics.
        raise ValueError("sign-command must be a valid YAML argument list") from None
    if (not isinstance(command, list) or not command
            or not all(isinstance(argument, str) for argument in command)
            or not command[0].strip()):
        raise ValueError("sign-command must be a non-empty list of strings with a non-empty executable")
    return command


def main() -> int:
    feeds = read_feeds(os.environ["PACKAGECASCADE_FEEDS"])
    packages = read_packages(Path(os.environ["PACKAGECASCADE_RESULT_PATH"]))
    sign_command = read_sign_command(os.environ.get("PACKAGECASCADE_SIGN_COMMAND", ""))
    skip_duplicate = os.environ["PACKAGECASCADE_SKIP_DUPLICATE"]
    if skip_duplicate not in {"true", "false"}:
        raise ValueError("skip-duplicate must be true or false")
    fail_on_nothing = os.environ["PACKAGECASCADE_FAIL_ON_NOTHING_TO_PUBLISH"]
    if fail_on_nothing not in {"true", "false"}:
        raise ValueError("FailOnNothingToPublish must be true or false")
    if not packages:
        print("No packages to publish.")
        return int(fail_on_nothing == "true")
    for feed in feeds:
        if feed.api_key and os.environ.get("GITHUB_ACTIONS") == "true":
            masked = feed.api_key.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::add-mask::{masked}", flush=True)
    if sign_command:
        for package in packages:
            result = subprocess.run([*sign_command, str(package)], check=False)
            if result.returncode:
                return result.returncode
            result = subprocess.run(["dotnet", "nuget", "verify", str(package), "--all"], check=False)
            if result.returncode:
                return result.returncode
    for feed in feeds:
        for package in packages:
            command = ["dotnet", "nuget", "push", str(package), "--source", feed.source]
            if feed.api_key:
                command.extend(["--api-key", feed.api_key])
            if skip_duplicate == "true":
                command.append("--skip-duplicate")
            result = subprocess.run(command, check=False)
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
