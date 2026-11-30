# PinProfit automation sessions — implementation evidence

The subsequent [Files integration](files-integration.md) combines this feature and Myuri typing with the reviewed Files branch. It uses Master schema 9 and separate combined-source verification. Receipts below remain evidence of their original automation commits.

## Scope and source

- Repository: `todaysday/foxprofile`.
- Feature branch: `codex/add-pinprofit-automation-sessions`.
- Requested base: `codex/openspec-multi-user-manual-browser-workflow`,
  `caccfb674760bc2de1169ca57751c5296f8e8bb8`.
- Input: the supplied `Foxprofile_OpenSpec.zip`, this change and the shared
  [contract v1](../../../contracts/foxprofile-pinprofit-v1.md).
- Source checkpoint: `d275ec07c02d82185f5b5b98a4013cccdcd55117`,
  tree `c9c55fa5e519260f66c681e2e17e788943d77c97`. The compatibility register retains historical
  receipts under their original revisions. The later evidence-only commit changes
  packaged metadata and is a distinct artifact input.

This implementation is limited to FoxProfile. The PinProfit adapter, file
exchange change, connected-client smoke and deployment acceptance are separate.
The user explicitly assigned final live tests to another agent. Tasks 9.1/9.2
remain open and this change is not archived.

## Implemented boundaries

| Boundary | Implementation and invariant |
| --- | --- |
| Storage/admission | Schema v7 extends the existing run ledger and private runtime descriptors. A session claim and capacity/run reservation commit in one SQLite transaction before process or Worker effects. The existing global profile and capacity rules still apply. |
| Idempotency | `(service identity, request_id)` retains the same session for the same profile, including terminal results for 24 hours. A different profile conflicts. Active or uncertain owners never expire by record age. |
| HTTP | Four contract routes use current service Bearer authority. GET is read-only. The public descriptor contains the exact contract fields, saved profile OS and nine validated runtime fields; it excludes private endpoints, Worker identity and credentials. |
| Lifecycle | Starting, ready, attached, stopping and terminal states use exact run ownership. A live process uses monotonic attach/renew deadlines. Restart enters recovery; timestamps are never death or save proof. |
| Shared gate | Existing application, catalog, manual, runtime and sync boundaries reject competing start/control/helpers/mutations. Detached read-only metadata and an authorized explicit Stop remain available. Internal cleanup/save rechecks the exact owner tuple. |
| Owner runtime | Only an automation run uses `humanize=False` and binds its one existing persistent Camoufox context. The pinned API requires a positional title; no host, port or workspace keyword is passed. Normal launches retain their prior options. |
| Local transport | Strict UTF-8 JSON WebSocket Text frames map to NUL-delimited native pipe records, with framing, size and queue bounds. A retained dirfd walk validates the private directory, ownership, socket and short procfs alias; no TCP fallback exists. |
| Worker transport | A separate outbound relay consumes a hash-only, one-use, expiring grant for the exact profile/run/Worker/boot/generation. Readiness, attach, renew and grants recheck the current Worker inside their transaction. Draining does not revoke an already owned session. |
| Stop/save | Disconnect, expiry and authorized Stop revoke access before exact-run cleanup. Capacity and profile ownership remain held until confirmed death and `saved` or `not_started` proof. Unknown save or process state remains recoverable. |
| Startup/distribution | The existing container composes the service, gateway and Worker relay. Startup recovers durable sessions. The finite compatibility inventory records the reviewed route/signature additions, and the package includes the new runtime modules. |

The source implementation reuses the existing protected application, capacity
ledger, runtime supervisor, Worker channel and profile-save journal. It adds no
second profile manager or browser context.

## Runtime and artifact receipts

The application now requires Python 3.11 or newer; the first common runtime is
Python 3.12. Exact selected owner versions are Playwright and driver 1.62.0,
Camoufox 0.5.10b2, Myuri 5.1.0 from immutable source
`43da392c62de81227647b545b9278da716f72cc4`, and Cursory 2.1.0.

The [package pins](../../../../deploy/automation/package-pins.json),
[package inspection receipt](../../../../deploy/automation/package-verification.json)
and [Myuri build receipt](../../../../deploy/automation/myuri-build.json) record
source revisions, versions, wheel hashes and license/NOTICE contents. Two Myuri
builds produced the same SHA-256:
`dbb81ffaf46714daf3250860310422d34f17c5e0c2e112c32ede0e8d52373d43`.

The browser candidate is `v159.0-beta.43`. No architecture-specific browser hash
or native PASS was supplied or fabricated. The committed automation manifest
example cannot enable automation. Activation requires the installed artifacts
to match a separately accepted, architecture-specific manifest and real native
evidence. Existing Worker manifest/evidence requirements also remain in force.

