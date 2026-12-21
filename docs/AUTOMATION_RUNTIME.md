# Automation runtime artifacts

[Tiếng Việt](AUTOMATION_RUNTIME.vi.md).

For the separate deployment-agent execution and evidence sequence, use the
[live acceptance handoff](AUTOMATION_ACCEPTANCE.md).

Automation requires the protected Linux runtime on x86-64 or ARM64. Use Python
3.12 for the first shared installation; Python 3.11 is the package minimum.
The existing systemd deployments must rebuild their virtual environment against
the new requirements. This repository has no container image definition; retain
the actual deployment image/environment revision in the deployment evidence.

The source and package matrix is recorded in
[package-pins.json](../deploy/automation/package-pins.json). Owner and client use
Playwright **1.62.0**, including its embedded driver, Camoucat **0.5.12**, Camoucore **0.8.3**, Myuri
**5.1.1** from the full recorded source commit, and Cursory **2.1.0**. The candidate
browser is **v159.0-beta.51**. Browser hashes and acceptance are intentionally
absent until the separate live procedure measures them on each architecture.

## Build and retain the source artifact

Build Myuri from its immutable source commit and `python` subdirectory with the
toolchain in [myuri-build.json](../deploy/automation/myuri-build.json). The receipt
records two identical local wheel builds and their LICENSE/NOTICE hashes; it does
not establish native browser compatibility. Retain the wheel and install that
file using `pip install --no-deps --force-reinstall <wheel-file>` in the owner
environment. A VCS-only install is insufficient for activation: the installed
distribution must have `direct_url.json` with the source-built wheel SHA-256.
Keep that receipt alongside the deployment manifest. The general requirements
still pin the source commit so dependency resolution cannot select an unrelated
PyPI wheel.

Preserve the licenses and notices shipped with every dependency. FoxProfile and
the Camoucat and Camoucore Python packages are MIT; the Camoufox browser is MPL-2.0; Playwright
is Apache-2.0; Myuri is LGPL-3.0-or-later and includes LICENSE and NOTICE. Cursory
contains LGPLv3+/GPLv3+ notices. The combined runtime must not be labelled MIT.

## Accepted automation manifest

Set `FOXPROFILE_AUTOMATION_MANIFEST` to an absolute, service-readable JSON file
owned by root or the service account and not writable by group/others. This is
an additional automation check; preserve the existing Worker runtime manifest
and native evidence. The committed
[example](../deploy/automation/runtime-manifest.example.json) has no accepted
entries and cannot enable automation.

The document has `format_version: 1`, `contract_version: 1`, `host_os: "linux"`,
and `runtimes` keyed by `x86_64` and/or `aarch64`. Each independently accepted entry
contains:

| Field | Required value |
| --- | --- |
| `status` | `ACCEPTED`, only after the separate native procedure passes |
| `runtime` | Exactly the nine public version fields from contract v1 |
| `myuri_wheel_sha256` | SHA-256 of the retained source-built installed wheel |
| `native_evidence.status` | `PASS` |
| `native_evidence.architecture` | Exact architecture key of this entry |
| `native_evidence.pins_sha256` | `canonical_digest({"runtime": runtime, "myuri_wheel_sha256": hash})` |
| `native_evidence.checks` | Every required check below is `true` |

The runtime fields are `python_version`, `playwright_version`, `driver_version`,
`camoucat_version`, `browser_version`, `browser_sha256`, `myuri_version`,
`myuri_source_commit`, `cursory_version`. Values are strings. Python is the
installed patch version; `browser_sha256` hashes the actual configured Camoufox
executable, and `browser_version` is checked against its adjacent `version.json`.
The accepted source-build receipt binds the installed Myuri wheel hash to its
immutable source commit. No endpoint, host address, credential, process metadata
or private path belongs in this public runtime object.

Required native checks: `persistent_context`, `native_pipe_bind`,
`private_registry`, `long_path_connect`, `symlink_rejection`,
`unrelated_uid_denied`, `other_run_denied`, `no_tcp_listener`, `stop_save`.
These fields are evidence, not configuration switches. Do not populate them
from offline unit-test outcomes. Live acceptance is described in
[task 9](../openspec/changes/add-pinprofit-automation-sessions/tasks.md).

## Owner boundary

The admitted run flag controls the Camoufox runner. It keeps the saved profile
identity, uses `humanize=False`, prepares normal tabs and page control, then binds
the existing single persistent context with `Browser.bind("FoxProfile automation")`.
No `host`, `port` or other keyword arguments are passed. Normal runs retain their
existing humanization behavior.

The child inherits `HOME=/tmp`, `TMPDIR=/tmp`, the existing GeoIP leaf mapping,
and umask `0077`. Its writable registry stays at `/tmp/.cache/ms-playwright/b`.
The host creates the `.cache` parent with mode `0700` before bubblewrap mounts
GeoIP, so that mount does not create a permissive registry parent. Only the trusted
supervisor receives the pipe marker; it validates and stores the binding for the
exact run. The gateway rechecks the private directory/socket before connecting.
Confirmed cleanup removes only that run's private files and binding metadata;
uncertain process or save outcomes retain ownership.

## Readiness and lifecycle after review

Automation placement uses fresh accepted-runtime readiness in addition to normal
engine readiness. Worker reconnects clear the previous report; the executing
Worker rechecks its pinned artifact before staging and launch. An uncertain run
keeps its original owner. Unchanged executable measurements are reused in a
bounded process-local cache after reopening and checking file identity; manifest,
package, driver, browser-version and Myuri provenance checks still run each time.

Binding observes shutdown and a 30-second startup deadline. An independent
supervisor timer handles a stalled driver without treating forced termination as
clean save. Owner EOF drains accepted output for at most five seconds, with
authority checks still active; failed draining closes with code 1011. Client EOF
revokes the route immediately and does not flush queued commands.

Schema v8 records initiating personal authority for unclaimed local runs and
exact clean-exit evidence for local automation save retry. Migration cancels
pre-v8 unclaimed local reservations whose authority cannot be reconstructed;
claimed and remote runs retain their owners. For an unsaved run, retry verifies
matching clean-exit evidence, the same dead owner and unchanged source data.
Ownership is released only after the normal durable save receipt exists; an
existing receipt is replayed idempotently. Unknown liveness or abnormal exit
after browser effects were allowed holds ownership. Confirmed absence of browser
effects may close as `not_started`. Keep a matched application/catalog/profile/
database backup; older code must not open the v8 database.


## Camoucat telemetry

FoxProfile passes `telemetry=False` to Camoucat for browser launches and cookie helpers.
Confined processes also receive `CAMOUCAT_TELEMETRY=0`. The public profile engine ID remains
`camoufox`. The automation descriptor reports `camoucat_version`. Deploy owner and clients together.
The Python package defaults to beta.48. Install the approved beta.51 binary explicitly and verify
its version, hash and native checks before activating automation.
