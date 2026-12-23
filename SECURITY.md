# Security Policy

## Supported Versions

The versions of each of the sets of game cards currently supported by Cornucopia include:

| Version                  | Supported          |
| ------------------------ | ------------------ |
| Web App edition =< 2.2 | :white_check_mark: |
| Mobile App edition => 1.1 | :white_check_mark: |
| Companion edition => 1.0 | :white_check_mark: |
| eop cards => 1.0         | :white_check_mark: |

## Disclosing a Vulnerability

If you find that there are issues with the cards themselves, or with the build mechanism for outputting the cards, please raise a PR (https://github.com/OWASP/cornucopia/pulls) or create an issue (https://github.com/OWASP/cornucopia/issues) on GitHub and we'll look into it. Any vulnerabilities in libraries should be automatically resolved by Dependabot and merged by the project team within 30 days, but if you discover one that hasn't been, please feel free to reach out to grant.ongers@owasp.org.

As a general rule, the project team aims to resolve Critical Vulnerabilities immediately, Highs and Mediums within 30 days, and Lows will be handled on a case-by-case basis.

## Dependency safety

The Dependency safety workflow runs for pull requests to `master`, without changing existing CI path filters.
When dependency files change, the workflow compares inventoried lockfiles and manifests at the PR base and head
and scans only added or updated npm/PyPI versions, including transitive versions. It compares the root
`Pipfile.lock` and `requirements.txt`, both Copi npm lockfiles, the website pnpm lockfile, the root and
ClusterFuzzLite Pipfiles, and Copi and website package manifests against their companion locks. GuardDog
cannot directly verify these formats, so it scans exact registry versions individually in isolated temporary
project directories. Results are grouped by top-level directory. Added/updated versions from GitHub dependency
review are also scanned. Identical versions within a project are scanned once.
Invalid or missing baselines produce coverage warnings rather than guessing which versions were added.
Enable the repository dependency graph.
Changed dependency files with no usable added-version coverage produce warnings, even when other files have
scan coverage. Recognized manifest/lockfile pairs may share coverage within their project.
New/changed Git, local, alias, patched and custom-registry declarations are
reviewed separately rather than silently scanned as public-registry packages. Registry configuration changes,
unsupported non-Actions dependency additions and executable Mix manifest changes also require manual review.
GuardDog also scans added or changed remote GitHub Actions and reusable workflow references found in changed
workflows or dependency review. Subdirectory references are scanned as their entire repository at the specified
ref. Local actions, Docker references, invalid inputs and scanner failures produce non-blocking warnings; mutable
refs can change after scanning. The separate Actions allowlist and SHA-pinning policy still applies.
Hex 2.8.0 audits the complete Copi lockfile only when that lockfile is added or changed, checking known advisories
and retired packages. Other dependency changes, including changes to the Mix manifest without a lockfile change,
do not run Hex; executable Mix manifest changes still require manual review. Removed or moved Copi lockfiles also
require manual review. The Hex job uses Ubuntu 24.04 for compatibility with its pinned setup action. PR project code and dependency
install scripts are not executed; only a validated literal Hex lockfile is used.
New/changed non-default Hex sources are compared with the base lockfile and require separate review; an unchanged
Git entry is not treated as a newly introduced source. Hex audit is not a detector for previously unknown malware.
Vet 0.1.0 now runs in a separate job to statically inspect locked Hex dependency source for risky compile-time
and runtime capabilities, obfuscation, network access and other supply-chain indicators. The workflow fetches
exact Hex package tarballs without loading or compiling the PR's Mix project. Packages at or above Vet's configured
50/100 risk score block the dependency-safety gate. Git and non-default registry entries remain explicit
manual-review items because their source is not fetched by the Vet job.
Guard Dog also does not detect malware, but it identifies risky capabilities that may be an indicator that the 
depedency can run malicious code. By independently identifying and reviewing risky dependencies, it becomes possible
to reduce the possibility for remote code execution. We therefor can better assert whether a specific dependency is
safe to update or whether it warants additional care during the dependency review process.
Unknown malware, unreported dependencies, compromised publishers and distribution artifacts not examined by the scanner remain explicit residual risks. 
Local and other non-registry sources are listed as excluded from GuardDog. Changed exclusions require manual review.
Scanning a registry package does not scan modifications made by local patches and is therefor still a threat when 
locally developing the code, however, this threat is better mitigated on the local network of the developer machine.
Manifest source declarations are reviewed separately. 
The registry scan uses locked versions rather than resolving every possible manifest version.
Unchanged versions are not rescanned, so newly discovered threats in those versions may be missed. It is therefor
necessary to regularly review the merged pr before release to see whether there are large gaps that warrants a 
separate review before release.

Detected findings and source-review findings block automatic Dependabot approval. Scanner errors and incomplete
scans do not block it, so a successful check can have reduced or no scan coverage.

Dependency-scan comments report suspicious results even after an initially clean PR, and report resolutions,
including removal of all previously scanned dependencies. Only consecutive identical semantic results are
suppressed, including across revisions. A recurrence after a resolution is reported again. Only bot-authored
scanner markers participate in deduplication. Separate source-review findings and scan warnings are included in comments.
Preparation or scanner errors, missing reports and incomplete coverage are reported as warnings. Errors while
reporting results or updating GitHub status may still prevent the gate from completing. The workflow retains findings
from available partial reports and continues scanning other packages after individual failures. If a job ends before
emitting its report, its findings may be lost. It is important to keep in mind that GuardDog findings are suspicious indicators, not proof
of malicious intent. The same is the case for Hex findings that identify vulnerable or retired packages.
GuardDog can emit feed/cache diagnostics on stderr while exiting successfully with an empty JSON `errors` object;
these diagnostics are warnings and are logged separately from its JSON report.
The trusted `master` push and daily cache workflow seeds GuardDog's bundled feed data and saves only a
diagnostic-free refresh in a version-specific Actions cache. PR scans restore that cache and refresh it locally
before processing dependency inputs. Recognized feed rate limits are retried twice with bounded delays.
If the trusted refresh fails, its workflow emits a warning and saves no new cache if that is the case.
The existing cache or bundled feed data remains available and may be stale if so happens.
Other diagnostics, or a rate limit that persists after retrying, do not block the gate. If cache refresh fails,
the scan continues with available feed data, which may be stale.
Source-review findings keep checks failed and labels, ordinary approvals or comments does not automatically clear
them. Maintainers must resolve the source issue or use a separately authorized, audited repository-policy
exception after review. No automatic bypass is provided.

Dependency scan inputs, UTC timestamps, revision identifiers, scanner versions, results and gate decisions are
preserved as per-run audit artifacts for 90 days. Hourly approval evaluations also retain their decision logs.
Actions artifacts are immutable within a run but privileged users can delete them. To address Companion
[DVO2](https://cornucopia.owasp.org/edition/companion/DVO2/1.0/en), export Actions and repository audit events
to an independently administered append-only store, set an approved retention policy and monitor missing/failed runs.
That external destination and repository settings must be configured by a maintainer.

For Companion [DVOK](https://cornucopia.owasp.org/edition/companion/DVOK/1.0/en), scan jobs do not install project
dependencies or run PR code, actions are pinned to commit SHAs, and scanner releases are pinned. Package
lockfiles and their integrity checks are kept, review registry/source changes and install scripts, enforce maintainer MFA,
and protect workflow changes and release credentials. GuardDog and its complete Python dependency closure are
hash-locked; installation requires hashes and wheels from PyPI, avoiding source-build hooks. Keep existing project
lockfile integrity/frozen-install checks.

Companion [DVO9](https://cornucopia.owasp.org/edition/companion/DVO9/1.0/en) also requires protecting workflow/helper
changes. CODEOWNERS explicitly covers workflows, pipeline helpers, scanner locks and their tests. We have
enabled required Code Owner reviews, dismissal of stale approvals and appropriate bypass restrictions in repository
rules. Ownership declarations alone do not enforce review, but it is required for all code regardless.
CI rejects Actions outside its reviewed exact-name allowlist, non-SHA references and missing per-job hardening.
We have also configured GitHub's allowed-Actions restrictions and require a full SHA pinning in repository/organization settings.

Every executing Linux job starts a pinned runner-hardening action. Newly covered jobs use `egress-policy: block`
to observe destinations. Existing blocking policies are retained.

## Dependabot automation

Dependabot automation allow GitHub Actions to create and approve pull requests. Dependabot approval is
reevaluated when the eligibility, dependency-safety, or PR build workflow finishes. Eligible updates are approved
only after all three provide successful evidence for the current revision and mergeability is confirmed; auto-merge
remains subject to branch protection. The workflow also retries open Dependabot PRs every hour.
GitHub may delay or omit events and scheduled runs.

The daily Dependabot update schedule is not a release cooldown, but dependabot does by default delay non-security
updates for 3 days.

Each ecosystem/directory entry allows up to 50 open Dependabot version-update PRs. Once that limit is reached,
Dependabot waits until existing PRs are merged or closed before opening more.

Automatic approvals are not done for major releases Grouped updates are allowed and semantic versioning is not required
in some cases. This includes: `3.19` to `3.22`, `0.2` to `0.9`, and `2026.1` to `2026.12`, while `3.22` to `4.0` is still
considered a major release.
Numeric versions with an optional `v` prefix are supported. Missing or unrecognizable versions require manual
approval. The dependency-file allowlist, dependency-safety gate, and all other approval checks still apply.

Eligibility is recorded on PR events. Existing PRs without an eligibility result need a new PR event, such as a rebase or edit.
A failed eligibility run must be rerun or retriggered.
An ineligible update receives a successful status stating that it is not eligible for automatic approval.
The approval workflow will not approve it. When a leftmost version number changes, the eligibility workflow also
comments on the affected revision with the version change. A successful eligibility status alone does not bypass
other required checks.

The Dependabot conflict-rebase workflow checks PR events, pushes to master, and every hours UTC. It comments
`@dependabot rebase` only on open, non-draft Dependabot PRs targeting master from this repository when GitHub
confirms both a merge conflict and that the branch is behind master. Clean, blocked, or unknown mergeability
states do not trigger a comment. A remaining conflict may receive another request on a later run.

Auto-merge still relies on branch protection for required checks. Other optional workflows do not block it.

The shared PR workflow runs converter tests, the Copi build/tests and Copi smoke
tests on every pull request, without branch or path filters. Smoke tests also
retain their manual, scheduled and path-filtered `master` push triggers.

## Our Threat Models

You may review the threat model for Cornucopia and Copi by using [OWASP Threat Dragon](https://www.threatdragon.com/#/dashboard) and opening copi.json or cornucopia.json at [ThreatDragonModels](ThreatDragonModels).

Note: If you are looking into using Copi, it may be worth looking at some of [Copi's known threats](copi.owasp.org/SECURITY.md#our-threat-model) before doing so to make sure you have prepared yourself accordingly and taken our known threats into account.

The [Cornucopia threat model](ThreatDragonModels/cornucopia.json) records the related threats, their
statuses, and residual risks. The controls below describe mitigations.
The [dependency-safety workflow](.github/workflows/dependency-safety.yml), [Action documentation](.github/actions/dependency-safety/README.md)
and [pipeline helper documentation](scripts/README.md#pipeline-helpers) describe the current configuration.

Threats 11 and 16 remain open for the reasons below.

### Threat 11: Dependency-file review exceptions

Only the dependency files are kept ownerless as CODEOWNERS exceptions limited to the exact requested dependency paths.
Code Owner approval still applies to all other PRs. Automatic approval is restricted independently for the dependency files
and retains general review requirements to ensure no body except for core maintainers can approve and merge them.
The source inspector requires manual review for package.json non-dependency metadata or script changes for certain unsafe source declarations.
Unsupported or uninspectable inputs will result in coverage warnings. Workflows, Python pipeline helpers, scanner locks, their tests and
CODEOWNERS itself have explicit maintainer ownership. Required Code Owner review is set up as a repository
setting. Arbitrary executable behavior in whitelisted manifests and independently running builds is still possible
if malicious code gets inserted within dependencies that don't get flagged as risky by GuardDog or by Google's
Dependabot review procedures. In those cases, we would be at the mercy of the third-party software supplier to
manually remove the package before we trigger the release. Theoretically, a malicious dependency could go undetected for
more than 10 days. It is therefore vital that we regularly review high-risk GuardDog findings in order to see whether
a change to the dependency might have become malicious and not dismiss the findings outright.

### Threat 16: Incomplete dependency coverage

The dependency safety checks warn when changed recognized dependency files lack usable added-version coverage, including mixed
covered/uncovered changes, removals and rename sources. These coverage warnings do not block
approval. The checks scan added or changed remote Actions and reusable workflow references from changed
workflows and dependency review with GuardDog and the entire repository at the ref for
subdirectories. Local Actions, Docker references, invalid inputs and scanner failures are recorded as
warnings without blocking, and mutable refs may be changed after the scan.
That said, the separate Actions allowlist and SHA-pinning policy still applies.
Only recognized manifest/lockfile pairs within a project may share coverage.
The safety checks inspect source data without executing it and require separate review for new or changed Git, local,
alias, patch and custom-registry dependencies, insecure registry settings, unsupported non-Actions
ecosystems and executable Mix manifests. We also compare non-default Hex entries against the base lockfile
so unchanged entries are not mistaken for new sources. Source-review findings keep the check
failed. An ordinary approval, label or comment cannot clear failures.

Partial dependency-graph coverage, unexamined distribution
artifacts, compromised publishers, false negatives and previously unknown malware still remain plausible threats.
Hex audit is advisory/retirement-based, while Vet adds source-level supply-chain indicators. Neither tool proves
that a dependency is malicious or guarantees complete coverage, including generated BEAM behavior, native code
and deliberately evaded patterns. That residual risk cannot be eliminated by these scanners and therefore remains open.
Malicious Elixir dependencies remain the largest supply-chain risk. Vet reduces this gap but does not replace
package-source, publisher and release review.
