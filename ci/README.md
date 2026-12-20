# Northwind microVM release rehearsal

[The graph](index.scry#L670) defines 24 jobs for the experimental Scryr jobs SDK.
It runs locally and returns one JUnit observation as JSON. It never pushes the
diagram, submits reports, deploys to Render or contacts Stripe. The regular
Northwind diagram and GitHub workflows remain independent.

## Run on Apple Silicon

Use the Scryr BoxLite trial checkout with its Python 3.14 manifest environment,
CLI built with the BoxLite 0.17.1 SDK and the same Linux ARM64 worker as the
SmolVM trial. The shared worker base is tagged `scryr-smolvm:228`. Its name
identifies the build source. Every job here runs in BoxLite. The
released Scryr CLI does not have this experimental job interface.

Run from the Northwind repository root. Set the absolute trial path for your machine.

```sh
export SCRYR_TRIAL="$HOME/Github/scryr-dev/.cache/issue-229-boxlite-bakeoff"
(
  cd "$SCRYR_TRIAL" || exit 1
  export PATH="$PWD/.cache/boxlite/protoc/bin:$PATH"
  mise run internal:dependencies:manifest &&
  mise run internal:embed:manifest &&
  mise exec -- cargo build --locked --manifest-path crystal/Cargo.toml -p crystal-cli --features boxlite-bakeoff --bin scryr &&
  mkdir -p .cache/boxlite && cp crystal/target/debug/scryr .cache/boxlite/scryr
)
mise run ci:microvm -- --plan
mise run ci:microvm -- --build-image
mise exec github:aquasecurity/trivy@0.76.2 -- trivy image --download-db-only
mise run ci:microvm > .scryr/northwind-ci/report.json
```

The SDK build requires protoc. See `bakeoffs/boxlite/README.md` in the Scryr
worktree for the tool version. For an exact comparison, skip the image build
and copy `northwind.tar` and `sha256` from the other worktree into
`.scryr/northwind-ci/`. This keeps the DAG, Python worker and layer digests identical.

The image build needs Docker and network access. Repeat it after changing either
dependency manifest, lockfile or worker recipe. A matching archive already under
`.scryr/northwind-ci/` can be reused. Refresh the local Trivy DB before comparing
candidates, then keep it fixed across paired trials. Capture the manifest, commit,
image digest and scan database date alongside results.

The runner snapshots the current working files, including uncommitted edits.
It labels the dry run with the checkout's HEAD. Use a clean commit for published
comparisons. To inspect a failing run, read the JSON even when the CLI exits
nonzero. A failed assertion retains evidence. An infrastructure error may leave
no report. VM lifecycle and cache events are on stderr.

## What runs

* The worker recipe installs web and API dependencies from both lockfiles.
  Two guest jobs verify the installed dependencies and exact inputs. The build
  jobs produce a Vite bundle and a Python wheel. An independent PostgreSQL 15
  job applies the migration twice and checks seed data. Two jobs package the
  deployable outputs.
* The test branches run TypeScript, Ruff, Vitest, four pytest suites and
  Chromium Playwright. Playwright uses the existing offline and mocked checkout
  specs with Vite. Two HTTP suites exercise the packaged frontend and API,
  once with PostgreSQL and Redis and once with both unavailable.
* A unit report and preview gate retain the results of independent branches.
  A failing check blocks the local preview and marks smoke testing skipped.
  Otherwise the guest starts the packages and checks dependency health. The
  next guest restores those packages, creates a temporary certificate and
  runs the repository's HTTPS uptime probe against loopback.
* The host scans both lockfiles offline with Trivy, including development
  dependencies. Two guests validate the lockfile digests and flag critical
  findings with fixes. This sample policy applies at the final release gate,
  so security findings still allow an isolated preview. Review findings
  before changing dependencies. This is a lockfile scan only.

## Exercise the cache

Run twice with the same worker and inputs. Expect 24 guest starts with an empty
result cache, then 17. The two dependency checks, two builds, migration and two
packages can be reused. All tests, scans, gates and preview work run fresh.
Change a visible CSS rule in a disposable copy and expect only the storefront
build and web package to miss among those seven. A change that produces identical
bundle bytes can still reuse the package. The two-slot limit and image-wide
invalidation after a toolchain change come from the trial scheduler.

Set `SCRYR_JOB_CACHE` to a new private directory for a cold trial. To select a
different prepared archive set both `SCRYR_BOXLITE_IMAGE` and
`SCRYR_BOXLITE_SHA256`. BoxLite uses `~/.scryr/nw-box` by default. Use a dedicated
`SCRYR_BOXLITE_STATE` directory for concurrent independent trials. Each
SDK runtime takes an exclusive lock. Initial image preparation can take
substantially longer than a cached boot.

Run the fast contract tests without launching guests.

```sh
PYTHONPATH="$SCRYR_TRIAL/manifest/scryr/src" "$SCRYR_TRIAL/manifest/.venv/bin/python" ci/test_pipeline.py
```

## Compare saved trials

Run the same 24-job suite with the same image and Trivy database. For
each run, save stdout to `<mode>.json` and stderr to `<mode>.log`. A
nonzero exit with JUnit failures still has a report to compare.

* Use an empty cache for `cold` and keep it for `warm`.
* For `css`, change only a visible rule in `web/src/styles.css` in a
  disposable copy. Use the same result cache, then discard the edit.
* For `corrupt`, copy the warm cache to a separate directory and point
  `SCRYR_JOB_CACHE` at the copy. In the copy, look up the
  `build_storefront-1` job key from the cold log. Its index file contains
  `result.sha256`. Change the bytes of `blobs/<sha256>/index.html` in
  the copy. Expect one rebuild and reuse of the byte-identical web package.

The comparison checks both saved plans, case names and outcomes, the exact
cache hits, guest counts and removal events. It requires an empty BoxLite
inventory after each run. The corruption trial is specific to BoxLite.
The comparison can pass when both release gates report the same failures.

```sh
python3 ci/compare_trials.py \
  "$HOME/Github/ex-northwind-commerce/.scryr/northwind-ci/cache-trial" \
  .scryr/northwind-ci
```

The first directory contains SmolVM's `verified-plan.json` and the first
three trial pairs. The second contains BoxLite's `plan.json` and all four.
