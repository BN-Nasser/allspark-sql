# allspark-sql repo package — report

Prepared 2026-12-22 for the new **public** repo `BN-Nasser/allspark-sql`
(Mohamed's other account; `bn-nasser2` is suspended and
`bn-nasser2/allspark-sql` is inaccessible). Nothing was written to GitHub
or Docker Hub by this preparation step.

Goal: publish the fixed image as `bnnasser/allspark-sql:v7` + `latest`
(current Hub state: `latest` = `v6`, digest `f856b21522dc`, no `v7` yet).

## Files (ready to push as the repo tree)

| File | Purpose |
|---|---|
| `kernel.py` | Fixed SQL kernel 1.2 (O(n) DELIMITER-aware streaming dump loader); byte-identical to `~/workspace/allspark-sql-fix/kernel.py` |
| `Dockerfile` | `FROM bnnasser/allspark-sql:v6`, replaces only the kernel file |
| `README.md` | Premium repo README: badges, Compose quick start (mysql:8.0 + jupyter), kernel usage, dump loading, tags, config, security |
| `docker-compose.yml` + `.env.example` | Runnable quick-start stack (passwords via `.env`, Jupyter bound to 127.0.0.1) |
| `docs/docker-hub-overview.md` | Premium Docker Hub overview (6,315 chars), same quality bar as Rafiq |
| `scripts/update_dockerhub_overview.py` | PAT→JWT exchange, create/PATCH repo description + overview, read-back verify, nonzero exit on any failure; credentials from env only |
| `scripts/test_overview_mock.py` | Local mock-Hub test for the overview script |
| `tests/test_splitter.py` | Loader unit tests (sakila = 108 statements, 7 DELIMITER blocks) |
| `tests/test_kernel_load.py` | Real sakila load test (row counts, 6 triggers, 6 routines, ≤30 s) |
| `.github/workflows/docker-publish.yml` | Build/test → overview → publish pipeline (below) |
| `.gitignore`, `.dockerignore` | Keep `.env`, dumps, notebooks and non-kernel files out of git/image |

No `LICENSE` file: license choice is Mohamed's (see decisions). README
states all-rights-reserved until one is added.

## Workflow flow (`.github/workflows/docker-publish.yml`)

Manual dispatch only, inputs `publish` (boolean, default false) and
`version` (default `v7`). Action pins match the Rafiq workflow
(`actions/checkout@v4`, `docker/setup-buildx-action@v3`,
`docker/build-push-action@v6`, `docker/login-action@v3`); GHA layer cache
scope `allspark-sql` (base pull is 2.13 GB compressed).

1. **build-test** (always): build image → download official sakila zip →
   kernel-spec smoke (`xsql` present) → splitter tests inside the image →
   real load test against a `mysql:8.0` service container (healthcheck,
   `course` db, `app` user granted `sakila.*`, runtime
   `SET GLOBAL log_bin_trust_function_creators=1` so routines/triggers can
   be created by the non-SUPER user; CI passwords are throwaway/ephemeral).
   Verifies `payment=16044`, `rental=16044`, `film=1000`, `actor=200`,
   `customer=599`, `film_text=1000`, 6 triggers, 6 routines, load ≤30 s.
2. **overview** (only `publish=true`, needs build-test): runs
   `scripts/update_dockerhub_overview.py` with the
   `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` secrets. Premium overview is
   updated and read-back verified **before** any push; failure blocks
   publishing (Mohamed's hard rule).
3. **publish** (needs build-test + overview): Docker Hub login, build/push
   `bnnasser/allspark-sql:<version>` and `:latest` (linux/amd64,
   provenance + SBOM, OCI labels), then verify both tags share one digest
   via `docker buildx imagetools inspect` and cross-check the public Hub
   API tag digests.

## Validation evidence (local, 2026-12-22)

- `python3 -m py_compile` on `kernel.py`, both tests, both scripts: OK.
- `python3 tests/test_splitter.py ~/workspace/allspark-sql-loader-research/sakila-db.zip`:
  **ALL PASS** (sakila 108 statements, 7 DELIMITER blocks, largest >1 MB,
  parse <2 s, edge cases incl. gz/zip/DEFINER/BOM/CRLF).
- `python3 scripts/test_overview_mock.py`: **MOCK TEST PASS** — run 1
  creates the repo (PATCH 404 → POST public → PATCH), run 2 PATCHes the
  existing repo; JWT auth asserted, PAT never printed, overview
  6,315 chars and 74-char short description landed intact.
- Workflow + compose YAML parse: OK; job graph verified
  (`overview` needs `build-test`, `publish` needs both).
- `bash -n` on all 7 workflow `run:` blocks: OK.
- `kernel.py`/`Dockerfile` diff vs `~/workspace/allspark-sql-fix/`: identical.
- Not run locally (no Docker/MySQL in this VM): image build, kernel-spec
  smoke, real sakila load — these run in CI job 1 before any publish.

## Remaining steps for the parent

1. Create empty **public** repo `BN-Nasser/allspark-sql` via GitHub web UI
   (connector repo creation returns 403; browser task already started).
2. Push this tree to `main`. Expect the GitHub App to refuse
   `.github/workflows/docker-publish.yml` (403, no Workflows permission,
   as with Rafiq): push everything else via connector, then add the
   workflow file via the GitHub web UI (browser task) with the exact
   content from this package.
3. Add repo secrets `DOCKERHUB_USERNAME` (= `bnnasser`) and
   `DOCKERHUB_TOKEN` (Docker Hub access token) via browser/secure flow —
   never in chat or files. (The shared `github-ci-all-repos` token exists;
   its value must be pasted from Docker Hub / Mohamed, it cannot be read
   back from other repos' secrets.)
4. Optionally dispatch once with `publish=false` to prove build+test green.
5. Dispatch with `publish=true`, `version=v7`. Watch: build-test →
   overview → publish, all green.
6. Verify on Docker Hub: `v7` and `latest` exist with the same new digest,
   premium overview + short description present, `v6` untouched for
   rollback. Then tell Mohamed; optionally switch his local
   `~/mo2/sql/mysql.yml` jupyter service to `v7`/`latest` and verify
   `USE sakila; SELECT COUNT(*) FROM payment;` → 16044 in the notebook.
7. When `bn-nasser2` is restored, sync this kernel/workflow back to
   `bn-nasser2/allspark-sql` (or keep BN-Nasser as canonical — Mohamed's call).

## Open decisions

- **Repo visibility: public** (Mohamed chose this). Reasoning: the image
  is already public on Docker Hub and anyone can inspect the kernel inside
  it, so a public source repo exposes nothing new, enables free Actions
  minutes for the 2 GB build, and matches Rafiq's public setup.
- **License: not chosen.** No LICENSE file included. Options: Apache-2.0
  (same as Rafiq), MIT, or keep all-rights-reserved. Needs Mohamed's pick
  before adding.
- **Canonical repo long-term**: `BN-Nasser/allspark-sql` (new) vs the
  suspended `bn-nasser2/allspark-sql` once restored — decide after the
  appeal outcome; avoid publishing from both.
