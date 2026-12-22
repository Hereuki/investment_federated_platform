"""Cases of model-fetch. The numbers in the test names are the case numbers of TESTPLAN.md.
TESTPLAN.md also says which of them cover the cases JMF-01 to JMF-07 of
docs/test-plans/job-model-fetch.md.

Every download in these tests goes to the small server of conftest.py on 127.0.0.1.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys

import pytest

from app import fetch, pins
from app.__main__ import EXIT_CHECKSUM, EXIT_NOT_DOWNLOADED, EXIT_VOLUME, PINS_FILE, Settings, run
from conftest import EMBED_REPO, FILES, LLM_FILE, LLM_REPO, REVISION_EMBED, REVISION_LLM

# The values of docs/contracts/topology.yaml, service model-fetch.
CONTRACT_ENV = {
    "IFP_CELL": "global",
    "IFP_REGION": "GLOBAL",
    "IFP_SERVICE": "model-fetch",
    "MODEL_LLM_REPO": "Qwen/Qwen3-4B-GGUF",
    "MODEL_LLM_FILE": "Qwen3-4B-Q4_K_M.gguf",
    "MODEL_LLM_TARGET": "/models/llm/Qwen3-4B-Q4_K_M.gguf",
    "MODEL_EMBED_REPO": "BAAI/bge-small-en-v1.5",
    "MODEL_EMBED_TARGET": "/models/embedding/bge-small-en-v1.5",
    "MODEL_FETCH_BASE_URL": "https://huggingface.co",
}

LLM_DATA = FILES[(LLM_REPO, REVISION_LLM, LLM_FILE)]
LLM_PATH = f"/{LLM_REPO}/resolve/{REVISION_LLM}/{LLM_FILE}"
NO_SLEEP = {"sleep": lambda seconds: None}
NOTICE_FILE = "/app/THIRD-PARTY-MODELS.md"  # copied into the test stage by the Dockerfile


def log_lines(text):
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def settings(site, models, **changes):
    values = {
        "ifp_cell": "global",
        "ifp_region": "GLOBAL",
        "ifp_service": "model-fetch",
        "model_llm_repo": LLM_REPO,
        "model_llm_file": LLM_FILE,
        "model_llm_target": os.path.join(models, "llm", LLM_FILE),
        "model_embed_repo": EMBED_REPO,
        "model_embed_target": os.path.join(models, "embedding", "tiny-embed"),
        "model_fetch_base_url": site.base_url,
    }
    values.update(changes)
    return Settings(**values)


def go(site, models, lock_file, **changes):
    return run(settings(site, models, **changes), models, lock_file, **NO_SLEEP)


def tree(models):
    found = {}
    for folder, _, names in os.walk(models):
        for name in names:
            found[os.path.relpath(os.path.join(folder, name), models)] = True
    return sorted(found)


EXPECTED_TREE = sorted([
    ".complete",
    "checksums.json",
    "embedding/tiny-embed/config.json",
    "embedding/tiny-embed/empty.txt",
    "embedding/tiny-embed/onnx/model.onnx",
    "embedding/tiny-embed/tokenizer.json",
    f"llm/{LLM_FILE}",
])


def run_job(env):
    environment = {"PATH": os.environ["PATH"], "HOME": "/tmp"}
    environment.update(env)
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


# ---- what it must do

def test_01_the_pins_file_of_the_image_pins_the_two_models_of_the_contract():
    with open(PINS_FILE, encoding="utf-8") as handle:
        text = handle.read()
    assert "<" not in text and ">" not in text  # real values, no placeholder of the contract
    assert json.loads(text)["pins_version"] == 1
    pinned = pins.load_pins(PINS_FILE)
    wanted = pins.wanted_files(
        pinned, "/models",
        CONTRACT_ENV["MODEL_LLM_REPO"], CONTRACT_ENV["MODEL_LLM_FILE"], CONTRACT_ENV["MODEL_LLM_TARGET"],
        CONTRACT_ENV["MODEL_EMBED_REPO"], CONTRACT_ENV["MODEL_EMBED_TARGET"],
    )
    paths = {item.relative for item in wanted}
    assert "llm/Qwen3-4B-Q4_K_M.gguf" in paths
    embedding = (
        "config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "vocab.txt",
        "modules.json", "1_Pooling/config.json", "onnx/model.onnx",
    )  # the file list of docs/contracts/api/jobs.md, section 4
    assert paths == {"llm/Qwen3-4B-Q4_K_M.gguf"} | {f"embedding/bge-small-en-v1.5/{name}" for name in embedding}
    llm = next(item for item in wanted if item.relative.startswith("llm/"))
    assert llm.pinned.size == 2497280256
    assert fetch.url_of(CONTRACT_ENV["MODEL_FETCH_BASE_URL"], llm.pinned) == (
        "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/"
        "bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf"
    )
    # Every entry: repository name, file name, size, checksum and licence (JMF-07).
    for item in wanted:
        entry = item.pinned
        assert entry.repo and entry.name and len(entry.revision) == 40 and len(entry.sha256) == 64
        assert isinstance(entry.size, int) and entry.size > 0
    assert {item.pinned.repo: item.pinned.licence for item in wanted} == {
        "Qwen/Qwen3-4B-GGUF": "Apache-2.0",
        "BAAI/bge-small-en-v1.5": "MIT",
    }
    assert set(pinned) == {"Qwen/Qwen3-4B-GGUF", "BAAI/bge-small-en-v1.5"}  # nothing else is pinned


def test_02_a_first_run_downloads_every_file_to_its_place(site, models, lock_file):
    assert go(site, models, lock_file) == 0
    assert tree(models) == EXPECTED_TREE
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA
    with open(os.path.join(models, "embedding/tiny-embed/onnx/model.onnx"), "rb") as handle:
        assert handle.read() == FILES[(EMBED_REPO, REVISION_EMBED, "onnx/model.onnx")]
    assert os.path.getsize(os.path.join(models, "embedding/tiny-embed/empty.txt")) == 0
    assert len(site.requests) == 5 and all(header is None for _, header in site.requests)
    for relative in EXPECTED_TREE:
        assert stat.S_IMODE(os.lstat(os.path.join(models, relative)).st_mode) == 0o644, relative


def test_03_every_request_names_the_pinned_revision(site, models, lock_file):
    assert go(site, models, lock_file) == 0
    for path, _ in site.requests:
        assert f"/resolve/{REVISION_LLM}/" in path or f"/resolve/{REVISION_EMBED}/" in path
        assert "/main/" not in path


def test_04_checksums_json_and_complete_say_what_is_there(site, models, lock_file):
    assert go(site, models, lock_file) == 0
    with open(os.path.join(models, "checksums.json"), encoding="utf-8") as handle:
        checksums = json.load(handle)
    assert set(checksums) == {"verified_at", "files"}
    assert len(checksums["verified_at"]) == 20 and checksums["verified_at"].endswith("Z")
    assert [entry["path"] for entry in checksums["files"]] == [p for p in EXPECTED_TREE if "/" in p]
    for entry in checksums["files"]:
        with open(os.path.join(models, entry["path"]), "rb") as handle:
            data = handle.read()
        assert entry["sha256"] == hashlib.sha256(data).hexdigest() and entry["bytes"] == len(data)
        assert set(entry) == {"path", "repo", "revision", "bytes", "sha256"}
        assert len(entry["revision"]) == 40 and entry["repo"] in (LLM_REPO, EMBED_REPO)
    with open(os.path.join(models, ".complete"), encoding="utf-8") as handle:
        marker = json.load(handle)
    with open(lock_file, "rb") as handle:
        assert marker == {"complete": True, "pins_sha256": hashlib.sha256(handle.read()).hexdigest()}
    assert os.lstat(os.path.join(models, ".complete")).st_mtime_ns >= os.lstat(
        os.path.join(models, "checksums.json")).st_mtime_ns


def test_05_a_second_run_uses_no_network_and_changes_nothing(site, models, lock_file, capsys):
    assert go(site, models, lock_file) == 0
    before = {relative: os.lstat(os.path.join(models, relative)).st_mtime_ns for relative in tree(models)}
    site.requests.clear()
    capsys.readouterr()
    assert go(site, models, lock_file, model_fetch_base_url="http://127.0.0.1:9") == 0  # nothing listens there
    assert site.requests == []
    assert {relative: os.lstat(os.path.join(models, relative)).st_mtime_ns for relative in tree(models)} == before
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["event"] == "already_complete"


def test_06_a_partial_file_is_continued_not_started_again(site, models, lock_file):
    os.makedirs(os.path.join(models, "llm"))
    with open(os.path.join(models, "llm", LLM_FILE + ".part"), "wb") as handle:
        handle.write(LLM_DATA[:1_000_000])
    assert go(site, models, lock_file) == 0
    assert (LLM_PATH, "bytes=1000000-") in site.requests
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA
    assert tree(models) == EXPECTED_TREE  # the .part file is gone


def test_07_a_broken_connection_is_continued_with_range(site, models, lock_file):
    site.rules[LLM_FILE] = {"drop_after": 1_500_000, "times": 2}
    assert go(site, models, lock_file) == 0
    ranges = [header for path, header in site.requests if path == LLM_PATH]
    assert ranges[0] is None and len(ranges) >= 2
    assert all(header and header.startswith("bytes=") for header in ranges[1:])
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA


def test_08_a_server_without_range_support_still_gives_the_right_file(site, models, lock_file):
    site.rules[LLM_FILE] = {"ignore_range": True}
    os.makedirs(os.path.join(models, "llm"))
    with open(os.path.join(models, "llm", LLM_FILE + ".part"), "wb") as handle:
        handle.write(LLM_DATA[:500_000])
    assert go(site, models, lock_file) == 0
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA


def test_09_a_redirect_to_another_address_is_followed(site, models, lock_file):
    site.rules[LLM_FILE] = {"redirect": True}
    assert go(site, models, lock_file) == 0
    assert ("/cdn" + LLM_PATH, None) in site.requests
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA


def test_10_a_right_file_already_there_is_kept_and_only_the_rest_is_fetched(site, models, lock_file):
    os.makedirs(os.path.join(models, "llm"))
    with open(os.path.join(models, "llm", LLM_FILE), "wb") as handle:
        handle.write(LLM_DATA)
    before = os.lstat(os.path.join(models, "llm", LLM_FILE)).st_mtime_ns
    assert go(site, models, lock_file) == 0
    assert all(path != LLM_PATH for path, _ in site.requests) and len(site.requests) == 4
    assert os.lstat(os.path.join(models, "llm", LLM_FILE)).st_mtime_ns == before
    assert tree(models) == EXPECTED_TREE


@pytest.mark.parametrize("damage", ["same size, other bytes", "shorter"])
def test_11_a_damaged_file_is_fetched_again(site, models, lock_file, damage):
    assert go(site, models, lock_file) == 0
    target = os.path.join(models, "llm", LLM_FILE)
    with open(target, "wb") as handle:
        handle.write(b"x" * len(LLM_DATA) if damage.startswith("same") else LLM_DATA[:1000])
    os.unlink(os.path.join(models, ".complete"))  # with the marker the job does not look at all
    site.requests.clear()
    assert go(site, models, lock_file) == 0
    assert [path for path, _ in site.requests] == [LLM_PATH]
    with open(target, "rb") as handle:
        assert handle.read() == LLM_DATA


def test_12_short_server_errors_are_tried_again(site, models, lock_file):
    site.rules[LLM_FILE] = {"status": 503, "times": 2}
    assert go(site, models, lock_file) == 0
    assert sum(1 for path, _ in site.requests if path == LLM_PATH) == 3


def test_13_complete_is_written_only_when_every_file_is_there(site, models, lock_file):
    assert go(site, models, lock_file) == 0
    os.unlink(os.path.join(models, "llm", LLM_FILE))
    site.rules[LLM_FILE] = {"status": 404}
    os.unlink(os.path.join(models, ".complete"))
    assert go(site, models, lock_file) == EXIT_NOT_DOWNLOADED
    assert not os.path.exists(os.path.join(models, ".complete"))
    site.rules.clear()
    assert go(site, models, lock_file) == 0
    assert os.path.exists(os.path.join(models, ".complete"))


def test_14_changed_pins_are_not_taken_for_complete(site, models, lock_file):
    assert go(site, models, lock_file) == 0
    site.requests.clear()
    with open(lock_file, encoding="utf-8") as handle:
        changed = json.load(handle)
    with open(lock_file, "w", encoding="utf-8") as handle:
        json.dump(changed, handle, indent=4)  # the same pins, other bytes: another SHA-256
    assert go(site, models, lock_file) == 0
    assert site.requests == []  # every file is checked again and kept; nothing is downloaded
    with open(os.path.join(models, ".complete"), encoding="utf-8") as handle:
        marker = json.load(handle)
    with open(lock_file, "rb") as handle:
        assert marker["pins_sha256"] == hashlib.sha256(handle.read()).hexdigest()


def test_15_progress_is_logged_with_file_and_percent(site, models, lock_file, capsys, monkeypatch):
    monkeypatch.setattr("app.__main__.PROGRESS_EVERY_SECONDS", 0)
    assert go(site, models, lock_file) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    progress = [line for line in lines if line["event"] == "download_progress"]
    assert progress and all(set(line["detail"]) == {"file", "percent"} for line in progress)
    assert {line["detail"]["file"] for line in progress} >= {LLM_FILE, "onnx/model.onnx"}
    assert all(0 <= line["detail"]["percent"] <= 100 for line in progress)


def test_16_requests_carry_the_user_agent_and_no_token_or_cookie(site, models, lock_file):
    assert go(site, models, lock_file) == 0
    assert site.headers and all(headers.get("User-Agent") == "ifp-model-fetch" for headers in site.headers)
    for headers in site.headers:
        assert "Authorization" not in headers and "Cookie" not in headers


def test_17_every_run_logs_each_pinned_model_with_revision_and_licence(site, models, lock_file, capsys):
    expected = {
        LLM_REPO: {"repo": LLM_REPO, "revision": REVISION_LLM, "licence": "Apache-2.0", "files": 1, "megabytes": 3},
        EMBED_REPO: {"repo": EMBED_REPO, "revision": REVISION_EMBED, "licence": "MIT", "files": 4, "megabytes": 1},
    }
    for last_event in ("download_done", "already_complete"):  # a first run, then a run with nothing to do
        assert go(site, models, lock_file) == 0
        lines = log_lines(capsys.readouterr().out)
        named = {line["detail"]["repo"]: line["detail"] for line in lines if line["event"] == "model_pinned"}
        assert named == expected
        assert lines[-1]["event"] == last_event
        assert [line["event"] for line in lines[:2]] == ["model_pinned", "model_pinned"]  # said first


def test_18_the_notice_file_lists_every_pinned_model_with_licence_revision_and_size():
    """THIRD-PARTY-MODELS.md (repository root) must say what pins.json pins."""
    with open(PINS_FILE, encoding="utf-8") as handle:
        models_json = json.load(handle)["models"]
    with open(NOTICE_FILE, encoding="utf-8") as handle:
        notice = handle.read()
    rows = [line for line in notice.splitlines() if line.startswith("|")]
    for model in models_json:
        mine = [row for row in rows if f"`{model['repo']}`" in row]
        assert len(mine) == 1, f"{model['repo']}: expected one table row in THIRD-PARTY-MODELS.md"
        cells = [cell.strip() for cell in mine[0].strip("|").split("|")]
        total = sum(entry["bytes"] for entry in model["files"])
        assert f"`{model['revision']}`" in cells, model["repo"]
        assert model["licence"] in cells, model["repo"]
        assert str(len(model["files"])) in cells, model["repo"]
        assert f"{total:,}".replace(",", " ") in cells, model["repo"]
    model_rows = [row for row in rows if re.match(r"^\|\s*`[^`/ ]+/[^`/ ]+`\s*\|", row)]
    assert len(model_rows) == len(models_json)  # no row for a model that is not pinned


def test_19_a_run_that_failed_half_way_is_finished_by_the_next_run(site, models, lock_file, capsys):
    """JMF-03: the connection drops, the job ends; the job is run again."""
    target = os.path.join(models, "llm", LLM_FILE)
    site.rules[LLM_FILE] = {"drop_after": 1_500_000, "times": 1, "then": {"status": 503}}
    assert go(site, models, lock_file, model_fetch_retries=2) == EXIT_NOT_DOWNLOADED
    assert "could not download tiny.gguf" in capsys.readouterr().err
    assert not os.path.exists(target)  # nothing under the final name
    assert not os.path.exists(os.path.join(models, ".complete"))
    with open(target + ".part", "rb") as handle:
        kept = handle.read()
    assert 0 < len(kept) < len(LLM_DATA) and LLM_DATA.startswith(kept)  # what arrived is kept

    site.rules.clear()
    site.requests.clear()
    assert go(site, models, lock_file) == 0
    assert site.requests == [(LLM_PATH, f"bytes={len(kept)}-")]  # only the rest, of only this file
    with open(target, "rb") as handle:
        assert handle.read() == LLM_DATA
    assert tree(models) == EXPECTED_TREE
    continued = [line for line in log_lines(capsys.readouterr().out) if line["event"] == "download_continued"]
    assert [line["detail"] for line in continued] == [
        {"file": LLM_FILE, "percent": len(kept) * 100 // len(LLM_DATA)}
    ]


# ---- what it must refuse

def test_20_a_wrong_checksum_is_refused_and_nothing_is_put_in_place(site, models, lock_file, capsys):
    site.rules[LLM_FILE] = {"body": b"y" * len(LLM_DATA)}
    assert go(site, models, lock_file) == EXIT_CHECKSUM
    message = capsys.readouterr().err
    assert message == "model-fetch: tiny.gguf does not match its pinned checksum. Nothing was installed.\n"
    assert sum(1 for path, _ in site.requests if path == LLM_PATH) == fetch.RETRIES  # each one a failed try
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE))
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE + ".part"))
    assert not os.path.exists(os.path.join(models, ".complete"))
    assert not os.path.exists(os.path.join(models, "checksums.json"))


@pytest.mark.parametrize("body", [LLM_DATA + b"extra", LLM_DATA[:-10]])
def test_21_a_file_of_another_size_is_refused(site, models, lock_file, capsys, body):
    site.rules[LLM_FILE] = {"body": body}
    assert go(site, models, lock_file, model_fetch_retries=2) == EXIT_CHECKSUM
    assert "tiny.gguf does not match its pinned checksum" in capsys.readouterr().err
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE))
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE + ".part"))
    assert not os.path.exists(os.path.join(models, ".complete"))


@pytest.mark.parametrize(
    "change, word",
    [
        ({"model_llm_repo": "Someone/other-model"}, "MODEL_LLM_REPO"),
        ({"model_llm_file": "other.gguf"}, "MODEL_LLM_FILE"),
        ({"model_embed_repo": "Someone/other-embed"}, "MODEL_EMBED_REPO"),
    ],
)
def test_22_a_model_that_is_not_pinned_is_refused_before_any_request(site, models, lock_file, capsys, change, word):
    assert go(site, models, lock_file, **change) == EXIT_NOT_DOWNLOADED
    message = capsys.readouterr().err
    assert word in message and "not pinned" in message
    assert site.requests == [] and tree(models) == []


def test_23_a_file_the_server_does_not_have_is_refused_without_retries(site, models, lock_file, capsys):
    del site.files[LLM_PATH]
    assert go(site, models, lock_file) == EXIT_NOT_DOWNLOADED
    host = site.base_url.split("//")[1]
    assert capsys.readouterr().err == (
        f"model-fetch: could not download tiny.gguf from {host}. Check the internet connection or the "
        "proxy settings, then run `docker compose up` again; finished files are kept.\n"
    )
    assert sum(1 for path, _ in site.requests if path == LLM_PATH) == 1


def test_24_no_connection_gives_a_plain_message_after_a_few_tries(site, models, lock_file, capsys):
    waits = []
    code = run(
        settings(site, models, model_fetch_base_url="http://127.0.0.1:9"), models, lock_file, sleep=waits.append
    )
    assert code == EXIT_NOT_DOWNLOADED
    message = capsys.readouterr().err
    assert message.startswith("model-fetch: could not download ") and " from 127.0.0.1:9. " in message
    assert "Check the internet connection or the proxy settings" in message
    assert len(waits) == fetch.RETRIES - 1 and waits == sorted(waits)
    assert not os.path.exists(os.path.join(models, ".complete"))


def test_25_a_server_that_always_fails_ends_the_job(site, models, lock_file, capsys):
    site.rules[LLM_FILE] = {"status": 500}
    assert go(site, models, lock_file, model_fetch_retries=3) == EXIT_NOT_DOWNLOADED
    captured = capsys.readouterr()
    assert "could not download tiny.gguf" in captured.err
    failed = [json.loads(line) for line in captured.out.splitlines() if '"download_failed"' in line]
    assert failed and "HTTP 500" in failed[0]["detail"]["reason"] and failed[0]["detail"]["exit_code"] == 1
    assert sum(1 for path, _ in site.requests if path == LLM_PATH) == 3  # MODEL_FETCH_RETRIES


@pytest.mark.parametrize(
    "change, word",
    [
        ({"model_llm_target": "/somewhere/else/tiny.gguf"}, "MODEL_LLM_TARGET"),
        ({"model_llm_target": "relative/tiny.gguf"}, "MODEL_LLM_TARGET"),
        ({"model_embed_target": "/etc"}, "MODEL_EMBED_TARGET"),
    ],
)
def test_26_a_target_outside_the_models_folder_is_refused(site, models, lock_file, capsys, change, word):
    assert go(site, models, lock_file, **change) == EXIT_NOT_DOWNLOADED
    assert word in capsys.readouterr().err
    assert site.requests == []


def test_27_a_target_that_climbs_out_of_the_models_folder_is_refused(site, models, lock_file, capsys):
    target = os.path.join(models, "llm", "..", "..", "outside.gguf")
    assert go(site, models, lock_file, model_llm_target=target) == EXIT_NOT_DOWNLOADED
    assert "MODEL_LLM_TARGET" in capsys.readouterr().err
    assert not os.path.exists(os.path.join(os.path.dirname(models), "outside.gguf"))


@pytest.mark.parametrize(
    "models_json, word",
    [
        ([{"repo": "A/b", "revision": "main", "files": [{"path": "x", "bytes": 1, "sha256": "0" * 64}]}], "full commit id"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": [{"path": "../x", "bytes": 1, "sha256": "0" * 64}]}], "not a file name"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": [{"path": "/etc/x", "bytes": 1, "sha256": "0" * 64}]}], "not a file name"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": [{"path": "x", "bytes": 1, "sha256": "abc"}]}], "SHA-256"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": [{"path": "x", "bytes": -1, "sha256": "0" * 64}]}], "bytes"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": [{"path": "x", "sha256": "0" * 64}]}], "bytes"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": [{"path": "x", "bytes": "<integer>", "sha256": "0" * 64}]}], "bytes"),
        ([{"repo": "A/b", "revision": "<40 hex>", "files": [{"path": "x", "bytes": 1, "sha256": "0" * 64}]}], "full commit id"),
        ([{"repo": "A/b", "revision": "c" * 40, "files": []}], "lists no file"),
        ([{"repo": "http://evil/a", "revision": "c" * 40, "files": [{"path": "x", "bytes": 1, "sha256": "0" * 64}]}], "repository name"),
        ([{"repo": "A/b", "revision": "c" * 40, "licence": None, "files": [{"path": "x", "bytes": 1, "sha256": "0" * 64}]}], "needs licence"),
        ([{"repo": "A/b", "revision": "c" * 40, "licence": "", "files": [{"path": "x", "bytes": 1, "sha256": "0" * 64}]}], "needs licence"),
        ([{"repo": "A/b", "revision": "c" * 40, "licence": "<licence>", "files": [{"path": "x", "bytes": 1, "sha256": "0" * 64}]}], "needs licence"),
    ],
)
def test_28_a_pins_file_that_does_not_pin_properly_is_refused(tmp_path, models_json, word):
    for model in models_json:
        if "licence" not in model:
            model["licence"] = "MIT"  # every case but the licence cases has one
        elif model["licence"] is None:
            del model["licence"]
    path = tmp_path / "bad.pins.json"
    path.write_text(json.dumps({"pins_version": 1, "models": models_json}), encoding="utf-8")
    with pytest.raises(pins.PinsError, match=word):
        pins.load_pins(str(path))


def test_29_too_little_free_disk_is_refused_before_the_download(site, models, lock_file, capsys):
    code = run(settings(site, models), models, lock_file, free_bytes=lambda folder: 1000, **NO_SLEEP)
    assert code == EXIT_VOLUME
    message = capsys.readouterr().err
    assert "not enough free disk space" in message and "GB are needed" in message
    assert site.requests == [] and tree(models) == []


def test_33_a_volume_that_cannot_be_written_is_refused_before_the_download(site, models, lock_file, capsys):
    os.chmod(models, 0o555)
    try:
        assert go(site, models, lock_file) == EXIT_VOLUME
    finally:
        os.chmod(models, 0o755)
    assert "not allowed to write under" in capsys.readouterr().err
    assert site.requests == []


def test_35_a_full_disk_while_the_lists_are_written_is_a_volume_error(site, models, lock_file, capsys, monkeypatch):
    def no_space(path, data):
        raise OSError(28, "No space left on device", path)

    monkeypatch.setattr("app.__main__._write_json", no_space)
    assert go(site, models, lock_file) == EXIT_VOLUME
    captured = capsys.readouterr()
    assert "could not write under" in captured.err and "No space left on device" in captured.err
    assert "Traceback" not in captured.err
    assert not os.path.exists(os.path.join(models, ".complete"))


def test_30_a_link_in_the_place_of_a_model_file_is_refused(site, models, lock_file, tmp_path, capsys):
    outside = tmp_path / "outside"
    os.makedirs(os.path.join(models, "llm"))
    os.symlink(outside, os.path.join(models, "llm", LLM_FILE))
    assert go(site, models, lock_file) == EXIT_VOLUME
    assert "is not a plain file" in capsys.readouterr().err
    assert not outside.exists()


@pytest.mark.parametrize(
    "change, word",
    [
        ({"MODEL_FETCH_RETRIES": "0"}, "MODEL_FETCH_RETRIES"),
        ({"MODEL_FETCH_RETRIES": "many"}, "MODEL_FETCH_RETRIES"),
        ({"MODEL_FETCH_TIMEOUT_SECONDS": "0"}, "MODEL_FETCH_TIMEOUT_SECONDS"),
        ({"MODEL_FETCH_BASE_URL": "ftp://example.org"}, "MODEL_FETCH_BASE_URL"),
        ({"MODEL_FETCH_BASE_URL": "file:///etc"}, "MODEL_FETCH_BASE_URL"),
        ({"MODEL_FETCH_BASE_URL": "https://user:secret@example.org"}, "MODEL_FETCH_BASE_URL"),
        ({"IFP_SERVICE": "welcome"}, "IFP_SERVICE"),
    ],
)
def test_31_wrong_settings_stop_the_job(change, word):
    environment = dict(CONTRACT_ENV)
    environment.update(change)
    result = run_job(environment)
    assert result.returncode == 1
    assert word in result.stderr and "cannot start" in result.stderr
    assert "secret" not in result.stderr


def test_32_the_job_as_a_process_refuses_a_missing_volume():
    result = run_job(CONTRACT_ENV)  # nothing is mounted at /models in the build
    assert result.returncode == EXIT_VOLUME
    assert "no volume is mounted at /models" in result.stderr


def test_34_every_setting_but_the_three_common_ones_has_the_default_of_the_contract():
    only_common = {key: value for key, value in CONTRACT_ENV.items() if key.startswith("IFP_")}
    result = run_job(only_common)
    assert result.returncode == EXIT_VOLUME  # it got as far as the volume: the settings were complete
    made = Settings(ifp_cell="global", ifp_region="GLOBAL", ifp_service="model-fetch")
    for key, value in CONTRACT_ENV.items():
        assert getattr(made, key.lower()) == value
    assert made.model_fetch_retries == 5 and made.model_fetch_timeout_seconds == 60


def test_36_a_redirect_to_a_host_that_is_not_listed_is_refused_before_any_connection(
    site, models, lock_file, capsys
):
    """JMF-06. The fake site answers the large file with a redirect to another host name
    ("localhost" is another name than 127.0.0.1, the host of MODEL_FETCH_BASE_URL)."""
    site.rules[LLM_FILE] = {"redirect": True, "to_host": "localhost"}
    assert go(site, models, lock_file) == EXIT_NOT_DOWNLOADED
    captured = capsys.readouterr()
    assert captured.err == (
        "model-fetch: could not download tiny.gguf: 127.0.0.1 sent the request on to localhost, which is "
        "not on the list of download hosts. It was not followed and nothing was asked of that host.\n"
    )
    assert not any(path.startswith("/cdn") for path, _ in site.requests)  # no request went there
    assert sum(1 for path, _ in site.requests if path == LLM_PATH) == 1  # and it is not tried again
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE))
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE + ".part"))
    assert not os.path.exists(os.path.join(models, ".complete"))
    failed = [line for line in log_lines(captured.out) if line["event"] == "download_failed"]
    assert failed[0]["detail"] == {"exit_code": 1, "reason": "redirect to a host that is not listed"}


def test_37_a_redirect_to_a_listed_host_is_followed(site, models, lock_file, monkeypatch):
    """The other half of JMF-06: the address list is changed, and the same redirect is followed."""
    monkeypatch.setattr(fetch, "DOWNLOAD_HOSTS", ("localhost",))
    site.rules[LLM_FILE] = {"redirect": True, "to_host": "localhost"}
    assert go(site, models, lock_file) == 0
    assert ("/cdn" + LLM_PATH, None) in site.requests
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA


@pytest.mark.parametrize(
    "host, listed",
    [
        ("huggingface.co", True),  # the host of MODEL_FETCH_BASE_URL itself
        ("HuggingFace.co", True),
        ("us.aws.cdn.hf.co", True),  # where the model site sent the large files on 2026-12-22
        ("cdn-lfs.huggingface.co", True),
        ("hf.co", False),  # only names that end with ".hf.co" are listed, and the base host
        ("example.com", False),
        ("evilhf.co", False),
        ("hf.co.example.com", False),
        ("huggingface.co.example.com", False),
        ("127.0.0.1", False),
        ("", False),
        (None, False),
    ],
)
def test_38_the_list_of_download_hosts(host, listed):
    assert fetch.DOWNLOAD_HOSTS == (".huggingface.co", ".hf.co")
    assert fetch.host_is_listed(host, "huggingface.co") is listed


@pytest.mark.parametrize(
    "new_url, word",
    [
        ("http://us.aws.cdn.hf.co/file", "does not use https"),  # a listed host, but no https
        ("ftp://huggingface.co/file", "does not use https"),
        ("https://example.com/file", "not on the list of download hosts"),
        ("https://user@example.com:443/file", "not on the list of download hosts"),
    ],
)
def test_39_a_redirect_away_from_https_or_from_the_list_is_refused(new_url, word):
    with pytest.raises(fetch.HostRefused, match=word):
        fetch.check_redirect("https://huggingface.co/a/b/resolve/c/file", new_url, "file")
    fetch.check_redirect("https://huggingface.co/a/b/resolve/c/file", "https://us.aws.cdn.hf.co/x?y=1", "file")
    fetch.check_redirect("https://huggingface.co/a/b/resolve/c/file", "https://huggingface.co/api/other", "file")


def test_45_a_server_that_ignores_range_and_cuts_every_answer_ends_the_job_after_a_few_tries(
    site, models, lock_file, capsys
):
    """Every answer starts the file again and breaks at the same place: bytes arrive, but the
    file never gets longer. That is no progress, so the tries are counted and waited for."""
    site.rules[LLM_FILE] = {"ignore_range": True, "drop_after": 1_000_000}
    waits = []
    code = run(settings(site, models, model_fetch_retries=3), models, lock_file, sleep=waits.append)
    assert code == EXIT_NOT_DOWNLOADED
    assert "could not download tiny.gguf" in capsys.readouterr().err
    asked = sum(1 for path, _ in site.requests if path == LLM_PATH)
    assert asked == 1 + 3  # the first answer was progress; MODEL_FETCH_RETRIES more were not
    assert waits == [1, 2]  # it waits between the tries, longer each time
    assert os.path.getsize(os.path.join(models, "llm", LLM_FILE + ".part")) == 1_000_000  # what arrived is kept
    assert not os.path.exists(os.path.join(models, "llm", LLM_FILE))
    assert not os.path.exists(os.path.join(models, ".complete"))


def test_46_a_line_that_breaks_again_and_again_still_finishes_while_the_file_grows(site, models, lock_file):
    """More broken answers than MODEL_FETCH_RETRIES, but each one makes the file longer."""
    site.rules[LLM_FILE] = {"drop_after": 500_000}
    waits = []
    code = run(settings(site, models, model_fetch_retries=2), models, lock_file, sleep=waits.append)
    assert code == 0
    ranges = [header for path, header in site.requests if path == LLM_PATH]
    assert len(ranges) > 2 + 1 and ranges[0] is None
    starts = [int(header[len("bytes="):-1]) for header in ranges[1:]]
    assert starts == sorted(set(starts))  # every request continues further on
    assert waits == []  # a try that made the file longer is not waited for
    with open(os.path.join(models, "llm", LLM_FILE), "rb") as handle:
        assert handle.read() == LLM_DATA


def test_47_a_file_is_written_to_the_disk_before_it_gets_its_final_name(site, models, lock_file, monkeypatch):
    """The order for every downloaded file: its bytes to the disk, the rename, the folder to
    the disk. `.complete` gets its name after all of them."""
    steps = []
    real_sync, real_replace = fetch._sync, os.replace

    def sync(path):
        steps.append(("sync", path))
        real_sync(path)

    def replace(source, target):
        steps.append(("replace", source, target))
        real_replace(source, target)

    monkeypatch.setattr(fetch, "_sync", sync)
    monkeypatch.setattr(os, "replace", replace)
    assert go(site, models, lock_file) == 0
    for relative in EXPECTED_TREE:
        if "/" not in relative:
            continue  # checksums.json and .complete
        target = os.path.join(models, relative)
        renamed = steps.index(("replace", target + ".part", target))
        assert steps[renamed - 1] == ("sync", target + ".part"), relative
        assert steps[renamed + 1] == ("sync", os.path.dirname(target)), relative
    marker = os.path.join(models, ".complete")
    assert steps[-2:] == [("replace", marker + ".tmp", marker), ("sync", models)]

    synced = []
    real_fsync = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(os.fstat(fd).st_ino), real_fsync(fd)))
    monkeypatch.setattr(fetch, "_sync", real_sync)
    for path in (os.path.join(models, "llm", LLM_FILE), os.path.join(models, "llm")):
        fetch._sync(path)  # a file and a folder
    assert synced == [os.stat(os.path.join(models, "llm", LLM_FILE)).st_ino, os.stat(os.path.join(models, "llm")).st_ino]
