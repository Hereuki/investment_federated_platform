"""python -m compiler validate|build|check|explain (generated-layout.md, section 8).

  validate [--root DIR]               checks the source files only            0 ok, 2 errors
  build [--root DIR] [--out DIR] [--translate [--translator URL]]
                                      validates, then writes generated/       0 ok, 2 errors
                                      (--translate: translated_sql made again by Ontop through
                                      the translator, compiler/README.md)
  check [--root DIR] [--committed DIR]
                                      generates in memory and compares with   0 identical,
                                      the committed generated/                1 differences, 2 errors
  explain <generated path> [--root DIR]
                                      which source files a generated file     0
                                      comes from
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

from .build import compare, generate, validate, write
from .common import CompileError


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m compiler", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("validate", "build", "check", "explain"))
    parser.add_argument("path", nargs="?", help="explain: a path under generated/")
    parser.add_argument("--root", default=".", help="the repository root (default: the current folder)")
    parser.add_argument("--out", default=None, help="build: where to write (default <root>/generated)")
    parser.add_argument("--committed", default=None, help="check: the committed generated/ (default <root>/generated)")
    parser.add_argument("--translate", action="store_true",
                        help="build: make translated_sql of every graph template again with Ontop (needs the translator)")
    parser.add_argument("--translator", default=None,
                        help="build --translate: the translator's address (default $IFP_TRANSLATOR_URL or "
                             "http://translator:8000)")
    args = parser.parse_args(argv)
    root = pathlib.Path(args.root)

    if args.translate and args.command != "build":
        print("compiler: --translate is an option of build only. Nothing was written.", file=sys.stderr)
        return 2
    translator = None
    if args.translate:
        translator = args.translator or os.environ.get("IFP_TRANSLATOR_URL") or "http://translator:8000"
    try:
        if args.command == "validate":
            sources = validate(root)
            print(f"compiler: the sources are valid ({len(sources.contracts)} contracts, "
                  f"{len(sources.products)} data products, ontology {sources.ontology.version})")
            return 0
        result = generate(root, translator)
    except CompileError as error:
        for problem in error.problems:
            print(problem, file=sys.stderr)
        print(f"compiler: {len(error.problems)} error(s); nothing was written", file=sys.stderr)
        return 2

    for note in result.notes:
        print(note, file=sys.stderr)
    if args.command == "build":
        out = pathlib.Path(args.out) if args.out else root / "generated"
        removed = write(result.files, out)
        for path in removed:
            print(f"removed: generated/{path}")
        print(f"compiler: wrote {len(result.files)} files to {out.as_posix()}")
        return 0
    if args.command == "explain":
        path = (args.path or "").replace("\\", "/").removeprefix("generated/")
        if path not in result.origins:
            print(f"compiler: generated/{path} is not a file the compiler writes", file=sys.stderr)
            return 2
        print(f"generated/{path} comes from:")
        for origin in result.origins[path]:
            print(f"  {origin}")
        return 0
    committed = pathlib.Path(args.committed) if args.committed else root / "generated"
    differ = compare(result.files, committed)
    for path in differ:
        print(f"differs: generated/{path}")
    if differ:
        print("compiler: generated/ is not current; write it again with "
              "docker compose -f tools/compose.tools.yaml run --rm compiler build (compiler/README.md)")
        return 1
    print(f"compiler: generated/ is current ({len(result.files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
