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

The required `command` input accepts `prepare`, `guarddog`, `seed-guarddog-cache`, `warm-guarddog-cache`,
`hex`, `report`, or `complete`. The Action rejects every other value before invoking Python; the
helper independently validates the command with `argparse`.

The input is passed through an environment variable, never interpolated into shell source, and
forwarded as one quoted argument (ASVS V1.2: OS command injection prevention). Invalid-input errors
do not echo the input, preventing forged workflow annotations.

The Action inherits the helper's environment:

| Command | Environment | Outputs |
| --- | --- | --- |
| `prepare` | `GH_TOKEN` and GitHub's runner environment | `packages`, `needs_hex`, `needs_scan` |
| `guarddog` | `PACKAGES`, `DEPENDENCY_CONTEXT`, optional GuardDog cache environment | Audit file |
| `seed-guarddog-cache` | `RUNNER_TEMP`, `GITHUB_ENV`, `GITHUB_OUTPUT` | UTC `date`; bundled feed cache |
| `warm-guarddog-cache` | Optional GuardDog cache environment | Refreshed feed cache |
| `hex` | `NEEDS_HEX`, `DEPENDENCY_CONTEXT` when scanning | `report`, audit file |
| `report` | `GH_TOKEN`, `PREPARE_RESULT`, `GUARDDOG_RESULT`, `HEX_RESULT`, `GUARDDOG_REPORT_PATH`, `HEX_REPORT`, optional `GUARDDOG_CACHE_RESULT` | PR comment and decision audit file |
| `complete` | `GH_TOKEN` and GitHub's runner environment | Successful commit status |

Audit files remain in the workspace. The caller must preserve the decision artifact successfully before
running `complete`; keep these as separate steps so an upload failure cannot mark the gate successful.
The existing dependency-safety workflow demonstrates the full setup and artifact flow.

Run `seed-guarddog-cache` after installing GuardDog and before restoring the trusted feed cache.
It copies bundled feeds into `RUNNER_TEMP/guarddog-top-packages` and sets
`GUARDDOG_TOP_PACKAGES_CACHE_LOCATION` for later steps through `GITHUB_ENV`. Restored feeds take
precedence over the bundled fallback; `date` preserves the existing daily UTC cache key.
