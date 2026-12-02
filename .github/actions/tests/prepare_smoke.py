import json
import os
import subprocess
from pathlib import Path

from test_publish import create_package


root = Path(os.environ["RUNNER_TEMP"]) / "packagecascade-publish-smoke"
root.mkdir()
repository = root / "repository"
remote = root / "remote.git"
feeds = [root / "feed-one", root / "feed-two"]
for feed in feeds:
    feed.mkdir()
subprocess.run(["git", "init", "--bare", str(remote)], check=True)
subprocess.run(["git", "init", str(repository)], check=True)
subprocess.run([
    "git", "-C", str(repository), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
    "commit", "--allow-empty", "-m", "Fixture",
], check=True)
subprocess.run(["git", "-C", str(repository), "tag", "Fixture-v1.0.0"], check=True)
subprocess.run(["git", "-C", str(repository), "remote", "add", "origin", str(remote)], check=True)
package = root / "Fixture.1.0.0.nupkg"
create_package(package, "Fixture")
result = root / "result.json"
result.write_text(json.dumps({"PackagePaths": [str(package)], "CreatedTags": ["Fixture-v1.0.0"]}))
with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as environment:
    environment.write(f"SMOKE_ROOT={root}\nSMOKE_REPOSITORY={repository}\nSMOKE_RESULT={result}\n")
    environment.write(f"SMOKE_FEEDS={json.dumps([{'source': str(feed)} for feed in feeds])}\n")
