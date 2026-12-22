"""What is in the models volume. Used by real.sh; runs inside the model-fetch image.

It is handed to Python on standard input, so no folder is mounted:

    docker run --rm -i --network none --mount type=volume,source=<volume>,target=/models,readonly \
        <model-fetch image> python - <mode>  < services/model-fetch/checks/volume_state.py

Modes:
  list     one line per file: "<path> <bytes> <time of last change in ns>", sorted
  verify   read every file pinned in /app/pins.json again and compare size and SHA-256 with
           the pins; one line per file, then "verified <n> files <bytes> bytes". Exit code 1
           if a file is missing or differs. This does not use the code of the job.
"""

import hashlib
import json
import os
import sys

MODELS = "/models"
PINS = "/app/pins.json"
# Where the job puts the files (the defaults of MODEL_LLM_TARGET and MODEL_EMBED_TARGET).
FOLDERS = {
    "Qwen/Qwen3-4B-GGUF": "llm",
    "BAAI/bge-small-en-v1.5": "embedding/bge-small-en-v1.5",
}


def listing() -> int:
    lines = []
    for folder, _, names in os.walk(MODELS):
        for name in names:
            path = os.path.join(folder, name)
            state = os.lstat(path)
            lines.append(f"{os.path.relpath(path, MODELS)} {state.st_size} {state.st_mtime_ns}")
    print("\n".join(sorted(lines)))
    return 0


def verify() -> int:
    with open(PINS, encoding="utf-8") as handle:
        models = json.load(handle)["models"]
    wrong = 0
    files = 0
    total = 0
    for model in models:
        for entry in model["files"]:
            relative = f"{FOLDERS[model['repo']]}/{entry['path']}"
            path = os.path.join(MODELS, relative)
            if not os.path.isfile(path) or os.path.islink(path):
                print(f"missing   {relative}")
                wrong += 1
                continue
            digest = hashlib.sha256()
            size = 0
            with open(path, "rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
            if size != entry["bytes"] or digest.hexdigest() != entry["sha256"]:
                print(f"differs   {relative} ({size} bytes, pinned {entry['bytes']})")
                wrong += 1
                continue
            print(f"same      {relative} {size}")
            files += 1
            total += size
    print(f"verified {files} files {total} bytes")
    return 1 if wrong else 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "list"
    sys.exit(verify() if mode == "verify" else listing())
