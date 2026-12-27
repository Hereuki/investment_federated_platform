"""Everything topology.yaml says is in the Compose files, and nothing else is."""

from __future__ import annotations

import json
import re
import shlex

from conftest import BUILDER_PREFIX, HARDENING_KEYS, RENDERER, TOKENS

CONDITIONS = {
    "started": "service_started",
    "healthy": "service_healthy",
    "completed": "service_completed_successfully",
}
SECRET = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def base_jobs(expected) -> dict[str, str]:
    """images.build_bases: image -> the job that builds it (ifp/python-base -> python-base)."""
    out = {}
    for job, entry in expected.topo["images"]["build_bases"].items():
        (image, source), = entry["additional_contexts"].items()
        assert source == f"service:{job}"
        out[image] = job
    return out


def builder_of(expected, image: str) -> str:
    return base_jobs(expected).get(image) or BUILDER_PREFIX + image.split("/", 1)[1]


def in_house(expected, entry) -> bool:
    return expected.in_house(entry.get("build"))


def test_the_renderer_holds_no_table_of_its_own(expected):
    """Every value comes from topology.yaml: the renderer names no image, no digest, no demo
    secret, no capability, no variable of a service and no health probe."""
    source = RENDERER.read_text(encoding="utf-8")
    assert not re.search(r"sha256:[0-9a-f]{8}", source)
    assert not re.search(r"ifp/[a-z]", source), "an image name"
    for word in ("demo-", "CHOWN", "SETUID", "EDGE_WEB_DEV", "/dev/tcp", "http.send", "unless-stopped",
                 "ghcr.io", "apache/", '"image-"', "10001", "runs as root", "GLOBAL", "_PW_",
                 "IFP_CELL", "IFP_REGION", '"ifp/"', "/etc/kafka"):
        assert word not in source, word
    code = source.split('"""', 2)[2]            # without the text at the top of the file
    assert "deploy/compose" not in re.sub(r'""".*?"""', "", code, flags=re.S), (
        "the paths of the files written are conventions.compose_files")
    assert expected.conv["global_scope"] == {"cell": "global", "region": "GLOBAL"}
    assert expected.conv["common_env"]["IFP_CELL"] == "<cell>"
    assert expected.conv["common_env"]["IFP_REGION"] == "<CELL>"
    assert expected.conv["common_env"]["IFP_SERVICE"] == "<service>"
    assert BUILDER_PREFIX == "image-"
    assert expected.conv["in_house_base"] == "ifp/python-base"
    assert expected.conv["labels"] == {"kind": "ifp.kind", "zone": "ifp.zone", "cell": "ifp.cell"}
    assert not re.search(r"^\s*build:\s*\S+[ \t]+#", expected.text, re.M), (
        "no value hides in a comment after build:")


# -- services ------------------------------------------------------------------------------

def test_every_topology_service_is_present_and_nothing_else(expected, rendered):
    assert set(rendered.services) == set(expected.services)


def test_container_count_of_the_default_start(expected, rendered):
    default = [n for n, s in rendered.services.items() if not s.get("profiles")]
    counts = expected.topo["memory_budget"]["containers_default_start"]
    # topology.md 9.2: per cell 51 standing (10 Neo4j slots, 4 steward instances) and 8 jobs
    # (2 steward loaders among them); 106 standing and 23 jobs in all
    assert len(default) == counts["total"] == 129
    jobs = [n for n in default if expected.services[n]["kind"] == "job"]
    assert len(jobs) == counts["global_jobs"] + len(expected.cells) * counts["per_cell_jobs"]


def test_image_of_every_service(expected, rendered):
    pinned = {e["name"] for e in expected.topo["images"]["third_party"] if e.get("pin") == "digest"}
    named = {e["name"] for e in expected.topo["images"]["third_party"]}
    for name, entry in expected.services.items():
        service = rendered.services[name]
        if entry.get("build") and base_jobs(expected).get(entry["build"]) == name:
            # python-base and agent-runtime: the jobs that exist to build a base image first.
            assert service["image"] == entry["build"], name
            assert service["pull_policy"] == "build", name
            assert service["build"]["context"] == "../..", name
            assert service["build"]["dockerfile"] == expected.dockerfile(entry["build"]), name
            want = {} if entry["build"] == "ifp/python-base" else {"ifp/python-base": "service:python-base"}
            assert service["build"].get("additional_contexts", {}) == want, name
            assert service["command"] == ["true"], name
            continue
        assert "build" not in service, f"{name}: only the image-* services and the base jobs build"
        if entry.get("build"):
            assert service["image"] == entry["build"], name
            assert service["pull_policy"] == "never", f"{name}: must never be pulled from a registry"
        else:
            assert entry["image"] in named, name
            if entry["image"] in pinned:
                (image,) = [e for e in expected.topo["images"]["third_party"] if e["name"] == entry["image"]]
                assert re.fullmatch(r"sha256:[0-9a-f]{64}", image["digest"]), entry["image"]
                assert re.fullmatch(r"20\d\d-\d\d-\d\d", str(image["digest_resolved"])), entry["image"]
                assert service["image"] == f"{entry['image']}@{image['digest']}", name
            else:
                assert not re.search(r":(latest|server|main|master|stable)$", entry["image"]), (
                    f"{entry['image']}: a tag that moves needs pin: digest")
                assert service["image"] == entry["image"], name
            assert "pull_policy" not in service, name


