import argparse
import os
import subprocess
from urllib.parse import quote

from scripts.ci.github import GitHub, output


def validate_tag() -> None:
    event = os.environ["EVENT_NAME"]
    if event == "workflow_dispatch":
        if os.environ["EVENT_REF"] != "refs/heads/master":
            raise ValueError("Run manual releases from the master branch")
        tag = os.environ["INPUT_TAG"]
    elif event == "push":
        tag = os.environ["PUSH_TAG"]
    else:
        raise ValueError("Unsupported release event")
    if not tag.startswith("v"):
        raise ValueError("Release tag must be a valid v-prefixed Git tag")
    try:
        subprocess.run(["git", "check-ref-format", f"refs/tags/{tag}"], check=True, capture_output=True)
    except subprocess.CalledProcessError:
        raise ValueError("Release tag must be a valid v-prefixed Git tag") from None
    output("tag_name", tag)


def publish(github: GitHub, tag: str) -> None:
    release = github.repo(f"releases/tags/{quote(tag, safe='')}")
    if release["tag_name"] != tag or type(release["id"]) is not int or release["id"] < 1:
        raise ValueError("Release identity does not match the requested tag")
    github.repo(f"releases/{release['id']}", "PATCH", {"draft": False})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["validate-tag", "publish"])
    if parser.parse_args().command == "validate-tag":
        validate_tag()
    else:
        publish(GitHub(), os.environ["TAG_NAME"])


if __name__ == "__main__":
    main()
