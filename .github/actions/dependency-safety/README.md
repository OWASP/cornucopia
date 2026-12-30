# Dependency safety command

Local composite Action wrapping `scripts.ci.dependency_safety`. It does not install dependencies,
check out code, change permissions, or upload artifacts.

Check out a trusted revision of this repository before invoking the Action. For `pull_request_target`,
use the PR's base SHA, never its head. Keep runner hardening as the job's first step.
Python and any required scanner runtimes must already be available.

```yaml
- uses: actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd
  with:
    ref: ${{ github.event.pull_request.base.sha }}
    persist-credentials: false
- uses: ./.github/actions/dependency-safety
  id: prepare
  with:
    command: prepare
  env:
    GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

The required `command` input accepts `prepare`, `guarddog`, `vet`, `seed-guarddog-cache`, `warm-guarddog-cache`,
`hex-version`, `hex`, `report`, or `complete`. The Action rejects every other value before invoking Python; the
helper independently validates the command with `argparse`.

Inputs are passed through environment variables and forwarded as named script arguments, never interpolated
into shell source (ASVS V1.2). The helper validates paths, versions, scores and the rate-limit pattern against
allowlists. The Action's command step lists the arguments it passes.
For `report`, use the `prepare-result`, `guarddog-result`, `vet-result`, `vet-report`, `hex-result`, `hex-report` and
`guarddog-cache-result` inputs to pass the workflow outcomes and Hex evidence. Job results must be
`success`, `failure`, `cancelled` or `skipped`; the cache result may also be empty.
Use `guarddog-report-path` or `vet-report-path` for scanner audit files. They must be repository-relative paths using
letters, digits, `.`, `_`, `-`, and `/`, without empty, `.`, `..`, or `.git` components.
Report outcomes and evidence must be passed as Action inputs or corresponding CLI arguments.

Scanner settings are supplied by the calling workflow. `prepare` requires only the shared inventory inputs.
`guarddog`, `vet`, and `hex` receive only their scanner's settings; `report` receives all scanner settings,
except for `guarddog-rate-limit`, which has a generic default. `hex-version`
only requires `hex-scanner-version`. The cache commands and `complete` do not require scanner settings.

| Input | Format |
| --- | --- |
| `manifest-locks` | JSON object mapping `Pipfile` or `package.json` paths to a same-directory lockfile, or null for a lockless Pipfile; linked lockfiles are included automatically |
| `requirement-files` | JSON array of repository-relative `.in` or `.txt` paths |
| `hex-scanner-version` | Numeric `major.minor.patch` version |
| `vet-scanner-version` | Numeric `major.minor.patch` version |
| `vet-blocking-score` | Number from 0 to 100 |
| `guarddog-blocking-score` | Number from 0 to 10 |
| `guarddog-rate-limit` | Regular expression; matching is time-limited |

Use the same settings for preparation, scanning, and reporting. The
[dependency safety workflow](../../workflows/dependency-safety.yml) defines the inventory at workflow
level and passes the settings as Action inputs. For example, a workflow can share a threshold with:

```yaml
env:
  DEPENDENCY_SAFETY_GUARDDOG_BLOCKING_SCORE: '8.5'

# On each prepare, guarddog, hex and report step:
with:
  guarddog-blocking-score: ${{ env.DEPENDENCY_SAFETY_GUARDDOG_BLOCKING_SCORE }}
```

The helper also accepts the corresponding CLI options (for example `--guarddog-blocking-score 8.5`).
For the blocking score, an explicit Action input takes precedence over the inherited environment variable.
Preparation and scanning detect inconsistent settings and require manual review; reporting also checks
the scanner's settings. The workflow installs the configured Hex version and records that version in its audit.

The Action inherits the helper's environment:

| Command | Environment | Outputs |
| --- | --- | --- |
| `prepare` | `GH_TOKEN` and GitHub's runner environment | `packages`, `needs_hex`, `needs_scan` |
| `guarddog` | `PACKAGES`, `DEPENDENCY_CONTEXT`, optional GuardDog cache environment | Audit file |
| `vet` | `NEEDS_HEX`, `DEPENDENCY_CONTEXT` when scanning | Audit file |
| `seed-guarddog-cache` | `RUNNER_TEMP`, `GITHUB_ENV`, `GITHUB_OUTPUT` | UTC `date`; bundled feed cache |
| `warm-guarddog-cache` | Optional GuardDog cache environment | Refreshed feed cache |
| `hex-version` | None | Validated `hex_version` |
| `hex` | `NEEDS_HEX`, `DEPENDENCY_CONTEXT` when scanning | `report`, audit file |
| `report` | `GH_TOKEN`; outcome and evidence inputs above | PR comment and decision audit file |
| `complete` | `GH_TOKEN` and GitHub's runner environment | Successful commit status |

Audit files remain in the workspace. The caller must preserve the decision artifact successfully before
running `complete`; keep these as separate steps so an upload failure cannot mark the gate successful.
The existing dependency-safety workflow shows each scan's completed, not-required or incomplete outcome
before reporting. Incomplete scans remain warnings unless a blocking finding or manual-review condition is present.

Run `seed-guarddog-cache` after installing GuardDog and before restoring the trusted feed cache.
It copies bundled feeds into `RUNNER_TEMP/guarddog-top-packages` and sets
`GUARDDOG_TOP_PACKAGES_CACHE_LOCATION` for later steps through `GITHUB_ENV`. Restored feeds take
precedence over the bundled fallback; `date` preserves the existing daily UTC cache key.

The `hex` and `vet` commands scan each changed lockfile from `copi.owasp.org/mix.lock` and
`scripts/ci/vet-scanner/mix.lock`. Findings identify the originating lockfile. Removed or moved lockfiles
require manual review. Vet itself is installed from the trusted base revision, not the PR's scanner project.

The `vet` command validates each selected lockfile as literal data, downloads only listed Hex package tarballs at
their locked versions, and writes them into an isolated temporary dependency tree. It runs the pinned Vet
task from the trusted, hash-locked scanner project against that tree without loading the PR's `mix.exs`, compiling target dependencies, or installing
project dependencies. Git and non-default registry entries are excluded from the fetched tree and require
manual review. Vet's risk score is independently normalized and its findings are retained in the audit file;
the configured score threshold is enforced by the reporting gate.