def test_each_built_image_is_built_once_by_a_service_that_never_runs(expected, rendered):
    wanted = set(expected.built_images())
    for image in list(wanted):
        base = expected.image_from(image)
        while base.startswith("ifp/"):
            wanted.add(base)
            base = expected.image_from(base)
    bases = base_jobs(expected)
    assert set(bases) == {"ifp/python-base", "ifp/agent-runtime"}
    wanted -= set(bases)                # built by the jobs python-base and agent-runtime
    assert {b["image"] for b in rendered.builders.values()} == wanted
    assert len(rendered.builders) == len(wanted), "one builder per image"
    for name, builder in rendered.builders.items():
        image = builder["image"]
        assert name == builder_of(expected, image)
        assert builder["scale"] == 0, f"{name} must never run"
        assert builder["pull_policy"] == "build", name
        assert builder["network_mode"] == "none", name
        assert builder["build"]["context"] == "../..", f"{name}: the build context is the repository root"
        assert builder["build"]["dockerfile"] == expected.dockerfile(image), name
        contexts = builder["build"].get("additional_contexts", {})
        # images.build_bases: declared by the images that start FROM a built image, no other.
        want = {}
        base = expected.image_from(image)
        while base.startswith("ifp/"):
            want[base] = f"service:{builder_of(expected, base)}"
            base = expected.image_from(base)
        assert contexts == want, name
        assert ("ifp/python-base" in contexts) == expected.from_python_base(image), name
    for image in expected.built_images():
        if expected.image_from(image) == "ifp/agent-runtime":
            contexts = rendered.builders[builder_of(expected, image)]["build"]["additional_contexts"]
            assert contexts["ifp/agent-runtime"] == "service:agent-runtime", image


def test_builder_profiles_follow_their_users(expected, rendered):
    users: dict[str, set] = {}
    for entry in expected.services.values():
        if entry.get("build"):
            users.setdefault(entry["build"], set()).add(entry.get("profile") or "")
    for name, builder in rendered.builders.items():
        profiles = users.get(builder["image"], {""})
        if "" in profiles:
            assert "profiles" not in builder, f"{name} is needed by the default start"
        else:
            assert sorted(builder["profiles"]) == sorted(profiles), name


def test_dockerfile_folders_named_in_the_contract(expected):
    assert expected.dockerfile("ifp/python-base") == "deploy/images/python-base/Dockerfile"
    assert expected.dockerfile("ifp/postgres") == "deploy/images/postgres/Dockerfile"
    assert expected.dockerfile("ifp/agent-runtime") == "agents/_runtime/Dockerfile"
    assert expected.dockerfile("ifp/agent-risk") == "agents/risk/Dockerfile"
    assert expected.dockerfile("ifp/portal") == "portal/api/Dockerfile"
    assert expected.dockerfile("ifp/session-service") == "services/session-service/Dockerfile"
    assert expected.dockerfile("ifp/ingest") == "services/ingest/Dockerfile"
    assert expected.dockerfile("ifp/e2e") == "tests/e2e/Dockerfile"
    assert expected.dockerfile("ifp/agent-hostile") == "tests/hostile-agent/Dockerfile"
    assert expected.dockerfile("ifp/wall-tests") == "tests/wall/Dockerfile"
    assert expected.dockerfile("ifp/contract-tests") == "tests/contract/Dockerfile"
    assert expected.dockerfile("ifp/fake-anthropic") == "tests/fake-anthropic/Dockerfile"
    assert expected.dockerfile("ifp/volumes-init") == "services/volumes-init/Dockerfile"
    assert expected.dockerfile("ifp/seed-data") == "services/seed-data/Dockerfile"


def test_profiles(expected, rendered):
    for name, entry in expected.services.items():
        want = [entry["profile"]] if entry.get("profile") else None
        assert rendered.services[name].get("profiles") == want, name
    # steward-neo4j held the Neo4j steward instances and loaders from branch 46 until 53, when they
    # joined the default start.
    assert {e["profile"] for e in expected.services.values() if e.get("profile")} == {"test", "dev", "hostile"}
    # The hostile agent answers to the Client agent's network name: never started with the test
    # profile, only by tests/wall/hostile.sh (branch 37).
    assert {n for n, e in expected.services.items() if e.get("profile") == "hostile"} == {
        "agent-hostile-eu", "agent-hostile-us"}


