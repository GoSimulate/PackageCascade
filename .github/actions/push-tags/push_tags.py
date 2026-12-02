# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///

import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    result = json.loads(Path(os.environ["PACKAGECASCADE_RESULT_PATH"]).read_text(encoding="utf-8"))
    tags = result.get("CreatedTags") if isinstance(result, dict) else None
    if not isinstance(tags, list) or not all(isinstance(tag, str) and tag for tag in tags):
        raise ValueError("Apply result must contain a CreatedTags list of tag names")
    if not tags:
        print("No tags to push.")
        return 0
    repository = os.environ["PACKAGECASCADE_REPOSITORY"]
    refs = []
    for tag in tags:
        ref = f"refs/tags/{tag}"
        if subprocess.run(["git", "check-ref-format", ref], check=False).returncode:
            raise ValueError("Apply result contains an invalid tag name")
        refs.append(f"{ref}:{ref}")
    return subprocess.run([
        "git", "-C", repository, "push", "--atomic", "--no-follow-tags",
        "--", os.environ["PACKAGECASCADE_REMOTE"], *refs,
    ], check=False).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
