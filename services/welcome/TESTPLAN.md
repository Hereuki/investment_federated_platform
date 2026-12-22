# Test plan: welcome

Unit tests in `tests/test_welcome.py`. They run while the stage `test` is built:

```
docker build -f services/welcome/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | The users file in the image has the sixteen demo users in order. |
| 02 | The banner shows the five addresses. |
| 03 | The banner lists every user with password role cells and contexts. |
| 04 | The banner says these are demo credentials. |
| 05 | No line is longer than 100 characters and the text is plain. |
| 06 | A long list of contexts continues on the next line under its column. |
| 07 | All views live. |
| 08 | A failed view is named. |
| 09 | Views that are still building are named. |
| 10 | The hosted route follows the setting and no key is needed. |
| 14 | The local model line follows the check of each portal. |
| 15 | The banner for a complete start is the text of the contract. |
| 11 | It waits until a late door answers. |
| 12 | The job as a process prints the banner and exits 0. |
| 16 | Every setting has the default of the contract. |
| 13 | The real status file layout of first builds is understood. |
| 20 | A door that never answers gives the warning first and the banner still. |
| 21 | The warning names every door and says 20 minutes for 1200 seconds. |
| 22 | Only http 200 counts as ready. |
| 23 | The time limit is kept. |
| 24 | A limit of 0 seconds still tries each door once. |
| 25 | An odd or missing status file gives unknown. |
| 26 | Many failed views do not make a line too long. |
| 27 | A broken users file is refused. |
| 28 | Wrong settings stop the job and never print a value. |
| 29 | The job needs no key and reads none. |
| 33 | The labels of the working contexts come from the policy wall scopes. |
| 34 | Every working context of the users file is a wall scope of the policy. |
| 35 | A missing or broken wall scopes file is refused. |
| 36 | The rendered policy data gives the same labels. |
| 37 | The logins are read from the realm file Keycloak imports. |
| 38 | A realm file that disagrees with the users file is refused. |
| 39 | The job with a broken realm file prints no banner. |

## Checked in the running platform

| # | Case | How |
|---|---|---|
| 30 | At the end of a full start the banner is printed with the addresses and the 16 demo logins, and the job exits 0. | `docker compose up --build`, then `docker compose logs welcome` and `docker compose ps -a welcome` |
| 31 | A printed login of each cell signs in on the real sign-in page. | `docker compose -f tests/skeleton/compose.yaml up --build front-door` |
| 32 | Every printed login signs in and its token carries exactly the groups of that person (KCK-05 with the banner rendered by this code; KCK-17 with the banner of the running platform). | `sh deploy/images/keycloak/tests/l2.sh`; `sh deploy/images/keycloak/tests/stack.sh` |

## Not tested

- A door that never answers, in the running platform*: unit tests only.

\* Not tried.
