# Accepted risks: Ontop (`ifp/ontop`)

The owner's decision on Ontop (decision D14): accept it, pin the exact version, keep it on an
internal network with no outside access, write the known alerts down as accepted, and keep
"translate at build time" as the fall-back. The contract says the same in
`docs/contracts/api/ontop-supervisor.md`, section 10; this file is the list that section points
at, with the scanner findings it left open. Test ONT-24 checks that the base image is pinned by
its fingerprint and that this file names it.

## The pinned base image

| Item | Value |
|---|---|
| Base image | `ontop/ontop:5.5.0` |
| Fingerprint | `sha256:d19a2055b02812c8ecc0a00cca1733c1669c4143dfeb728acbfdff92b45e94d7` (the multi-platform index; amd64 `sha256:6cdf44a6...`, arm64 `sha256:94d01bce...`) |
| Resolved | 22 December 2026, `docker buildx imagetools inspect ontop/ontop:5.5.0` |
| Where | the three `FROM` lines of `deploy/images/ontop/Dockerfile` |
| Added by the derived image | CPython 3.13.18 (python-build-standalone 20261215, SHA-256 pinned), the packages of `libs/ifp_common/requirements.txt` (every version pinned), `ifp_common`, the PostgreSQL JDBC driver 42.7.15 (SHA-256 pinned), the supervisor, `generated/ontop/`, `generated/policy/data.json` |

To move to another build: look up the new fingerprint, change the three `FROM` lines and this
table, scan again (below), and list every new finding rated high or critical here.

## What contains every alert

These hold whatever the alert is. They are checked by tests, named in brackets.

1. **No way in but the supervisor.** Ontop's HTTP server (embedded Tomcat, Spring) listens on
   `127.0.0.1:8080` inside the container (`-Dserver.address=127.0.0.1`). The container has no
   published port. The supervisor on port 8000 is the only listener on the network (ONT-19,
   contract case 19, L2 `test_ontop_port_is_closed_from_outside`).
2. **The supervisor passes one kind of request.** Only `POST /sparql` with a `SELECT` or `ASK`
   query, after the service assertion of an allowed caller and a session token that matches the
   endpoint (contract section 6.1, checks 1 to 11; ONT-01 to ONT-05). Updates, `CONSTRUCT`,
   `DESCRIBE`, the portal page, `/ontop/reformulate` and every other path of Ontop are never
   forwarded (ONT-14). Ontop's own error text is never passed back.
3. **What reaches it is a compiled template or a checked read-only query.** On the slots, the
   query is a compiled template filled with typed literals (ONT-25); on the steward endpoints, a
   read-only query of `steward-query`.
4. **The rows are fixed by the database role, not by Ontop.** A slot signs in as the build's own
   reader `r_<hex>` (read-only, `SELECT` on its one schema, `CONNECTION LIMIT 8`), a steward
   endpoint as `steward_ro` or `steward_allwalls` under row-level security (ONT-11, ONT-12,
   ONT-18).
5. **No route out.** The slots are on `<cell>-serving` and `<cell>-serving-db`, the steward
   endpoints on `<cell>-steward` and `<cell>-record-steward`; all are internal networks with no
   route to the internet (ONT-23 at L4).
6. **No state to steal or keep.** Read-only root file system, `/tmp` in memory, all capabilities
   dropped, no new privileges, user 10001, no private key (verify-only key folder), no data
   written outside `/tmp`. The files with a password are mode 0600 and deleted when the child
   stops.
7. **Development mode is off** in every running container: the child gets a clean environment
   (no `ONTOP_DEV_MODE`) and no `--dev` flag (L1 `test_c02_...`). It is used only by the
   compiler's `--translate` (contract 10.2) and by the L2 test of the fall-back (ONT-15).
8. **The fall-back.** If an alert can no longer be contained, the query API can answer from the
   SQL that Ontop produced at build time (`QUERY_ENGINE=translated_sql`, contract 10.2).

## The accepted alerts

| Alert | Why accepted | What contains it |
|---|---|---|
| No release since 5.5.0 of 14 February 2026 (ten months without one) | 5.5.0 does what the platform needs (SELECT and ASK over PostgreSQL 18); no other open-source translator reads keys from PostgreSQL by itself | the version is pinned by fingerprint; the fall-back (8) |
| The project has a new corporate owner | the licence is Apache 2.0 and the pinned image keeps working whatever happens upstream | the pinned image; the fall-back (8) |
| The image runs Java 11 on Ubuntu "jammy" (22.04), an old runtime | Ontop 5.5.0 ships no newer base | 1, 2, 4, 5, 6 |
| Findings of an image scanner on `ifp/ontop` | the base image is used as it is; replacing libraries inside Ontop's `lib/` folder would make an untested Ontop | the table below, one row per finding |

## Scanner findings (high and critical)

