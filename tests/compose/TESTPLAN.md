# Test plan: the Compose files

Full plan: `docs/test-plans/compose-files.md` (CPS-01 to CPS-31). The files under test are
`compose.yaml`, `deploy/compose/global.yaml`, the cell template, the two rendered cell files and
the renderer `tools/render_compose.py`. The tests read `docs/contracts/topology.yaml` on their own
and compare it with the committed files; they need no running container.

## How to run

```
docker build -f tools/render.Dockerfile --target test .
```

The build renders the files again (stage `check`, `render_compose.py --check`) and then runs
`pytest tests/compose` inside the image (stage `test`). The L4 cases run on the running platform,
with the scripts named in the table.

## Measured run

24 Dec 2026, branch 37: **77 passed in 3.60 s**; the whole build took 25 s (only the Python base
image was cached). Docker Desktop on Windows.

24 Dec 2026, branch 39: **91 passed in 2.20 s** (77 and the new CPS-09, DBO-11 through the table and
CPS-31 tests); the whole build took 11 s.

## Cases

Files in the column "Where" are in `tests/compose/` unless a path is given. "Through the table"
means the test compares the rendered files with `topology.yaml`; the rule of the case holds because
the table says so, and no test asserts the rule on its own.

| Case | Level | Where | What is checked | State |
|---|---|---|---|---|
| CPS-01 | L1 | `test_rendered_is_current.py::test_root_file_names_the_project_and_includes_the_three_files` | the project name is `ifp`; `compose.yaml` holds only the name and the include of the three files. `docker compose config --quiet` itself (valid, no warning about an unset variable) is not run by any test: `deploy/README.md` section 3 asks for it by hand after a change | partly: project name pass (L1, branch 37 run); `docker compose config` no test |
| CPS-02 | L1 | `test_rendered_is_current.py::test_committed_files_are_not_stale`, `test_check_mode_agrees`, `test_renderer_writes_every_file_the_contract_names`, `test_cell_files_are_the_template_filled_in`, `test_generated_files_say_so`, `test_no_placeholder_is_left_in_a_file_compose_reads`; stage `check` of `tools/render.Dockerfile` | the renderer's output is byte for byte the committed files; both cell files are the template filled in | pass (L1, branch 37 run) |
| CPS-03 | L1 | `test_rendered_is_current.py::test_no_name_is_defined_twice`; `test_matches_topology.py::test_every_topology_service_is_present_and_nothing_else`, `test_network_definitions`, `test_volume_definitions` | no service, network or volume is defined twice across the three files; the names are exactly those of the topology. The `-eu`/`-us` suffix and `eu-`/`us-` prefix rule is not asserted on its own (only through the table) | partly: duplicates pass (L1, branch 37 run); naming rule through the table only |
| CPS-04 | L1 | `test_matches_topology.py::test_container_count_of_the_default_start`, `test_every_topology_service_is_present_and_nothing_else` | 121 containers in the default start and the job count of `memory_budget`; every service of the topology is there. The per-cell figures (10 slots, 2 steward endpoints, 8 agents, 4 query APIs, 6 database servers) are not counted by any test | partly: total pass (L1, branch 37 run); per-cell counts no test |
| CPS-05 | L1 | `test_handover_rules.py::test_only_the_doors_publish_ports_and_only_on_loopback`; `test_matches_topology.py::test_ports` | exactly 8080, 8081, 8082 (`edge`), 8090, 8091 (`api-door-<cell>`), each on `127.0.0.1`; no host network mode | pass (L1, branch 37 run); also L4 in `tests/skeleton/check.sh` part 2 and `tests/wall/check.sh` part 3 |
| CPS-06 | L1 | `test_handover_rules.py::test_no_bind_mount_and_no_docker_socket`, `test_volumes_are_plain_named_volumes`; `test_matches_topology.py::test_no_container_gets_a_volume_without_a_name`, `test_mounts_of_every_service` | long-form named volumes only, no bind, no `docker.sock`; every `declared_volumes` path of an image is covered by a named volume or a tmpfs | pass (L1, branch 37 run); running stack: `tests/skeleton/check.sh` part 1 ("every volume in use has a name") |
| CPS-07 | L1 | `test_matches_topology.py::test_network_definitions`, `test_only_the_listed_networks_have_a_route_out` | internal flag as listed; only `public`, `fetch-egress`, `<cell>-egress`, `<cell>-systems-door` are not internal; every network has its own explicit /24 | pass (L1, branch 37 run) |
| CPS-08 | L1 | `test_matches_topology.py::test_networks_of_every_service`, `test_network_members_are_exactly_the_listed_ones` | every service's networks (and aliases) equal the network table; every network's members equal the table | pass (L1, branch 37 run) |
| CPS-09 | L1 | - | no test reads `allowed_calls` of `topology.yaml` and checks that each allowed call has a shared network. (The wall suite derives "strangers" from the networks themselves and probes them at L4: `tests/wall/check.sh` part 2) | no test |
| CPS-10 | L1 | `test_matches_topology.py::test_network_members_are_exactly_the_listed_ones`; `test_no_network_joins_the_two_cells` | each `<cell>-agent-*` network has the members of the table (the agent, `ask-service`, `query-api`, `llm-gateway`; `agent-hostile` joins `agent-client-m001`'s in profile `test`) | pass (L1, branch 37 run), through the table |
| CPS-11 | L1 | `test_matches_topology.py::test_network_members_are_exactly_the_listed_ones`; `test_local_model.py::test_llc_07_llc_08_only_the_gateway_shares_a_network_with_the_model` | the members of record, audit, steward, live and identity networks equal the table | pass (L1, branch 37 run), through the table |
| CPS-12 | L1 | `test_matches_topology.py::test_no_network_joins_the_two_cells`, `test_a_cell_volume_is_not_mounted_in_the_other_cell`, `test_private_keys_are_mounted_by_their_owner_only`; `test_local_model.py::test_llc_09_both_cells_read_the_one_volume_that_model_fetch_writes`; `services/keys-init/tests/test_keys_init.py::test_15_two_cells_share_no_key` | no network holds services of both cells; no cell volume is mounted by the other cell; the shared `models` volume is read-only in both; the two cells' keys differ | pass (L1, branch 37 run) |
| CPS-13 | L1 | `test_handover_rules.py::test_every_running_service_has_a_memory_limit_and_log_rotation`; `test_matches_topology.py::test_memory_limit_and_shm_size`, `test_logging_on_every_service`, `test_memory_budget` | every service has a memory limit and json-file rotation; the standing services of the default start add up to exactly 49,152 MiB. The sum is asserted, not printed | pass (L1, branch 37 run) |
| CPS-14 | L1 | `test_matches_topology.py::test_health_checks`, `test_no_probe_starts_a_python_or_a_java_program`, `test_the_opa_probe_can_fail`, `test_bash_health_checks_keep_their_dollar_signs`; `test_local_model.py::test_the_memory_limit_and_the_slow_start_of_the_model_server` | every standing service has the probe and timing of its kind; jobs have none | pass (L1, branch 37 run) |
| CPS-15 | L1 | `test_matches_topology.py::test_depends_on`, `test_healthy_is_only_asked_of_services_with_a_health_check`, `test_default_start_never_waits_for_a_profile_service`; `test_local_model.py::test_llc_12_nothing_waits_for_the_local_model`; `test_dependency_graph.py` (4 tests, branch 55) | every service's `depends_on` and condition equal the table; and the four graph rules on their own: no cycle (builders included); every service that mounts a volume a `volumes-init` job prepares waits for that job to complete successfully, directly or through a service it waits for (also JVI-05, `job-volumes-init.md`); only `welcome` waits for `first-builds-<cell>`; every job has a dependant except `welcome` (the last job) and the jobs of the profile `test` | through the table: pass (L1, branch 37 run); the four graph rules: written in branch 55, 95 passed on a developer's host (`pytest tests/compose`, 2026-12-26); to run in the image |
| CPS-16 | L1 | - | no test computes what `docker compose up portal-eu ask-service-eu` would start | no test |
| CPS-17 | L1 | `test_matches_topology.py::test_in_house_defaults`, `test_hardening_of_every_container_is_what_the_contract_says`, `test_no_container_is_left_without_hardening`; `test_handover_rules.py::test_nothing_widens_a_container` | in-house: user 10001, read-only root, tmpfs `/tmp`, init, `cap_drop ALL`, `no-new-privileges` (the `volumes-init` jobs run as root with three file rights); every other container carries its image entry's hardening | pass (L1, branch 37 run) |
| CPS-18 | L1 | `test_handover_rules.py::test_no_secret_is_written_down`, `test_repository_hygiene_files`; `test_matches_topology.py::test_demo_secret_lines_are_marked`, `test_defaults_written_in_topology_agree_with_tokens_table` | in the Compose files every default is `demo-...` or a public setting, marked `# DEMO`; no `sk-ant-` or private key; `.gitignore` and `.dockerignore` list `.env`. The repository is not searched for `.env` files or secrets (the test image holds only the Compose files) | partly: Compose files pass (L1, branch 37 run); repository search: `tools/dod_check.sh`, DoD 10 (branch 55, static part ok on a developer's host) |
| CPS-19 | L1 | `test_matches_topology.py::test_cell_facts_reach_the_services`, `test_environment`; `test_handover_rules.py::test_no_secret_is_written_down` | both `llm-gateway-<cell>` get `ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY:-}"`; every service's environment equals the table (so no other service gets the key; `welcome` gets only the flag `${ANTHROPIC_API_KEY:+on}`) | pass (L1, branch 37 run) |
| CPS-20 | L1 | `test_matches_topology.py::test_profiles`, `test_builder_profiles_follow_their_users`, `test_default_start_never_waits_for_a_profile_service` | exactly the profiles `test` and `dev`; each service's profile equals the table; the default start needs no profile | pass (L1, branch 37 run) |
| CPS-21 | L1 | `test_matches_topology.py::test_image_of_every_service`, `test_each_built_image_is_built_once_by_a_service_that_never_runs`, `test_dockerfile_folders_named_in_the_contract`; `test_handover_rules.py::test_images_are_the_ones_the_contract_names`, `test_a_builder_never_runs`; `test_local_model.py::test_llc_13_the_image_is_pinned_by_its_fingerprint` | third-party images as listed, no moving tag without a digest, llama.cpp by digest; in-house images built from the repository by an `image-*` builder, never pulled | pass (L1, branch 37 run) |
| CPS-22 | L1 | `test_handover_rules.py::test_files_are_clean_text`, `test_repository_hygiene_files` | the Compose files: LF only, no tab, end with a newline, no local path, no e-mail address; `.gitattributes` has `* text=auto eol=lf`. Scripts are not scanned, only covered by the `.gitattributes` rule | pass (L1, branch 37 run) for the Compose files |
| CPS-23 | L4 | `services/welcome/checks/stack_check.sh` (JWL-12: `docker compose wait welcome` returns 0; JWL-10: every printed login signs in); `tests/skeleton/check.sh` part 1 | the one command ends with welcome exit 0 and the logins printed; every container healthy or ended 0 | L4, see `services/welcome/checks/stack_check.sh`; the run "on a machine with only Docker" is the final clean-state run |
| CPS-24 | L4 | `tests/wall/check.sh` part 2 (`app/netcheck.py`, lines "CPS-24 names" and "CPS-24 addresses"); part 1 W4 (`app/incluster.py`) | from inside every container no name of a service it shares no network with resolves, and no address opens (except the stated limit of design 14: the doors' published ports from containers with an outward route) | L4, see `tests/wall/check.sh` part 2 (branch 35 run: by name held; by address held after the stated limit, `tests/wall/TESTPLAN.md`) |
| CPS-25 | L4 | `tests/wall/check.sh` part 2 (`app/netcheck.py`, line "CPS-25 no internet") | no internet address opens from any container but the doors, `llm-egress`, `model-fetch` | L4, see `tests/wall/check.sh` part 2 |
| CPS-26 | L4 | `tests/wall/check.sh` part 2 (`app/netcheck.py`, line "CPS-26 the other cell"); part 1 W4 | no name of the other cell resolves | L4, see `tests/wall/check.sh` part 2 |
| CPS-27 | L4 | the clean run of branch 37 (`docs/runbook.md` 3.4 and 4): `docker compose down`, the one command again, then the welcome check and `audit-service-<cell> python -m app.cli verify`; `down -v` and up again at the start and at the end of the run | first: data, keys, builds and models kept (live builds, public keys and record rows compared before and after); second: everything generated again and the banner 8 of 8 | pass after two fixes found by it (see `docs/runbook.md` 4): the audit trail lost the closes of sessions swept before audit-service was up (session-service), and welcome finished before the steward endpoints (topology). A manual procedure, not a script |
| CPS-28 | L4 | `deploy/images/edge/checks/stack_check.sh` (EDG-16, counted since branch 37) | a container that binds 127.0.0.1:8080 while edge holds it gets Docker's error naming the port; `docs/runbook.md` (section 5) says what to do | pass (branch 37) |
| CPS-29 | L4 | `tests/skeleton/check.sh` part 1; L1 `test_matches_topology.py::test_container_count_of_the_default_start` | the running containers are every service of `docker compose config`; the file says 121. No script compares the running count with design section 2 | partly: L4, see `tests/skeleton/check.sh`; comparison with design section 2 no test |
| CPS-30 | L4 | the clean run of branch 37, `docs/runbook.md` section 3 | memory in use (`docker stats`, at rest and during answers), disk (images, volumes, build cache), cold and warm start times | measured and recorded (branch 37); a manual procedure, not a script |
| CPS-31 | L1 | `test_base_images.py` (10 tests; branch 39) | every third-party image of `topology.yaml` has `pin: digest`, a digest and its day, the tag in its name; every `FROM` and `COPY --from` of every Dockerfile (bind mount of the build context, folder `repo-files/`) and every `image:` of every Compose file names `<tag>@<digest>` with the contract's digest; `apache/kafka` and the embedding server are rendered by digest | pass (L1, branch 39) |

## Checks of the definition of done (branch 55)

`tools/dod_check.sh` (POSIX shell, run from anywhere; `P` names the Compose project, default
`ifp-main`; `DOD_STATIC_ONLY=1` runs only the static checks and calls no docker command). One
line per check, `ok` or the failure with the first matches; exit code 1 if any check does not hold.

| Check | Level | What is checked | State |
|---|---|---|---|
| DoD 10, git readable | L1 (static) | git cannot read the repository (for example a path Git Bash did not convert): one FAIL line, exit code 1, no static check reported ok | found on the branch 55 clean install (`MSYS_NO_PATHCONV=1` passed `/c/...` to git: every search came back empty and passed); `MSYS_NO_PATHCONV=1 sh tools/dod_check.sh` now fails, the plain run passes |
| DoD 10, tracked names | L1 (static) | no tracked `.claude/`, `CLAUDE.md`, `.env`, `*.pem`, `*.key` | static part run on a developer's host on 2026-12-26: all ok |
| DoD 10, contents | L1 (static) | in every tracked text file: no Anthropic API key (`sk-ant-`, a kind, 20 or more characters; the tests' short stand-ins and the literal `fake-key` do not match), no line that starts a private-key block, no host path (a Windows user folder, its Git Bash form, a macOS home), no gmail.com address. This is the repository search CPS-18 lacked, and the repository half of the private-key search of `job-keys-init.md` (its image half is listed below). A person's name cannot be searched for by pattern | the same run: all ok |
| DoD 13, static | L1 (static) | no tracked `.obda`, `.rq` or `.sparql` file and no path named `ontop`; the Compose files, `topology.yaml`, `agents/*/templates` and `generated/` name neither Ontop nor SPARQL. History and decision documents may (the allow-list idea of branch 54's acceptance search) | the same run: all ok |
| DoD 13, runtime | L4 | if docker answers: no image or container whose name or image contains `ontop`; in `registry` of `platform-db-eu`, every live build that answers questions (standing, or requested before its expiry) has a `slot_no` (the Neo4j slot from migration 0003); expired requested builds without a slot are counted, not a failure | pass on the branch 55 clean install (2026-12-27): `dod_check: all checks passed` (no Ontop image or container on the machine; 8 live builds answering in the EU registry, each with its slot) |

## Not tested

- CPS-16: no test at all (CPS-09 since branch 39). CPS-27 and CPS-30: a manual procedure of the clean run (branch 37), no script.
- CPS-28: counted since branch 37.
- The parts named "no test" in CPS-01, CPS-03, CPS-04 and CPS-29 (CPS-15's graph rules have tests since branch 55; CPS-18's repository search is `tools/dod_check.sh`).

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- CPS-16: left out on purpose, `docs/design/left-out.md` item 20 (decided by the owner on 2026-12-24: stays listed): no test computes what `docker compose up portal-eu ask-service-eu` would start; it would need `docker compose config` with that service list (an L1 with the Compose binary in the test image).

## To record from the branch 55 clean run

Not counted until the run has been made; the result replaces the placeholder.

- CPS-30: pass on the branch 55 clean install (2026-12-27, `docs/runbook.md` 3.0); memory in use at rest and during answers, disk (images, volumes, build cache), cold and warm start: 42,706 MiB in use at rest after the cold start (57% of 74,752), at most 46,003 MiB during the suites; images 3.74 GB pulled and 1.82 GB built; cold start 1,146 s, second start 192 s
- JFB-12: pass on the branch 55 clean install (2026-12-27, `docs/runbook.md` 3.0); the time of the sixteen first builds (with import, FastRP and two JVM starts each): 833 s (first-builds-eu) and 823 s (first-builds-us), 16 of 16 live
- JPF-10: pass on the branch 55 clean install (2026-12-27, `docs/runbook.md` 3.0); the figures preflight prints compared with `docker info` on the host: preflight: "Docker has 82.5 GB of memory, 870.2 GB of free disk, 12 processors. The platform needs 73 GB of memory, 30 GB of free disk and 5 processors. OK."; `docker info`: 12 processors, 88,566,034,432 bytes (82.5 GiB): the same
- JKI-10: pass on the branch 55 run (2026-12-27, `docs/runbook.md` 4.1); `docker compose down` (no `-v`) and up: the same keys, tokens from before still verify (the second-start procedure): the public keys of both cells (every `.pub` and `keys.json`) hashed before `docker compose down` and after the start again: the same
- JKI-11: pass on the branch 55 clean install (2026-12-27, `docs/runbook.md` 3.0); `docker compose down -v` and up: new keys, everything works (the second-start procedure): the public keys of both cells hashed before `down -v` and after the start: different in both cells; welcome exited 0
- DBA-14: pass on the branch 55 run (2026-12-27, `docs/runbook.md` 4.1); `docker compose down` (no `-v`) and up: the audit chain continues and verify says intact (the second-start procedure): `audit-service-<cell> python -m app.cli verify` after the second start: intact in both cells (EU 6,269 events, US 3,199; findings 0)
- JVI-07: pass on the branch 55 clean install (2026-12-27); a fresh start: no container log says "permission denied" on a volume: 0 lines over every container's log after the clean start (the database's own "permission denied for schema/table" lines of the builder's S5 check not counted)
