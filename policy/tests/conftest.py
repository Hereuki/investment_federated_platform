"""Shared helpers of the policy tests (docs/test-plans/policy-bundle.md).

They run in the test stage of deploy/images/opa/Dockerfile, with the repository files the
stage copies under POLICY_ROOT (default: the repository this file is in) and OPA's own binary
on the PATH (copied from the same image the stack runs).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(os.environ.get("POLICY_ROOT", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(ROOT / "policy"))

import render_bundle  # noqa: E402

FIXTURE_KINDS = ("session", "query", "model", "build")
OPA = os.environ.get("OPA_BINARY", "opa")

# The skeleton's placeholder (generated/policy/README.md): generated/ is written by the
# compiler of branch 08. Until then the cases that compare with it are expected to fail.
GENERATED = ROOT / "generated" / "policy"


def generated_is_skeleton() -> bool:
    try:
        manifest = json.loads((GENERATED / "bundle" / ".manifest").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return manifest.get("revision") == "skeleton-deny-all"


UNTIL_08 = pytest.mark.xfail(
    generated_is_skeleton(),
    reason="expected to fail until 08 feat/compiler-schema-and-generated: generated/policy/ is still the skeleton",
    strict=True,
)


def generated_lacks_the_caps_of_branch_45() -> bool:
    """Branch 45 added caps to policy/caps.yaml; the phase-H branches are written in parallel
    and generated/ is regenerated once, on integration/phase-h."""
    try:
        caps = json.loads((GENERATED / "data.json").read_text(encoding="utf-8"))["ifp"]["caps"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return "operation_budget_seconds" not in caps


UNTIL_PHASE_H = pytest.mark.xfail(
    generated_lacks_the_caps_of_branch_45(),
    reason="expected to fail until integration/phase-h regenerates generated/ (the caps of branch 45)",
    strict=True,
)


def load_yaml(relative: str):
    with open(ROOT / relative, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def opa_available() -> bool:
    return shutil.which(OPA) is not None


def run_opa(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    if not opa_available():
        pytest.skip("the opa binary is not on the PATH (the image's test stage has it)")
    return subprocess.run([OPA, *args], capture_output=True, text=True, check=check, timeout=300)


@pytest.fixture(scope="session")
def rendered() -> dict[str, bytes]:
    return render_bundle.render(str(ROOT))


@pytest.fixture(scope="session")
def policy_data(rendered) -> dict:
    return json.loads(rendered["data.json"])["ifp"]


@pytest.fixture(scope="session")
def bundle_dir(rendered, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("policy")
    render_bundle.write(rendered, str(out))
    return out / "bundle"


@pytest.fixture(scope="session")
def rego_tests_dir(tmp_path_factory) -> Path:
    """The *_test.rego files and the input fixtures as data.fixtures.<kind>."""
    out = tmp_path_factory.mktemp("rego-tests")
    for path in sorted((ROOT / "policy" / "rego").glob("*_test.rego")):
        shutil.copyfile(path, out / path.name)
    for kind in FIXTURE_KINDS:
        target = out / "fixtures" / kind
        target.mkdir(parents=True)
        shutil.copyfile(ROOT / "policy" / "tests" / "fixtures" / f"{kind}.json", target / "data.json")
    return out
