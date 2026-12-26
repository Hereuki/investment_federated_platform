"""Cases of preflight. The numbers in the test names are the case numbers of TESTPLAN.md.
Cases 01 to 04 are the cases 1 to 4 of docs/contracts/api/jobs.md, "Test plan".

The case ids of docs/test-plans/job-preflight.md that these tests hold (the plan numbers its
cases on its own, so a number here is not the plan's number):

    JPF-01  test_01 (both figures above the minimums: the one line ending "OK.")
    JPF-02  test_02 (too little memory: the warning names the figure and the minimum)
    JPF-03  test_03 (too little disk: the disk warning)
    JPF-04  test_04 (a reading that fails: "could not read", exit code 0)
    JPF-05  test_33 (the message text: short sentences, no jargon, no host path, and every line
            that says what to do names docs/runbook.md; branch 55)
"""

import os
import socket
import subprocess
import sys

import pytest

from app import check
from app.__main__ import run

GB = 2**30


def meminfo(tmp_path, kilobytes):
    path = tmp_path / "meminfo"
    path.write_text(f"MemTotal:       {kilobytes} kB\nMemFree:         1000 kB\n", encoding="ascii")
    return str(path)


def run_job(extra_env):
    environment = {"PATH": os.environ["PATH"], "HOME": "/tmp"}
    environment.update(extra_env)
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


# ---- what it must do

def test_01_enough_memory_and_disk_gives_the_one_ok_line():
    lines = check.report(int(47.0 * GB), int(112.4 * GB), 12, min_memory_gb=32)
    assert lines == ["preflight: Docker has 47.0 GB of memory, 112.4 GB of free disk, 12 processors."
                     " The platform needs 32 GB of memory, 30 GB of free disk and 5 processors. OK."]


def test_02_too_little_memory_gives_the_memory_warning_with_both_numbers():
    lines = check.report(int(15.6 * GB), int(112.4 * GB), 8, min_memory_gb=32)
    assert lines == [
        "WARNING: Docker has only 15.6 GB of memory. The platform is sized for 32 GB and needs at least 32 GB.",
        "         Containers may be stopped by the system and answers will be slow.",
        "         Give Docker more memory, then start again. How: docs/runbook.md, section 5.",
        "preflight: Docker has 15.6 GB of memory, 112.4 GB of free disk, 8 processors."
        " The platform needs 32 GB of memory, 30 GB of free disk and 5 processors. Starting anyway.",
    ]


def test_03_too_little_disk_gives_the_disk_warning():
    lines = check.report(int(47.0 * GB), int(12.3 * GB), 8, min_memory_gb=32)
    assert lines == [
        "WARNING: Docker has only 12.3 GB of free disk. At least 30 GB are needed for images, models and data.",
        "         Free some space or give Docker more disk. How: docs/runbook.md, section 5.",
        "preflight: Docker has 47.0 GB of memory, 12.3 GB of free disk, 8 processors."
        " The platform needs 32 GB of memory, 30 GB of free disk and 5 processors. Starting anyway.",
    ]


def test_04_an_unreadable_memory_file_says_could_not_read_and_goes_on(tmp_path):
    lines = run({}, str(tmp_path / "missing"), "/")
    assert lines[0] == "preflight: could not read the memory size; continuing."
    result = run_job({})
    assert result.returncode == 0


def test_05_both_too_small_gives_both_blocks_then_the_same_last_line():
    lines = check.report(int(15.6 * GB), int(12.3 * GB), 8, min_memory_gb=32)
    assert [line for line in lines if line.startswith("WARNING:")] == [lines[0], lines[3]]
    assert lines[-1] == ("preflight: Docker has 15.6 GB of memory, 12.3 GB of free disk, 8 processors."
                         " The platform needs 32 GB of memory, 30 GB of free disk and 5 processors. Starting anyway.")
    assert len(lines) == 6


