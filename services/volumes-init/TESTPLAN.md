# Test plan: volumes-init

Unit tests in `tests/test_volumes_init.py`. They run while the stage `test` is built:

```
docker build -f services/volumes-init/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | The tests run as root. |
| 02 | Global scope makes the model and reference folders. |
| 03 | Cell scope makes every folder of the layout. |
| 04 | One private key folder for each identity of the generated list. |
| 04b | An unusable identity list is a settings error. |
| 05 | The slot count is taken from the setting. |
| 06 | A second run changes nothing. |
| 07 | Files already in a volume are left alone. |
| 08 | A wrong owner or mode of a layout folder is put right. |
| 09 | More slots later adds folders and never removes one. |
| 10 | The service user can write where it must and others cannot read keys. |
| 11 | The job as a process reports a missing volume with exit 2. |
| 20 | A missing mount is refused and nothing is made. |
| 21 | A plain folder instead of a volume is refused. |
| 22 | A link in the place of a folder is refused and not followed. |
| 23 | A link in the place of a mount point is refused. |
| 24 | A file in the place of a folder is refused and kept. |
| 25 | Not root is refused with a plain message. |
| 26 | Missing capabilities give the same plain message. |
| 27 | Wrong settings stop the job before it touches anything. |
| 27b | The slot count defaults to ten and the owner to 10001. |
| 28 | Scope global in a cell is refused. |
| 28b | (branch 53) Scope cell also mounts `/vol/steward-ro-copy` and `/vol/steward-allwalls-copy` and makes `.`, `a/` and `b/` in each, mode `0750` (api/jobs.md 2), so the steward loaders and the four steward instances find their sub-paths in the default start: `test_the_steward_copies_get_their_two_instance_folders` |

## Checked by hand (real volumes)

| # | Case | How |
|---|---|---|
| 30 | On new named volumes, as root with only `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, read-only root and no network, the job makes the layout; a second run keeps everything. | `docker run --rm --user 0:0 --read-only --tmpfs /tmp --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER --network none -v <keys>:/vol/keys -v <slots>:/vol/slots -v <creds>:/vol/build-creds -v <landing>:/vol/landing -v <anchor>:/vol/audit-anchor -v <status>:/vol/status -e IFP_CELL=eu -e IFP_REGION=EU -e IFP_SERVICE=volumes-init -e VOLUMES_INIT_SCOPE=cell -e VOLUMES_INIT_GRAPH_SLOTS=10 ifp/volumes-init` |
| 31 | The same with `--cap-drop ALL` and no `--cap-add`: exit 2 and the plain message. | as above without the three `--cap-add` |
| 32 | A container of user 10001 can then write into `keys/private/<identity>`. | `docker run --rm --user 10001:10001 -v <keys>:/vol/keys ...` |

## Not tested

- Volume drivers other than Docker's local driver*.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- JVI-03: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): as user 10001 in another container: write its own folder, read a read-only public-key folder, a write there refused: needs an L2 with containers on a volume the job prepared; owners and modes are tested at L1 and the read-only mounts in `tests/compose`.