### Application source artifacts

The [application artifact manifest](../../../../deploy/automation/application-artifacts.json)
records a fresh build from the exact git archive, build tool versions and source
timestamp. All **248 runtime payload files** match the source bytes in
the wheel, sdist and isolated no-dependency installation.

| Artifact | SHA-256 |
| --- | --- |
| `foxprofile-2.4.1-py3-none-any.whl` | `ac87d8a311b2a316d570632fd11c66e05e1a09a8c7ba8d01dd064a91b486ddc9` |
| `foxprofile-2.4.1.tar.gz` | `df1aef806d59ee176255722534e4f90891b19b6b9428d32f4803268429c6ba5d` |

These hashes identify the stated source checkpoint, including its packaged
compatibility register. Build a new artifact and record a new receipt when using
the later evidence-only commit or any other revision.

## Offline verification

The definitive integrated result is **1570 passed, 67 skipped, 24 deselected, 11 warnings in 288.36s**. The full log
SHA-256 is `eb41d0384e7d7625a65f2098b660bad2c31ada89a243088c56512419e557df85`. Overlapping focused counts are diagnostic
checkpoints and must not be summed. All 18 applicable declared runtime, extension
and development version constraints were checked. The final run used FastAPI
0.165.0 and Uvicorn 0.55.0.

The compatibility gate passes **90 route/method entries, 98 hooks and 42 launch
callsites**, including rejection of deliberate unsafe drift in the regression
suite. Ruff, formatting (274 files) and whitespace checks pass. The package tests
built wheel/sdist, rebuilt the sdist and checked isolated installed resources.

Commands used for the final offline gate:

```bash
.venv/bin/python -m pytest -q -rs -m 'not browser' --maxfail=8
.venv/bin/ruff check src tests chrome_engine foxprofile_ext tools
.venv/bin/ruff format --check src tests chrome_engine foxprofile_ext tools
git diff --check
npx --yes @fission-ai/openspec@1.16.0 validate add-pinprofit-automation-sessions --type change --strict --no-interactive --json
```

The strict OpenSpec validation completed with one valid change and no issues.
The focused transport/HTTP checkpoint completed with 50 passed and three native
socket fixtures skipped for the explicit execution-policy denial below.

Integration review found and addressed current-Worker generation changes between
description and state transition, slow readiness blocking the lease watchdog,
and the exact-start/Stop save boundary. The broad regression also exercises the
real authenticated HTTP facade and stopped-installation migration/backup paths;
their final results belong to the integrated receipt above. The final namespace
cache test ran successfully after installing Camoufox and its dependencies in
the virtual environment instead of relying on a user-site directory correctly
excluded by confinement. No assertion or confinement rule was weakened.

A fresh private installation of the four recorded owner wheels also passed the
real package/embedded-driver validator and retained the exact Myuri source-wheel
provenance. This metadata check does not claim browser compatibility.

## What remains unverified

The workspace rejects native `AF_UNIX` socket creation with `EPERM`. Three native
transport fixtures are therefore **BLOCKED/NOT RUN**, not successful native
tests. Mocked framing/path fixtures do not replace them, and no TCP substitution
was used. Other native browser/confinement prerequisites and real browser suites
are reported separately by pytest.

No target service, Master/Worker host, real persistent browser, Pinterest account
or other external account action was used. The source and package checks do not
establish native bind compatibility, browser-visible identity, another UID's
isolation, real disconnect timing, save across two hosts or measured resource
headroom.

The [acceptance handoff](../../../../docs/AUTOMATION_ACCEPTANCE.md) and
[acceptance matrix](../../../../deploy/automation/acceptance-matrix.json) give the
separate deployment agent the exact evidence fields, owner-harness sequence,
native path/ownership cases, local/Worker scenarios and recovery/rollback steps.
All target evidence is pending. Remaining work is also tracked in
[the repository TODO](../../../TODO.md).

## Final evidence metadata gate

The locked-register compatibility and distribution selection completed with
**39 passed, 3 warnings in 42.94s**. Log SHA-256:
`b85f8a9e56157cd4f9e05a3cc19a1abe11d037a987126830bb6d6aaacf05cb4e`. It covers the explicit compatibility inventory, deliberate
unsafe-drift rejection, wheel/sdist allowlists, sdist rebuild and isolated installed
resources. The subsequent receipt fields add no executable, schema or hook change.


## Subsequent xhigh review checkpoint

The earlier source, test and artifact receipts above remain historical. Corrected source `f86560253e530335da29f1747c783424a7cd055f` and its definitive 1747-test regression, complete 26-candidate audit and matching artifacts are recorded in [code-review-cc.md](code-review-cc.md). Native tasks 9.1/9.2 remain pending.
