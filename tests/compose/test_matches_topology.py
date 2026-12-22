"""Everything topology.yaml says is in the Compose files, and nothing else is."""

from __future__ import annotations

import json
import re
import shlex

from conftest import BUILDER_PREFIX, TOKENS

CONDITIONS = {
    "started": "service_started",
    "healthy": "service_healthy",
    "completed": "service_completed_successfully",
}
IN_HOUSE_ALSO = {"ifp/ontop"}          # deploy/README.md, "Choices"
# The two doors: read-only root, /tmp in memory, no capability, no new privileges
# (api/edge.md, section 2; deploy/README.md, "Choices").
HARDENED_ALSO = {"ifp/edge", "ifp/api-door"}
# The probe of the contract cannot fail (deploy/README.md, "Choices"): last word replaced.
QUERY_REPLACED = {
    "opa": 'r := http.send({"method":"GET","url":"http://127.0.0.1:8181/health","raise_error":false});'
           " r.status_code == 200",
}
# A setting a service contract names and topology.yaml does not list (deploy/README.md,
# "Choices"; api/edge.md, sections 3 and 10).
EXTRA_ENV = {"edge": {"EDGE_WEB_DEV": "${IFP_WEB_DEV:-}"}}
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
    image = entry.get("build")
    return bool(image) and (image == "ifp/python-base" or expected.from_python_base(image)
                            or image in IN_HOUSE_ALSO)


# -- services ------------------------------------------------------------------------------

def test_every_topology_service_is_present_and_nothing_else(expected, rendered):
    assert set(rendered.services) == set(expected.services)


def test_container_count_of_the_default_start(expected, rendered):
    default = [n for n, s in rendered.services.items() if not s.get("profiles")]
    counts = expected.topo["memory_budget"]["containers_default_start"]
    assert len(default) == counts["total"] == 121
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
                assert re.fullmatch(re.escape(entry["image"]) + r"@sha256:[0-9a-f]{64}", service["image"]), name
            else:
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


def test_profiles(expected, rendered):
    for name, entry in expected.services.items():
        want = [entry["profile"]] if entry.get("profile") else None
        assert rendered.services[name].get("profiles") == want, name
    assert {e["profile"] for e in expected.services.values() if e.get("profile")} == {"test", "dev"}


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
    for name, entry in expected.services.items():
        want = "no" if entry["kind"] == "job" else expected.conv["in_house_defaults"]["restart"]
        assert rendered.services[name]["restart"] == want, name


def test_in_house_defaults(expected, rendered):
    defaults = expected.conv["in_house_defaults"]
    notes = expected.build_notes()
    for name, entry in expected.services.items():
        service = rendered.services[name]
        if entry.get("build") in HARDENED_ALSO:
            assert service["read_only"] is True, name
            assert service["tmpfs"] == defaults["tmpfs"], name
            assert service["cap_drop"] == ["ALL"], name
            assert service["security_opt"] == defaults["security_opt"], name
            for key in ("user", "init", "cap_add"):
                assert key not in service, f"{name}: {key} is not set for a door"
            continue
        if not in_house(expected, entry):
            for key in ("user", "read_only", "tmpfs", "init", "cap_drop", "cap_add", "security_opt"):
                assert key not in service, f"{name}: {key} is only for in-house images"
            continue
        root = "runs as root" in notes.get(entry["build"], "")
        assert service["user"] == ("0:0" if root else defaults["user"]), name
        assert service["read_only"] is True, name
        assert service["tmpfs"] == defaults["tmpfs"], name
        assert service["init"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert service["security_opt"] == defaults["security_opt"], name
        if root:
            assert service["cap_add"] == ["CHOWN", "DAC_OVERRIDE", "FOWNER"], name
        else:
            assert "cap_add" not in service, name
    roots = {n for n, s in rendered.services.items() if s.get("user") == "0:0"}
    assert roots == {"volumes-init", *(f"volumes-init-{c}" for c in expected.cells)}
    doors = {n for n, e in expected.services.items() if e.get("build") in HARDENED_ALSO}
    assert doors == {"edge", *(f"api-door-{c}" for c in expected.cells)}
    with_ports = {n for n, s in rendered.services.items() if s.get("ports")}
    assert with_ports == doors, "every container with a host port is hardened"


def test_only_opa_is_kept_out_of_the_foreground_output(rendered):
    """OPA logs every request, also its own health check. Its lines would push the welcome
    text off the screen of a plain "docker compose up". Every other service is shown."""
    quiet = {name for name, service in rendered.services.items() if service.get("attach") is False}
    assert quiet == {"opa-eu", "opa-us"}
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
        for key, value in {**(entry.get("env") or {}), **EXTRA_ENV.get(name, {})}.items():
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
    assert set(overrides) == {"keycloak", "llama", "kafka", "ontop", "tei"}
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
        if entry["healthcheck"] in QUERY_REPLACED:
            assert test[:3] == ["CMD", "/opa", "eval"] and "--fail" in test
            test = test[:-1] + [QUERY_REPLACED[entry["healthcheck"]]]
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
    slow = {n: s["healthcheck"]["start_period"] for n, s in rendered.services.items()
            if s.get("healthcheck") and s["healthcheck"]["start_period"] != "30s"}
    assert slow and set(slow.values()) == {"300s"}
    assert rendered.services["kafka-eu"]["healthcheck"]["timeout"] == "15s"


def test_bash_health_checks_keep_their_dollar_signs(rendered):
    """In a Compose file every $ of the keycloak and tei checks is written $$."""
    for path in rendered.paths:
        for line in rendered.texts[path].splitlines():
            if "/dev/tcp/" in line:
                assert '\\"$$line\\"' in line and "bash" in line, line.strip()[:80]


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
    assert budget["ceiling"] == 48 * 1024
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
    assert sum(standing.values()) == budget["ceiling"], "exactly 48 GiB of limits in the default start"


# -- identities ------------------------------------------------------------------------------------

def test_identities_file_lists_who_has_a_signing_key():
    """api/jobs.md, section 2: deploy/compose/identities.json, used by volumes-init and keys-init."""
    from conftest import ROOT
    document = json.loads((ROOT / "deploy" / "compose" / "identities.json").read_text(encoding="utf-8"))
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
    verify_only = {"audit-anchor", "ontop-steward", "ontop-steward-allwalls",
                   *(f"ontop-slot-{n:02d}" for n in range(1, 11))}
    assert not verify_only & set(have)