def test_06_exactly_the_minimum_is_enough_and_one_byte_less_is_not():
    assert check.report(32 * GB, 30 * GB, 4, 32, 30, 4)[-1].endswith("OK.")
    assert check.report(32 * GB - 1, 30 * GB, 4, 32, 30, 4)[-1].endswith("Starting anyway.")
    assert check.report(32 * GB, 30 * GB - 1, 4, 32, 30, 4)[-1].endswith("Starting anyway.")
    assert check.report(32 * GB, 30 * GB, 3, 32, 30, 4)[-1].endswith("Starting anyway.")


def test_07_memtotal_is_read_in_bytes_and_gb_means_two_to_the_thirty(tmp_path):
    assert check.read_memory_bytes(meminfo(tmp_path, 32 * 1024 * 1024)) == 32 * GB
    assert check.GB == 1024**3


def test_08_the_real_memory_and_disk_of_this_container_can_be_read():
    assert check.read_memory_bytes() > 0
    assert check.read_free_disk_bytes("/") > 0
    assert check.read_processors() >= 1


def test_09_the_job_prints_plain_text_only_and_exits_0():
    result = run_job({"PREFLIGHT_MIN_MEMORY_GB": "1", "PREFLIGHT_MIN_DISK_GB": "1", "PREFLIGHT_MIN_CPUS": "1"})
    assert result.returncode == 0
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    assert len(lines) == 1 and lines[0].startswith("preflight: Docker has ") and lines[0].endswith(" OK.")
    assert "{" not in result.stdout


def test_10_the_job_exits_0_when_the_machine_is_far_too_small():
    result = run_job({"PREFLIGHT_MIN_MEMORY_GB": "999999", "PREFLIGHT_MIN_DISK_GB": "999999",
                      "PREFLIGHT_MIN_CPUS": "999999"})
    assert result.returncode == 0
    assert result.stdout.count("WARNING:") == 3
    assert result.stdout.rstrip().endswith("Starting anyway.")


def test_11_the_settings_change_the_minimums(tmp_path):
    lines = run({"PREFLIGHT_MIN_MEMORY_GB": "64"}, meminfo(tmp_path, 47 * 1024 * 1024), "/")
    assert "needs at least 64 GB" in lines[0]


# ---- what it must refuse (it never refuses to finish; it refuses to use bad input)

@pytest.mark.parametrize("raw", ["abc", "-5", "0", "nan", "inf", "32GB", "", "  ", "3.5"])
def test_20_a_minimum_that_is_not_a_whole_number_above_0_is_not_used(raw):
    assert check.parse_minimum(raw, 32) == 32
    assert check.parse_minimum(None, 30) == 30


def test_21_a_memory_file_without_a_number_is_not_a_crash(tmp_path):
    path = tmp_path / "meminfo"
    path.write_text("MemTotal:       lots kB\n", encoding="ascii")
    assert check.read_memory_bytes(str(path)) is None
    assert run({}, str(path), "/")[0] == check.COULD_NOT_READ_MEMORY


def test_22_a_disk_that_cannot_be_read_is_not_a_crash(tmp_path):
    lines = run({"PREFLIGHT_MIN_MEMORY_GB": "32", "PREFLIGHT_MIN_CPUS": "1"}, meminfo(tmp_path, 47 * 1024 * 1024),
                str(tmp_path / "missing"))
    assert lines[0] == check.COULD_NOT_READ_DISK
    assert lines[-1].startswith("preflight: Docker has 47.0 GB of memory, an unknown amount of free disk")


def test_23_without_any_setting_the_job_still_exits_0():
    assert run_job({}).returncode == 0