Scanned on 22 December 2026 with Docker Scout (`docker scout cves --only-severity critical,high`)
on `ontop/ontop:5.5.0` and on the derived image `ifp/ontop` built from this branch. The derived
image adds **no** finding rated high or critical (the Python packages, the JDBC driver and the
supervisor have none); every finding below comes from the base image. None is removed in the
derived image: each is in a library of Ontop's own HTTP server or of its Java runtime libraries,
or in an operating-system package that nothing in the container uses at run time.

Rule (contract 10.1): a finding rated high or critical is either removed in the derived image or
listed here with a reason and what contains it; the image is not used with an unlisted one.

| Component (version in the image) | Findings | Severity | Why accepted | Contained by |
|---|---|---|---|---|
| `org.apache.tomcat.embed/tomcat-embed-core` 9.0.111 | CVE-2026-118028, CVE-2026-29145, CVE-2026-41293, CVE-2026-43512, CVE-2026-43515, CVE-2026-55276, CVE-2026-65182, CVE-2026-65905, CVE-2026-68525 (critical); CVE-2026-24734, CVE-2026-24880, CVE-2026-29146, CVE-2026-34483, CVE-2026-34487, CVE-2026-41284, CVE-2026-42498, CVE-2026-43513, CVE-2026-53404 (high) | critical, high | Ontop's embedded HTTP server; fixed only in later Tomcat 9 builds that Ontop 5.5.0 does not ship | 1, 2: it listens on the loopback address and receives only the supervisor's `POST /sparql` |
| `org.springframework/spring-web` 5.3.31 | CVE-2016-1000027 (critical); CVE-2024-22243, CVE-2024-22259, CVE-2024-22262 (high) | critical, high | Ontop's web layer (Spring Boot 2.7) | 1, 2; the critical one concerns Java deserialisation over HTTP invokers, which Ontop does not expose |
| `org.springframework/spring-webmvc` 5.3.31 | CVE-2026-47884 (critical); CVE-2024-38816, CVE-2024-38819, CVE-2026-41842, CVE-2026-41845 (high) | critical, high | as above; no fixed 5.3 release | 1, 2: no static-resource or other path of Ontop is reachable |
| `org.thymeleaf/thymeleaf` and `thymeleaf-spring5` 3.0.15 | CVE-2026-40477, CVE-2026-40478, CVE-2026-41901 (critical); CVE-2023-38286 (high, `thymeleaf-spring5`) | critical, high | renders Ontop's portal page | the portal page is switched off (`--disable-portal-page`); 1, 2 |
| `org.springframework.boot/spring-boot` 2.7.18, `spring-boot-starter-actuator` 2.7.18 | CVE-2025-22235, CVE-2026-40973, CVE-2026-22733 | high | Spring Boot 2.7 is the base of Ontop's endpoint | 1, 2: no actuator path is reachable |
| `org.springframework/spring-core`, `spring-expression` 5.3.31 | CVE-2025-41249, CVE-2026-41849, CVE-2026-41850 | high | libraries of the web layer | 1, 2, 3: no expression or request content of a caller reaches them except a checked query |
| `com.fasterxml.jackson.core/jackson-core`, `jackson-databind` 2.15.4 | CVE-2026-68494, CVE-2026-89425, CVE-2026-54512, CVE-2026-54513, CVE-2026-68497, CVE-2026-91776, CVE-2026-91777 | high | JSON library of Ontop (lenses, results) | 2, 3: the only JSON Ontop reads is the generated `lenses.json` of the image |
| `com.google.guava/guava` 32.0.1-jre | CVE-2026-102554 | high | utility library of Ontop | 1, 2, 3 |
| `commons-beanutils/commons-beanutils` 1.9.4 | CVE-2025-48734 | high | used by Ontop's configuration loading | 3, 6: its input is the properties file the supervisor writes |
| `io.micrometer/micrometer-core` 1.9.17 | CVE-2026-40984 | high | metrics of Spring Boot | 1, 2: no metrics path is reachable |
| `apt` 2.4.14 (deb) | CVE-2026-109518 | high | the package manager of the base system | never run: no package is installed at run time; read-only root; no route out (5, 6) |
| `glibc` 2.35-0ubuntu3.11 (deb) | CVE-2026-136270 | high | the C library of the base system | 1, 5, 6 |
| `openssl` 3.0.2-0ubuntu1.20 (deb) | CVE-2026-45447, CVE-2026-84782 | high | the TLS library of the base system | nothing in the container uses it: Java has its own TLS, Python's TLS is in the added build, and no connection leaves the internal networks (5) |

How to repeat the scan (the fingerprint above must still be the one in the `FROM` lines):

```
docker scout cves --only-severity critical,high ontop/ontop:5.5.0
docker build -f deploy/images/ontop/Dockerfile -t ifp/ontop .
docker scout cves --only-severity critical,high local://ifp/ontop
```

A finding that appears later (a scan on another day lists more) is added here, with its reason,
before the image is used again.