def test_command(expected, rendered):
    for name, entry in expected.services.items():
        want = shlex.split(entry["command"]) if entry.get("command") else None
        assert rendered.services[name].get("command") == want, name


def test_memory_limit_and_shm_size(expected, rendered):
    for name, entry in expected.services.items():
        service = rendered.services[name]
        assert service["mem_limit"] == f"{entry['mem_mb']}m", name
        assert service.get("shm_size") == entry.get("shm_size"), name


def test_restart_policy(expected, rendered):
    policy = expected.conv["restart"]
    assert policy == {"service": "unless-stopped", "job": "no"}
    for name, entry in expected.services.items():
        assert rendered.services[name]["restart"] == policy[entry["kind"]], name


def test_every_container_gets_the_time_to_stop_by_itself(expected, rendered):
    stop = expected.conv["stop"]
    assert stop == {"grace_period": "30s", "clean_exit_code": 0}
    for name, service in rendered.services.items():
        assert service["stop_grace_period"] == stop["grace_period"], name
        assert "stop_signal" not in service, f"{name}: SIGTERM, the default"


def test_hardening_of_every_container_is_what_the_contract_says(expected, rendered):
    for name, entry in expected.services.items():
        service = rendered.services[name]
        want = expected.hardening(entry)
        have = {key: service[key] for key in HARDENING_KEYS.values() if key in service}
        assert have == want, name