def test_24_the_code_opens_no_network_connection(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        raise AssertionError("preflight must not open a socket")
    monkeypatch.setattr(socket, "socket", refuse)
    run({}, meminfo(tmp_path, 47 * 1024 * 1024), "/")


# ---- from branch 44 (drawing 07): the host figure and the processors (api/jobs.md 1)

def test_30_the_default_minimum_is_the_host_figure_of_branch_54():
    assert check.DEFAULT_MIN_MEMORY_GB == 73 and check.DEFAULT_MIN_CPUS == 5
    lines = check.report(int(62.7 * GB), int(112.4 * GB), 12)
    assert lines[:3] == [
        "WARNING: Docker has only 62.7 GB of memory. The platform is sized for 73 GB and needs at least 73 GB.",
        "         Containers may be stopped by the system and answers will be slow.",
        "         Give Docker more memory, then start again. How: docs/runbook.md, section 5.",
    ]
    assert lines[-1].endswith("Starting anyway.")
    assert check.report(73 * GB, 112 * GB, 12)[-1].endswith("OK.")


def test_31_fewer_than_five_processors_warn_that_the_slots_and_the_model_share_them():
    lines = check.report(90 * GB, 112 * GB, 4)
    assert lines[:3] == [
        "WARNING: Docker has only 4 processors. The Neo4j slots and the local model will share them,",
        "         so answers that run a graph algorithm will be slower.",
        "         Give Docker more processors if you can. How: docs/runbook.md, section 5.",
    ]
    assert lines[-1] == ("preflight: Docker has 90.0 GB of memory, 112.0 GB of free disk, 4 processors."
                         " The platform needs 73 GB of memory, 30 GB of free disk and 5 processors. Starting anyway.")
    assert check.report(90 * GB, 112 * GB, None)[-1].endswith("OK.")  # unknown: no warning


def test_32_the_minimum_processors_setting(tmp_path):
    lines = run({"PREFLIGHT_MIN_CPUS": "999"}, meminfo(tmp_path, 90 * 1024 * 1024), "/")
    assert any("processors. The Neo4j slots" in line for line in lines)


# ---- from branch 55: the runbook in every advice line (JPF-05) and the host figure on the last
# line (the definition of done, item 15)

ADVICE = ("Give Docker", "Free some space")
JARGON = ("MemTotal", "/proc", "cgroup", "OOM", "GiB", "kB", "VM", "WSL", "kernel", "swap")


def every_message():
    """Every line preflight can print: all three warnings and both 'could not read' lines."""
    lines = check.report(int(15.6 * GB), int(12.3 * GB), 2)
    lines += check.report(None, None, None)
    lines += check.report(None, int(112.4 * GB), 12)
    return lines


def test_33_the_message_text_is_short_plain_and_names_the_runbook_for_what_to_do():
    lines = every_message()
    advice = [line for line in lines if line.strip().startswith(ADVICE)]
    assert len(advice) == 3  # memory, disk, processors
    for line in advice:
        assert line.endswith(f"How: {check.RUNBOOK}.") and check.RUNBOOK.startswith("docs/runbook.md, section ")
    for line in lines:
        assert "Docker Desktop (Settings" not in line  # the settings path lives in the runbook now
        assert not any(word in line for word in JARGON), line
        assert "\\" not in line and "C:" not in line and "/Users/" not in line and "/home/" not in line, line
        for sentence in line.replace(", so", ".").split(". "):
            assert len(sentence.split()) <= 22, sentence  # short sentences


def test_34_the_last_line_names_the_host_figure_also_when_all_is_ok():
    line = check.report(80 * GB, 112 * GB, 12)[-1]
    assert line == (f"preflight: Docker has 80.0 GB of memory, 112.0 GB of free disk, 12 processors. "
                    f"The platform needs {check.HOST_FIGURE_GB} GB of memory, {check.DEFAULT_MIN_DISK_GB} GB "
                    f"of free disk and {check.DEFAULT_MIN_CPUS} processors. OK.")
    assert f"needs {check.HOST_FIGURE_GB} GB of memory" in line and f"and {check.DEFAULT_MIN_CPUS} processors" in line
    # the figure follows the settings, like the warning (api/jobs.md 1)
    assert "needs 64 GB of memory" in check.report(80 * GB, 112 * GB, 12, min_memory_gb=64)[-1]
