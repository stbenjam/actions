"""The requirement to install Harbor from.

    python3 -I harbor_package.py [--package REQ] [--version V] [--version-file FILE]

Prints the first of: --package, as it is; --version; the version file's
contents. A version is an exact Harbor release, installed as harbor==V, or a
Git requirement pinned to a full commit, git+https://HOST/PATH@<40-hex SHA>.
Exits 1 if there is none, or it is neither.
"""

import argparse
import re
import sys
from pathlib import Path

RELEASE = re.compile(r"[0-9][0-9A-Za-z.+!-]*")
GIT = re.compile(r"git\+https://[A-Za-z0-9.-]+(?::[0-9]+)?/[A-Za-z0-9._/-]+@[0-9a-f]{40}")


def requirement(package: str = "", version: str = "", version_file: Path | None = None) -> str:
    if package:
        if "\n" in package or "\r" in package:
            raise ValueError("harbor-package must be one line.")
        return package
    if not version and version_file is not None and version_file.is_file():
        version = version_file.read_text()
    version = version.strip()
    if RELEASE.fullmatch(version):
        return f"harbor=={version}"
    if GIT.fullmatch(version):
        return version
    raise ValueError(
        "Set the harbor-version input or .github/harbor-version to an exact Harbor "
        "version, or to git+https://...@<full commit SHA>."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", default="")
    parser.add_argument("--version", default="")
    parser.add_argument("--version-file", type=Path)
    args = parser.parse_args()
    try:
        print(requirement(args.package, args.version, args.version_file))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
