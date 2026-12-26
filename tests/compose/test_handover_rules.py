"""The hand-over rules, checked on the committed files themselves."""

from __future__ import annotations

import re

from conftest import ROOT

DOOR_PORTS = {
    "edge": ["127.0.0.1:8080:8080", "127.0.0.1:8081:8081", "127.0.0.1:8082:8082"],
    "api-door-eu": ["127.0.0.1:8090:8090"],
    "api-door-us": ["127.0.0.1:8091:8091"],
}
FORBIDDEN_SERVICE_KEYS = {
    "privileged", "pid", "ipc", "devices", "volumes_from", "extra_hosts", "env_file",
    "cgroup_parent", "userns_mode", "container_name", "secrets", "configs",
}


def test_only_the_doors_publish_ports_and_only_on_loopback(rendered):
    published = {name: service["ports"] for name, service in rendered.all_services.items()
                 if service.get("ports")}
    assert published == DOOR_PORTS
    for ports in published.values():
        for port in ports:
            assert isinstance(port, str) and port.startswith("127.0.0.1:"), port
    for name, service in rendered.all_services.items():
        assert service.get("network_mode") != "host", name


def test_no_bind_mount_and_no_docker_socket(rendered):
    for name, service in rendered.all_services.items():
        for mount in service.get("volumes") or []:
            assert isinstance(mount, dict), f"{name}: mounts are written in the long form"
            assert mount["type"] == "volume", f"{name}: only named volumes"
            assert mount["source"] in rendered.volumes, f"{name}: {mount['source']} is not a named volume"
            assert not mount["target"].startswith("/var/run"), name
    for path, text in rendered.texts.items():
        assert "docker.sock" not in text, path
        assert "type: bind" not in text, path
    assert "docker.sock" not in (ROOT / rendered.root_path).read_text(encoding="utf-8")


def test_volumes_are_plain_named_volumes(rendered):
    for name, value in rendered.volumes.items():
        assert value == {}, f"{name}: no driver options, no external volume, no host path"


def test_nothing_widens_a_container(rendered):
    for name, service in rendered.all_services.items():
        assert not (set(service) & FORBIDDEN_SERVICE_KEYS), name
        # File ownership and the change of user at start; never a network or system right.
        assert set(service.get("cap_add", [])) <= {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"}, name
        for mount in service.get("tmpfs", []):
            # The one exception (from branch 44; topology.md 9.6): a Neo4j container's /tmp allows
            # executing, because the importer and Neo4j load native code through JNA (branch 40).
            if mount == "/tmp:exec" and service.get("image") == "ifp/neo4j-slot":
                continue
            assert re.fullmatch(r"/[A-Za-z0-9_./-]+(:uid=\d+,gid=\d+)?", mount), f"{name}: {mount}"
            assert "exec" not in mount, name


def test_every_running_service_has_a_memory_limit_and_log_rotation(rendered):
    # With test_no_bind_mount_and_no_docker_socket, and the networks and mounts of each service
    # through the table (test_matches_topology.py): JPF-07 (job-preflight.md) and JVI-06
    # (job-volumes-init.md), the jobs' own definitions in the Compose files.
    for name, service in rendered.services.items():
        assert re.fullmatch(r"[1-9][0-9]*m", service["mem_limit"]), name
        options = service["logging"]["options"]
        assert service["logging"]["driver"] == "json-file", name
        assert options["max-size"] and options["max-file"], name


def test_a_builder_never_runs(rendered):
    for name, builder in rendered.builders.items():
        assert builder["scale"] == 0, name
        assert set(builder) <= {"image", "pull_policy", "build", "scale", "network_mode", "profiles", "labels"}, name


def test_no_secret_is_written_down(rendered):
    """Defaults are demo values or public settings; the vendor key has no default."""
    public = {"IFP_LOCAL_ROUTE", "IFP_EGRESS_ALLOW", "IFP_HOSTED_BASE_URL", "IFP_HOSTED_MODEL",
              "IFP_DEMO_DATE", "IFP_WEB_DEV"}
    for path in rendered.paths:
        text = rendered.texts[path]
        for variable, default in re.findall(r"\$\{([A-Z0-9_]+):-([^}]*)\}", text):
            if variable == "ANTHROPIC_API_KEY":
                assert default == "", "the vendor key never has a default"
            elif variable not in public:
                assert default.startswith("demo-"), f"{path}: {variable}"
        assert not re.search(r"sk-ant-|BEGIN [A-Z ]*PRIVATE KEY", text), path
        for line in text.splitlines():
            if re.match(r"\s+ANTHROPIC_API_KEY:", line):
                assert line.strip() == 'ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY:-}"', path


def test_images_are_the_ones_the_contract_names(expected, rendered):
    third_party = {e["name"] for e in expected.topo["images"]["third_party"]}
    for name, service in rendered.all_services.items():
        image = service["image"].split("@")[0]
        assert image.startswith("ifp/") or image in third_party, f"{name}: {image}"
        assert not image.endswith(":latest"), name


def test_files_are_clean_text(rendered):
    paths = [*rendered.texts, rendered.root_path]
    for path in paths:
        raw = (ROOT / path).read_bytes()
        assert b"\r" not in raw, f"{path}: LF line endings only"
        assert b"\t" not in raw, f"{path}: no tabs"
        assert raw.endswith(b"\n"), path
        text = raw.decode("utf-8")
        assert not re.search(r"\b[A-Za-z]:\\|/Users/|/home/", text), f"{path}: no local machine path"
        assert not re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", text), f"{path}: no e-mail address"


def test_repository_hygiene_files():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for entry in (".env", ".env.*", "deploy/secrets/", "CLAUDE.md", "CLAUDE.local.md", ".claude/",
                  "node_modules/", "__pycache__/"):
        assert entry in ignore, f".gitignore must list {entry}"
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert re.search(r"^\* text=auto eol=lf$", attributes, re.M)
    assert re.search(r"^\*\.png\s+binary$", attributes, re.M)
    assert re.search(r"^\*\.gguf\s+binary$", attributes, re.M)
    docker_ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for entry in (".git", ".claude", "architecture", "**/node_modules", "**/__pycache__", ".env", ".env.*"):
        assert entry in docker_ignore, f".dockerignore must list {entry}"
    kept = [line for line in docker_ignore if line and not line.startswith(("#", "!"))]
    assert not any(line.rstrip("/*").startswith("docs") for line in kept), (
        "docs/contracts/topology.yaml must stay in the build context")
    for name in (".gitignore", ".gitattributes", ".dockerignore"):
        assert b"\r" not in (ROOT / name).read_bytes(), name
