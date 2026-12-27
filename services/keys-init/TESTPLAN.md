# Test plan: keys-init

Unit tests in `tests/test_keys_init.py`. They run while the stage `test` is built:

```
docker build -f services/keys-init/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | Every file of the contract is made and nothing else. |
| 02 | Private files are 0400 and public files 0444. |
| 03 | A private key is ed25519 pkcs8 pem and its public file matches. |
| 04 | Every key is different. |
| 05 | Symmetric secrets are 32 bytes as base64url on one line. |
| 06 | The question hash key is the same in ask service and llm gateway. |
| 07 | The django secret is 64 characters. |
| 08 | The index lists every public key with the fixed kid form. |
| 09 | The cell name is part of every kid. |
| 10 | A second run replaces nothing. |
| 11 | Only what is missing is made. |
| 12 | A missing public file is made again from its private key. |
| 13 | A missing copy of the question hash key gets the value of the other. |
| 14 | A missing index is written again. |
| 15 | Two cells share no key. |
| 16 | Folders made by volumes init are enough and this job makes none. |
| 16b | A folder volumes init should have made is not made here. |
| 17 | An outside system with its own public key gets no private key. |
| 18 | The job runs as a process and logs counts only. |
| 19 | The image holds no key and only the placeholder systems folder. |
| 19b | Exit code 1 means inconsistent and nothing changed. |
| 20 | An existing private key is never replaced even if it is not a key. |
| 21 | A key of another kind is refused. |
| 22 | A public key that does not belong to its private key is refused. |
| 23 | A public key without its private key is refused. |
| 23b | A refused volume that is nearly empty gets no file (the checks come before the first write). |
| 24 | Two different question hash keys are refused. |
| 25 | A secret of the wrong size is refused and kept. |
| 26 | A link in the place of a key is refused and not followed. |
| 27 | An outside system key that is not ed25519 is refused. |
| 28 | An outside system key never replaces a key already there. |
| 29 | A wrong system folder name is refused. |
| 30 | A volume that is not writable gives a plain message. |
| 31 | Wrong settings stop the job. |
| 32 | No key material in messages or logs. |
| 33 | A run killed half-way leaves no half key under a final name and the next run completes it (branch 55: the kill is simulated by stopping at the 21st or 22nd link with no clean-up, and half a key left under a temporary name; the temporary files of a killed run stay, under dot-names ending `.tmp`, never under a final name). |
| 34 | A signature does not verify with another service's public key (branch 55). |

## Checked by hand (a real volume)

| # | Case | How |
|---|---|---|
| 40 | On a keys volume prepared by `volumes-init`, as user 10001 with a read-only root, no network and no capabilities: 71 files and the index are made; a second run makes nothing and every file keeps its checksum. | `docker run --rm --user 10001:10001 --read-only --tmpfs /tmp --cap-drop ALL --network none -v <keys>:/keys -e IFP_CELL=eu -e IFP_REGION=EU -e IFP_SERVICE=keys-init ifp/keys-init` |
| 41 | On a new volume that `volumes-init` did not prepare: exit 2 and a plain message. | the same with a new volume |

## Not tested

- Two runs at exactly the same time on one volume*. The design covers it (link, not rename),
  but no test starts two processes together.
- A service reading these files with `ifp_common.keys`: that helper does not exist yet.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- JKI-07: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): an EU session token checked with the US public key: needs an L4 check against a service of the other cell; at L1 the two cells share no key (test_15) and a signature does not verify with another key (test_34).
- JKI-09: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the image half: every built image's file list searched for private-key files needs a script over the built images (L4); the repository half is `tools/dod_check.sh` (definition of done, item 10) and the keys-init image is checked by test_19.
