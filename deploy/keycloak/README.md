# deploy/keycloak - the demo people and the realm made from them

| File | What it is |
|---|---|
| `demo-users.yaml` | The one source file of the demo people. Edited by hand. |
| `realm-ifp.template.json` | The realm without its users: settings, groups, client scopes, clients. Edited by hand. |
| `realm-ifp.json` | The Keycloak realm. GENERATED. Do not edit it by hand. |
| `requirements.txt`, `requirements-test.txt` | The pinned packages of the script and its tests. |
| `tests/` | Unit tests of the script. |

The script is `tools/render_realm.py`: template plus users gives the realm file. Contract:
`docs/contracts/api/keycloak-realm.md`, sections 4 and 8.

| | |
|---|---|

Two things are made from `demo-users.yaml`: the realm file here, and the table of logins the
`welcome` job prints. So the logins that are printed are the logins that work.

Everything here is invented. These are DEMO logins for synthetic data only. Every password is
`demo-` plus the user name. No person has a mail address.

## Changing the demo people

1. Edit `demo-users.yaml` (the rules are at the top of the file) or the template.
2. Make the realm file again. From the repository root, with Docker only:

   ```
   docker build -f deploy/images/keycloak/Dockerfile --target realm-export --output type=local,dest=deploy/keycloak .
   ```

3. Run the tests:

   ```
   docker build -f deploy/images/keycloak/Dockerfile --target test .
   ```

   They fail when the committed realm file is not what the script makes from the source file.

4. Reset the volumes (`docker compose down -v`). Keycloak imports the realm only into an
   empty database.

The script refuses a source file that breaks a rule (exit code 2): an unknown role, wall or
region, a working context the rule does not give, a user listed twice, a template that
already holds users or names another realm. With `--check` it changes nothing and exits 1
when the committed realm file is stale. The source file holds no password: it is always
`demo-` plus the user name.

## What the script writes

- The realm `ifp`: access tokens live 300 seconds; sessions end after 30 minutes without use
  and after 8 hours at the latest.
- Groups: `/roles/<role>`, `/regions/<REGION>`, `/mandates/<id>`, `/restricted-lists/<id>`.
- Users with fixed ids (the same on every machine: made from the user name) and their groups.
- The five clients of `docs/contracts/tokens.md`, section 2.2. Client secrets are written as
  `${IFP_KC_SECRET_...}`; Keycloak fills them in from its environment at import.
- The client scope `ifp-entitlements` with the claim `ifp_groups`, and one optional scope per
  platform audience (`ifp-aud-platform-eu`, `ifp-aud-platform-us`).
- No administrator, and the built-in clients switched off (see `deploy/images/keycloak/README.md`).

The output is stable: sorted keys, two spaces, LF line ends. The same source gives the same
bytes.

## Extra tables in `demo-users.yaml`

Besides the people, the file lists the walls, the wall scopes with their labels, which agents
a job role may use, and the standing builds. The script needs them to check the working
contexts. The `welcome` job needs the labels to print them.
