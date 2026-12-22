"""python -m compiler validate|build|check [--root DIR] [--out DIR]  (generated-layout.md, section 8)."""

from __future__ import annotations

import argparse
import pathlib
import sys

from .build import compare, generate, write
from .model import CompileError


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m compiler")
    parser.add_argument("command", choices=("validate", "build", "check"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--out", default=None, help="build: where to write (default <root>/generated)")
    parser.add_argument("--committed", default=None, help="check: the committed generated folder")
    args = parser.parse_args(argv)
    root = pathlib.Path(args.root)
    try:
        files = generate(root)
    except CompileError as error:
        print(error, file=sys.stderr)
        return 2
    if args.command == "validate":
        print(f"compiler: the sources are valid ({len(files)} files would be generated)")
        return 0
    if args.command == "build":
        out = pathlib.Path(args.out) if args.out else root / "generated"
        write(files, out)
        print(f"compiler: wrote {len(files)} files to {out}")
        return 0
    differ = compare(files, pathlib.Path(args.committed) if args.committed else root / "generated")
    for path in differ:
        print(f"differs: generated/{path}")
    if differ:
        print("compiler: generated/ is stale; write it again with the build command (compiler/README.md)")
        return 1
    print(f"compiler: generated/ is up to date ({len(files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