def test_in_house_defaults(expected, rendered):
    defaults = expected.conv["in_house_defaults"]
    assert set(defaults) == {"user", "read_only_root", "tmpfs", "init", "cap_drop", "security_opt"}
    for name, entry in expected.services.items():
        if not in_house(expected, entry):
            assert "init" not in rendered.services[name], f"{name}: only in-house images get an init process"
            continue
        service = rendered.services[name]
        root = service["user"] == "0:0"
        assert root or service["user"] == defaults["user"] == "10001:10001", name
        assert service["read_only"] is True, name
        if service["image"] == "ifp/neo4j-slot":  # topology.md 9.6: executable /tmp, /data and /logs covered
            assert service["tmpfs"] == ["/tmp:exec", "/data", "/logs"], name
        else:
            assert service["tmpfs"] == defaults["tmpfs"] == ["/tmp"], name
        assert service["init"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert service["security_opt"] == ["no-new-privileges:true"], name
        if root:
            assert service["cap_add"] == ["CHOWN", "DAC_OVERRIDE", "FOWNER"], name
        else:
            assert "cap_add" not in service, name
    roots = {n for n, s in rendered.services.items() if s.get("user") == "0:0"}
    assert roots == {"volumes-init", *(f"volumes-init-{c}" for c in expected.cells)}
    also = {e["name"] for e in expected.topo["images"]["built"] if e.get("in_house_defaults")}
    # ifp/neo4j-slot: the in-house supervisor on a third-party base
    assert also == {"ifp/neo4j-slot"}, "the images that are in-house without the in-house base"


def test_no_container_is_left_without_hardening(expected, rendered):
    """Every container of the default start and of profile test drops every capability and
    cannot gain privileges; all but Kafka have a read-only root. What an image could not
    take is written next to it (hardening_note)."""
    writable = set()
    for name, service in rendered.services.items():
        entry = expected.services[name]
        if entry.get("profile") == "dev":
            assert expected.hardening(entry) == {}, name
            continue
        assert service["cap_drop"] == ["ALL"], name
        assert service["security_opt"] == ["no-new-privileges:true"], name
        if service.get("read_only") is not True:
            writable.add(entry.get("build") or entry["image"])
        if "user" not in service:
            image = entry.get("build") or entry["image"]
            assert image in {"ifp/postgres", "ifp/keycloak", "ifp/opa", "ifp/edge", "ifp/api-door",
                             "apache/kafka:4.4.0"}, f"{name}: the user must be set here or in the image"
    assert writable == {"apache/kafka:4.4.0"}
    with_ports = {n for n, s in rendered.services.items() if s.get("ports")}
    assert with_ports == {"edge", *(f"api-door-{c}" for c in expected.cells)}
    for name in with_ports:
        assert rendered.services[name]["read_only"] is True and "cap_add" not in rendered.services[name], name
    adders = {expected.services[n].get("build") for n, s in rendered.services.items() if s.get("cap_add")}
    assert adders == {"ifp/volumes-init", "ifp/postgres"}
    images = [*expected.topo["images"]["third_party"],
              *(e for e in expected.topo["images"]["built"] if "hardening" in e)]
    for image in images:
        assert set(image["hardening"]) <= set(HARDENING_KEYS), image["name"]
        if not (image["name"].startswith("ifp/") and expected.in_house(image["name"])):
            assert image.get("hardening_note"), f"{image['name']}: say what was left out and why"


QUIET_PER_CELL = (
    # OPA logs every request, also its own health check; the registry logs every request, and the
    # builder asks it for work every 2 seconds.
    ["opa", "registry-api"]
    # The always-on loops and the services they call on every round (owner's decision on JWL-08).
    + ["tick-ingest", "tick-replay", "sample-system", "api-door", "systems-query", "session-service",
       "audit-service", "catalog-api"]
    # The Neo4j slots log every run of the slot they serve.
    + [f"neo4j-slot-{nn:02d}" for nn in range(1, 11)]  # the pool of 10 (topology.md 9.2)
    # The steward instances load their copy again on a second start, after the welcome text (branch 55).
    + ["neo4j-steward-a", "neo4j-steward-b", "neo4j-steward-allwalls-a", "neo4j-steward-allwalls-b"]
)


def test_only_the_noisy_services_are_kept_out_of_the_foreground_output(expected, rendered):
    """Lines that come every few seconds would push the welcome text off the screen of a plain
    "docker compose up" (JWL-08). Exactly these services are kept out; every other one is shown."""
    quiet = {name for name, service in rendered.services.items() if service.get("attach") is False}
    assert quiet == {name for name, entry in expected.services.items() if entry.get("attach") is False}
    assert quiet == {f"{name}-{cell}" for name in QUIET_PER_CELL for cell in ("eu", "us")}
    assert all(service.get("attach", True) in (True, False) for service in rendered.services.values())


def test_logging_on_every_service(expected, rendered):
    log = expected.conv["logging"]
    want = {"driver": log["driver"],
            "options": {"max-size": str(log["max_size"]), "max-file": str(log["max_file"])}}
    for name, service in rendered.services.items():
        assert service["logging"] == want, name


# -- environment -----------------------------------------------------------------------------

def _tokens_table_defaults() -> dict[str, str]:
    """Rows of tokens.md, section 7.2: variable -> default."""
    text = TOKENS.read_text(encoding="utf-8")
    section = text.split("### 7.2 Other secrets", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `([A-Z0-9_]+)` \| (.+?) \|", section, re.M)
    return {name: ("" if default.strip() == "empty" else default.strip().strip("`")) for name, default in rows}


def _demo_default(variable: str) -> str | None:
    """The rule of tokens.md, section 7.1."""
    match = re.fullmatch(r"IFP_(?:([A-Z]{2})_)?PW_([A-Z0-9_]+)", variable)
    if not match:
        return None
    cell, role = match.groups()
    role = role.lower().replace("_", "-")
    return f"demo-{cell.lower()}-{role}" if cell else f"demo-{role}"


def test_environment(expected, rendered):
    common = expected.conv["common_env"]
    table = _tokens_table_defaults()
    for name, entry in expected.services.items():
        want = {}
        if in_house(expected, entry):
            cell = entry["_cell"]
            want["IFP_CELL"] = cell
            want["IFP_REGION"] = cell.upper()
            want["IFP_SERVICE"] = expected.identity(name)
            want["IFP_KEYS_DIR"] = common["IFP_KEYS_DIR"]
            want["IFP_LOG_LEVEL"] = common["IFP_LOG_LEVEL"]
        for key, value in (entry.get("env") or {}).items():
            def with_default(match):
                variable = match.group(1)
                default = _demo_default(variable) or table[variable]
                return "${%s:-%s}" % (variable, default)
            want[key] = SECRET.sub(with_default, str(value))
        have = {k: str(v) for k, v in (rendered.services[name].get("environment") or {}).items()}
        assert have == want, name


def test_defaults_written_in_topology_agree_with_tokens_table(expected, rendered):
    table = _tokens_table_defaults()
    seen = set()
    for service in rendered.services.values():
        for value in (service.get("environment") or {}).values():
            for variable, default in re.findall(r"\$\{([A-Z0-9_]+):-([^}]*)\}", str(value)):
                if variable in table:
                    assert default == table[variable], variable
                    seen.add(variable)
                elif variable == "IFP_WEB_DEV":
                    assert default == "", "api/edge.md, section 3: empty = the built files"
                else:
                    assert default == _demo_default(variable), variable
    assert {"IFP_KC_SECRET_PORTAL_EU", "IFP_KC_SECRET_PORTAL_US",
            "IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD", "IFP_LOCAL_ROUTE", "IFP_EGRESS_ALLOW",
            "IFP_HOSTED_BASE_URL", "IFP_HOSTED_MODEL", "ANTHROPIC_API_KEY", "IFP_DEMO_DATE"} <= seen


def test_demo_secret_defaults_of_the_contract_are_those_of_the_token_contract(expected):
    """conventions.demo_secret_defaults repeats tokens.md, section 7 (7.1 the rule, 7.2 the table)."""
    table = _tokens_table_defaults()
    defaults = expected.conv["demo_secret_defaults"]
    assert defaults["rule"] == {
        "cell": {"name": "IFP_<CELL>_PW_<ROLE>", "default": "demo-<cell>-<role>"},
        "global": {"name": "IFP_PW_<ROLE>", "default": "demo-<role>"},
    }
    assert _demo_default("IFP_EU_PW_PG_RECORD") == "demo-eu-pg-record"
    assert _demo_default("IFP_PW_PG_IDENTITY") == "demo-pg-identity"
    for variable, default in defaults["other"].items():
        for cell in expected.cells:
            assert table[variable.replace("<CELL>", cell.upper())] == default.replace("<cell>", cell)
    assert expected.services["edge"]["env"]["EDGE_WEB_DEV"] == "${IFP_WEB_DEV:-}"


def test_no_keycloak_administrator(rendered):
    """api/keycloak-realm.md, 9.5: the stack runs without any Keycloak administrator."""
    for path in rendered.paths:
        assert "KC_BOOTSTRAP_ADMIN" not in rendered.texts[path], path
        assert "IFP_KC_ADMIN_PASSWORD" not in rendered.texts[path], path


def test_demo_secret_lines_are_marked(rendered):
    for path in rendered.paths:
        for number, line in enumerate(rendered.texts[path].splitlines(), 1):
            if re.search(r"\$\{[A-Z0-9_]+:-demo-", line):
                assert line.rstrip().endswith("# DEMO"), f"{path}:{number}"


def test_cell_facts_reach_the_services(rendered):
    for cell, port, synthetic in (("eu", "8090", "false"), ("us", "8091", "true")):
        env = rendered.services[f"llm-gateway-{cell}"]["environment"]
        assert env["CELL_SYNTHETIC_DEMO"] == synthetic
        assert env["ANTHROPIC_API_KEY"] == "${ANTHROPIC_API_KEY:-}"
        assert rendered.services[f"api-door-{cell}"]["environment"]["DOOR_PORT"] == port
        assert rendered.services[f"record-db-{cell}"]["environment"]["IFP_REGION"] == cell.upper()
    assert rendered.services["xregion-broker"]["environment"]["IFP_CELL"] == "global"
    assert rendered.services["xregion-broker"]["environment"]["IFP_REGION"] == "GLOBAL"
    assert rendered.services["welcome"]["environment"]["WELCOME_HOSTED_ROUTE"] == "${ANTHROPIC_API_KEY:+on}"


# -- networks ----------------------------------------------------------------------------------

def test_networks_of_every_service(expected, rendered):
    for name, entry in expected.services.items():
        service = rendered.services[name]
        nets = rendered.networks_of(service)
        assert set(nets) == set(entry.get("networks") or []), name
        if entry.get("network_mode"):
            assert service["network_mode"] == entry["network_mode"], name
        elif not entry.get("networks"):
            assert service["network_mode"] == "none", f"{name}: no network means none, not the default one"
        else:
            assert "network_mode" not in service, name
        aliases = entry.get("network_aliases") or {}
        for net, value in nets.items():
            assert value.get("aliases", []) == aliases.get(net, []), f"{name} on {net}"


def test_network_definitions(expected, rendered):
    assert set(rendered.networks) == set(expected.networks)
    for name, want in expected.networks.items():
        have = rendered.networks[name]
        assert have["internal"] is want["internal"], name
        assert have["ipam"]["config"] == [{"subnet": want["subnet"]}], name
        assert set(have) == {"internal", "ipam"}, f"{name}: no external or renamed network"
    subnets = [n["ipam"]["config"][0]["subnet"] for n in rendered.networks.values()]
    assert len(subnets) == len(set(subnets)), "every network has its own subnet"


def test_network_members_are_exactly_the_listed_ones(expected, rendered):
    members: dict[str, set] = {name: set() for name in rendered.networks}
    for name, service in rendered.services.items():
        for net in rendered.networks_of(service):
            members[net].add(name)
    for name, want in expected.networks.items():
        assert members[name] == want["members"], name


def test_only_the_listed_networks_have_a_route_out(expected, rendered):
    open_networks = {n for n, v in rendered.networks.items() if not v["internal"]}
    want = {"public", "fetch-egress"}
    for cell in expected.cells:
        want |= {f"{cell}-egress", f"{cell}-systems-door"}
    assert open_networks == want


def test_no_network_joins_the_two_cells(expected, rendered):
    for name, net in expected.networks.items():
        cells = {expected.services[m]["_cell"] for m in net["members"]} - {"global"}
        assert len(cells) <= 1, f"{name} joins {sorted(cells)}"


# -- volumes -------------------------------------------------------------------------------------

def _expected_mounts(expected, name):
    entry = expected.services[name]
    cell = entry["_cell"]
    keys_dir = expected.conv["common_env"]["IFP_KEYS_DIR"]
    mounts = []
    keys = entry.get("keys") or {}
    if keys.get("own"):
        mounts.append((f"{cell}-keys", f"{keys_dir}/own", True, f"private/{expected.identity(name)}"))
    if keys.get("public"):
        mounts.append((f"{cell}-keys", f"{keys_dir}/public", True, "public"))
    for vol in entry.get("volumes") or []:
        mounts.append((vol["volume"], vol["mount"], bool(vol["ro"]), vol.get("subpath")))
    return mounts


def _rendered_mounts(service):
    out = []
    for mount in service.get("volumes") or []:
        assert isinstance(mount, dict), "long form only"
        assert set(mount) <= {"type", "source", "target", "read_only", "volume"}
        out.append((mount["source"], mount["target"], mount["read_only"],
                    (mount.get("volume") or {}).get("subpath")))
    return out


def test_mounts_of_every_service(expected, rendered):
    for name in expected.services:
        assert _rendered_mounts(rendered.services[name]) == _expected_mounts(expected, name), name


def test_no_container_gets_a_volume_without_a_name(expected, rendered):
    """An image can declare volume paths itself. Docker makes a volume without a name for
    every such path that a container does not cover, at every start, and "docker compose
    down" leaves it behind. The contract lists the paths (declared_volumes); every service
    that runs the image covers each with a named volume or a memory file system."""
    entries = [*expected.topo["images"]["third_party"], *expected.topo["images"]["built"]]
    declared = {e["name"]: e["declared_volumes"] for e in entries if "declared_volumes" in e}
    assert declared == {
        "apache/kafka:4.4.0": ["/etc/kafka/secrets", "/mnt/shared/config", "/var/lib/kafka/data"],
        "ifp/postgres": ["/var/lib/postgresql"],
        "ifp/neo4j-slot": ["/data", "/logs"],  # from the base image neo4j:5.26.35-community (NSI-09)
    }, "what docker image inspect shows for the images of this file (Config.Volumes)"
    seen = set()
    for name, entry in expected.services.items():
        if entry.get("build"):
            image = expected.image_entry(entry["build"])[0]
        else:
            (image,) = [e for e in expected.topo["images"]["third_party"] if e["name"] == entry["image"]]
        service = rendered.services[name]
        covered = {mount["target"] for mount in service.get("volumes") or []}
        covered |= {mount.split(":", 1)[0] for mount in service.get("tmpfs") or []}
        for path in image.get("declared_volumes") or []:
            assert path in covered, f"{name}: {path} would get a volume without a name"
            seen.add(image["name"])
    assert seen == set(declared), "every image that declares a volume is used"
    assert rendered.services["kafka-eu"]["tmpfs"] == ["/etc/kafka/secrets", "/mnt/shared/config"]


def test_volume_definitions(expected, rendered):
    assert set(rendered.volumes) == set(expected.volumes)
    for name, value in rendered.volumes.items():
        assert value == {}, f"{name}: a plain named volume"


def test_every_volume_has_one_writer(expected, rendered):
    for name, vol in expected.volumes.items():
        writers = set()
        for service_name, service in rendered.services.items():
            for source, _target, read_only, _subpath in _rendered_mounts(service):
                if source == name and not read_only:
                    writers.add(service_name)
        allowed = {vol["writer"], vol.get("prepared_by")} - {None}
        assert vol["writer"] in writers, f"{name}: its writer does not mount it"
        assert writers <= allowed, f"{name}: also written by {sorted(writers - allowed)}"


def test_a_cell_volume_is_not_mounted_in_the_other_cell(expected, rendered):
    for name, service in rendered.services.items():
        cell = expected.services[name]["_cell"]
        for source, *_ in _rendered_mounts(service):
            owner = expected.volumes[source]["_cell"]
            assert owner in (cell, "global") or cell == "global", f"{name} mounts {source}"


def test_private_keys_are_mounted_by_their_owner_only(expected, rendered):
    # JKI-08 (job-keys-init.md): each private folder is mounted by its owner only, keys read-only;
    # with services/volumes-init/tests test_10 also JVI-08 (job-volumes-init.md).
    for name, service in rendered.services.items():
        for source, target, read_only, subpath in _rendered_mounts(service):
            if not source.endswith("-keys"):
                continue
            if expected.services[name].get("build") in ("ifp/volumes-init", "ifp/keys-init"):
                continue  # the two jobs that prepare and fill the volume
            assert read_only and subpath, f"{name}: keys are mounted read-only, by sub-path"
            if subpath.startswith("private/"):
                assert subpath == f"private/{expected.identity(name)}", name


def test_private_key_folders_are_identities_of_the_token_contract(rendered):
    """tokens.md, section 1.3 lists who has a signing key; volumes-init makes those folders."""
    text = TOKENS.read_text(encoding="utf-8")
    section = text.split("### 1.3 Who has a signing key", 1)[1].split("Services that only verify", 1)[0]
    identities = set(re.findall(r"`([a-z0-9-]+)`", section))
    assert {"portal", "query-api", "agent-risk-m001", "sys-sample-dashboard", "wall-tests"} <= identities
    mounted = set()
    for service in rendered.services.values():
        for source, _target, _read_only, subpath in _rendered_mounts(service):
            if source.endswith("-keys") and subpath and subpath.startswith("private/"):
                mounted.add(subpath[len("private/"):])
    assert mounted <= identities, f"no key folder for {sorted(mounted - identities)}"
    assert mounted == identities, f"identities nobody mounts: {sorted(identities - mounted)}"


# -- health and start-up order ---------------------------------------------------------------------

def test_health_checks(expected, rendered):
    base_timing = expected.conv["healthcheck_timing"]
    overrides = expected.conv["healthcheck_timing_overrides"]
    assert set(overrides) == {"keycloak", "llama", "kafka", "tei", "neo4j"}
    for name, entry in expected.services.items():
        have = rendered.services[name].get("healthcheck")
        if not entry.get("healthcheck"):
            assert have is None, f"{name}: a job has no health check"
            assert entry["kind"] == "job" or entry.get("profile"), name
            continue
        text = expected.conv["healthchecks"][entry["healthcheck"]]
        cell = entry["_cell"]
        if cell != "global":
            text = text.replace("<systems_port>", str(expected.cells[cell]["systems_port"]))
        test = json.loads(text)
        timing = {**base_timing, **overrides.get(entry["healthcheck"], {})}
        # In a Compose file a literal $ is written $$ (Compose would read $line as a variable).
        assert [part.replace("$$", "$") for part in have["test"]] == test, name
        assert not any(re.search(r"(?<!\$)\$(?!\$)", part) for part in have["test"]), name
        assert have["interval"] == timing["interval"], name
        assert have["timeout"] == timing["timeout"], name
        assert have["retries"] == timing["retries"], name
        assert have["start_period"] == timing["start_period"], name
        assert have["start_interval"] == timing["start_interval"] == "2s", name
        assert set(have) == {"test", "interval", "timeout", "retries", "start_period",
                             "start_interval"}, name
    assert base_timing == {"interval": "30s", "timeout": "5s", "retries": 4, "start_period": "120s",
                           "start_interval": "2s"}
    slow = {n: s["healthcheck"]["start_period"] for n, s in rendered.services.items()
            if s.get("healthcheck") and s["healthcheck"]["start_period"] != base_timing["start_period"]}
    assert slow and set(slow.values()) == {"300s"}
    assert all(set(value) == {"start_period"} for value in overrides.values()), (
        "no probe needs a longer time limit than the others")


def test_no_probe_starts_a_python_or_a_java_program(expected, rendered):
    """A probe runs in every container for as long as the stack runs: with 102 containers the
    cost of the probe decides the idle load. bash built-ins, or one small program."""
    checks = expected.conv["healthchecks"]
    assert set(checks) == {"in_house", "postgres", "keycloak", "opa", "caddy_edge",
                           "caddy_door", "llama", "tei", "kafka", "neo4j"}
    for name, text in checks.items():
        test = json.loads(text)
        assert test[0] in ("CMD", "CMD-SHELL"), name
        assert "python" not in text and "java" not in text and ".sh" not in text, name
        if "/dev/tcp/" in text:
            assert test[:3] == ["CMD", "bash", "-c"], f"{name}: bash by name, never /bin/sh"
    used = {e["healthcheck"] for e in expected.services.values() if e.get("healthcheck")}
    assert used == set(checks), "no probe that nobody uses"
    in_house_checks = {e["healthcheck"] for e in expected.services.values()
                       if e.get("healthcheck") and e.get("build") and expected.from_python_base(e["build"])}
    assert in_house_checks == {"in_house"}
    assert "GET /healthz " in checks["in_house"] and "/dev/tcp/127.0.0.1/8000" in checks["in_house"]
    assert "GET /readyz " in checks["neo4j"]


def test_the_opa_probe_can_fail(expected):
    """One comparison has the result "false" when OPA is down, and "opa eval --fail" exits 0.
    In two steps a failed comparison leaves the query without a result: exit 1."""
    test = json.loads(expected.conv["healthchecks"]["opa"])
    assert test[:4] == ["CMD", "/opa", "eval", "--fail"]
    assert re.fullmatch(r"r := http\.send\(\{.*\}\); r\.status_code == 200", test[4])


def test_bash_health_checks_keep_their_dollar_signs(rendered):
    """In a Compose file every $ of a bash check is written $$."""
    seen = 0
    for path in rendered.paths:
        for line in rendered.texts[path].splitlines():
            if "/dev/tcp/" in line:
                seen += 1
                assert "bash" in line, line.strip()[:80]
                assert '\\"$$line\\"' in line or '\\"$$(head' in line, line.strip()[:80]
                assert not re.search(r"(?<!\$)\$(?!\$)", line), line.strip()[:80]
    assert seen >= 82, "the in-house services, 28 Neo4j slots and steward instances, 2 Kafka, 2 embedding, 1 Keycloak in the default start"


def test_depends_on(expected, rendered):
    for name, entry in expected.services.items():
        have = {k: v["condition"] for k, v in (rendered.services[name].get("depends_on") or {}).items()}
        want = {k: CONDITIONS[v] for k, v in (entry.get("depends_on") or {}).items()}
        if entry.get("build") and builder_of(expected, entry["build"]) != name:
            want[builder_of(expected, entry["build"])] = "service_started"
        assert have == want, name
        for value in (rendered.services[name].get("depends_on") or {}).values():
            assert set(value) == {"condition"}, name


def test_healthy_is_only_asked_of_services_with_a_health_check(expected):
    for name, entry in expected.services.items():
        for other, condition in (entry.get("depends_on") or {}).items():
            target = expected.services[other]
            if condition == "healthy":
                assert target.get("healthcheck"), f"{name} waits for {other} to be healthy"
            if condition == "completed":
                assert target["kind"] == "job", f"{name} waits for {other} to complete"


def test_default_start_never_waits_for_a_profile_service(expected):
    for name, entry in expected.services.items():
        if entry.get("profile"):
            continue
        for other in entry.get("depends_on") or {}:
            assert not expected.services[other].get("profile"), f"{name} waits for {other}"


# -- ports and budget -------------------------------------------------------------------------------

def test_ports(expected, rendered):
    for name, entry in expected.services.items():
        assert (rendered.services[name].get("ports") or []) == (entry.get("ports") or []), name


def test_memory_budget(expected, rendered):
    """The contract's budget adds up with the contract's figures; what is rendered fits too."""
    budget = expected.topo["memory_budget"]
    default = {n: e for n, e in expected.services.items()
               if not e.get("profile") and e["kind"] == "service"}
    contract = {n: e["mem_mb"] for n, e in default.items()}
    assert sum(contract.values()) == budget["total_default_start"]
    assert budget["ceiling"] == 74752 == 73 * 1024  # from branch 54 (topology.md 7.1 and 9.9): the accepted host figure of 73 GiB
    in_global = sum(v for n, v in contract.items() if default[n]["_cell"] == "global")
    assert in_global == budget["global_standing"]
    for cell in expected.cells:
        in_cell = sum(v for n, v in contract.items() if default[n]["_cell"] == cell)
        assert in_cell == budget["per_cell_standing"], cell
    assert len(contract) == (budget["containers_default_start"]["global_standing"]
                             + len(expected.cells) * budget["containers_default_start"]["per_cell_standing"])

    standing = {n: int(s["mem_limit"][:-1]) for n, s in rendered.services.items()
                if not s.get("profiles") and expected.services[n]["kind"] == "service"}
    assert standing == contract
    assert sum(standing.values()) == budget["ceiling"], "exactly the ceiling of limits in the default start"


# -- identities ------------------------------------------------------------------------------------

def test_identities_file_lists_who_has_a_signing_key(expected):
    """api/jobs.md, section 2: deploy/compose/identities.json, used by volumes-init and keys-init."""
    from conftest import ROOT
    document = json.loads((ROOT / expected.conv["compose_files"]["identities"]).read_text(encoding="utf-8"))
    assert set(document) == {"identities"}
    have = document["identities"]
    assert have == sorted(set(have)), "sorted, no name twice"
    text = TOKENS.read_text(encoding="utf-8")
    section = text.split("### 1.3 Who has a signing key", 1)[1].split("Services that only verify", 1)[0]
    want = set(re.findall(r"`([a-z0-9-]+)`", section))
    systems = ROOT / "systems"
    if systems.is_dir():
        want |= {f"sys-{item.name}" for item in systems.iterdir() if item.is_dir()}
    assert set(have) == want
    verify_only = {"audit-anchor", "neo4j-steward-a", "neo4j-steward-b", "neo4j-steward-allwalls-a",
                   "neo4j-steward-allwalls-b", *(f"neo4j-slot-{n:02d}" for n in range(1, 11))}
    assert not verify_only & set(have)
