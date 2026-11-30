# Automation live acceptance handoff

For the combined Files/automation branch, use the [integration record](../openspec/changes/add-pinprofit-automation-sessions/references/files-integration.md) and Master schema **9**. The source, tests and artifacts below describe the pre-integration automation checkpoint. Rebuild the selected combined revision and record new artifact identities before live acceptance.

[Tiếng Việt](AUTOMATION_ACCEPTANCE.vi.md).

**Deployment-agent work remains PENDING.** The user authorized another agent to
perform final live acceptance. This handoff does not deploy, enable a runtime, or
claim a passing browser test. Target browser/host checks are **NOT RUN**. In the
implementation workspace, `socket(AF_UNIX)` returned `EPERM`. The corrected-source offline
suite passed 1747 tests, with 67 prerequisite skips and 24 real-browser cases
deselected. Three of those skips are blocked native socket fixtures; run them on
the target runtime without a TCP fallback. See the
[review evidence](../openspec/changes/add-pinprofit-automation-sessions/references/code-review-cc.md).

Use the [acceptance matrix](../deploy/automation/acceptance-matrix.json),
[shared contract v1](../openspec/contracts/foxprofile-pinprofit-v1.md),
[tasks 9.1/9.2](../openspec/changes/add-pinprofit-automation-sessions/tasks.md),
and [artifact/manifest instructions](AUTOMATION_RUNTIME.md). Work on disposable
profiles and isolated Master/Worker state. Use only a controlled fixture origin
with synthetic cookie, localStorage, text and upload data. No Pinterest publish,
Google Sheets mutation, account login, CAPTCHA handling or other external account
action belongs to this acceptance.

## 1. Freeze the actual candidate

The recorded runtime-source checkpoint is
`f86560253e530335da29f1747c783424a7cd055f`. The matrix and
[application artifact manifest](../deploy/automation/application-artifacts.json)
bind the wheel/sdist hashes to that exact source tree. The later evidence-only
commit changes packaged compatibility metadata and is a distinct artifact input;
rebuild and record new hashes if you select it or any other revision. Fill the
private working copy with the installed deployment receipt and interpreter
before testing. Master and Worker must use the same selected source revision and
compatible pinned runtime. Record the client harness revision/hash too.

There is no container image definition in this repo. Record the real service
interpreter, installed wheels/native artifacts and systemd/configuration receipt;
record an image digest only if the actual deployment has one. Do not invent an
image revision or substitute a mutable branch name for the selected commit.

Run these existing commands from the selected checkout with its service Python;
keep deployment paths, account data and raw receipts in private evidence:

```bash
git rev-parse HEAD
git status --porcelain
.venv/bin/python --version
.venv/bin/python -m pip freeze --all
.venv/bin/python -c 'import json; from foxprofile_ext.automation.runtime import installed_package_runtime; print(json.dumps(installed_package_runtime(), sort_keys=True))'
```

Compare wheel hashes with `deploy/automation/package-pins.json`,
`package-verification.json` and `myuri-build.json`. Retain LICENSE/NOTICE. Hash
the actual configured Camoufox executable separately on **x86_64** and
**aarch64** and read its adjacent `version.json`. Verify installed Myuri
`direct_url.json` identifies the retained source-built wheel. Package metadata
and a candidate browser version alone do not establish native compatibility.

## 2. Offline gate on the installed candidate

Keep `FOXPROFILE_RUN_NATIVE_X_TESTS` unset or `0`. These commands do not opt in to
real-browser suites:

```bash
.venv/bin/ruff check src tests chrome_engine foxprofile_ext
.venv/bin/ruff format --check src tests chrome_engine foxprofile_ext
.venv/bin/python tools/check_extension_compatibility.py
.venv/bin/python -m pytest -q tests/test_ext_automation_store.py tests/test_ext_automation_admission.py tests/test_ext_automation_gate.py tests/test_ext_automation_http.py tests/test_ext_automation_service.py tests/test_ext_automation_runtime.py tests/test_ext_automation_transport.py tests/test_ext_automation_worker_relay.py
.venv/bin/python -m pytest -q tests/test_ext_automation_authority.py tests/test_ext_automation_gateway_cancellation.py tests/test_ext_automation_lifecycle_review.py tests/test_ext_automation_measurements.py tests/test_ext_automation_placement.py tests/test_ext_runtime_lifecycle_review.py
.venv/bin/python -m pytest -q tests/test_ext_manual_service.py tests/test_ext_manual_http.py tests/test_ext_runtime_hooks.py tests/test_process.py tests/test_control.py tests/test_session.py tests/test_ext_packaging.py chrome_engine/tests/test_engine_unit.py
```

Record command, source revision, interpreter, exit code, passed/failed/skipped
counts and why any case could not run. A skipped/blocked native case stays
unverified. The normal automation POST must fail closed while the accepted
manifest is absent. Authentication checks must still reject missing/wrong
service authority; a personal browser session does not authorize automation.

## 3. Native evidence before enabling the session backend

Resolve the manifest gate in two stages. **Do not edit the source gate, monkeypatch
acceptance, forge PASS evidence or temporarily disable authentication.**

First, under the user's existing live-acceptance authorization, the deployment
agent prepares and executes a disposable **owner harness**, independent of the
session API. It must use the
selected Python/packages, actual private run mount and real confinement builder,
then the existing owner helpers `prepare_owner_registry` and
`bind_persistent_context`. It opens only its own synthetic persistent Camoufox
profile with `humanize=False`. The private test harness is not yet a shipped CLI;
record its source hash and exact invocation in the matrix, rather than assuming
an executable test command exists in this repository. It must use real boundary
checks, not the fake processes/socket functions used by offline tests.

Run the following owner checks independently on both Linux architectures:

| Required native check | Evidence to capture |
| --- | --- |
| `persistent_context` | One existing context; stable synthetic cookies/localStorage, fingerprint and saved identity OS, including an OS different from the Linux host |
| `native_pipe_bind` | Required positional title; no `host`/`port` kwargs; native pathname socket reported by the exact owner |
| `private_registry` | `HOME=/tmp`, `TMPDIR=/tmp`, umask `0077`, private directories mode `0700`, writable registry, unchanged read-only GeoIP leaf mapping |
| `long_path_connect` | Deep physical host path connects through the pinned parent fd and short `/proc/self/fd/...` alias; missing procfs or oversized alias fails closed |
| `symlink_rejection` | Traversal, malformed basename, non-socket target, symlink and root/parent/socket substitution fail before a different target can receive traffic |
| `unrelated_uid_denied` | A different test UID cannot reach the private owner pipe |
| `other_run_denied` | A sibling confined run cannot reach this pipe; closing R1 leaves R2 intact |
| `no_tcp_listener` | No raw Playwright TCP listener or public Worker listener is created; existing PageController/fixture HTTP listeners are identified separately |
| `stop_save` | Exact process cleanup and normal persistent save are confirmed; the profile reopens with the synthetic state intact |

The same host service UID and root are trusted; this feature does not claim
isolation from them. If a namespace, socket or procfs check is blocked, record the
actual error and leave that architecture unaccepted. No abstract-socket or TCP
substitute is permitted.

After these checks pass, the deployment agent may create the architecture's
accepted automation manifest **for the isolated acceptance installation** using
the measured runtime object, source-built Myuri hash and the evidence digest
format in `AUTOMATION_RUNTIME.md`. Keep overall deployment acceptance pending.
Validate it with the real `load_runtime_manifest()` under the service identity;
do not synthesize its return value. Changing an artifact or interpreter afterward
invalidates the matching evidence and requires renewed acceptance.

Preserve the separate existing Worker native manifest/preflight. Its available
measurement command is `python tools/worker_preflight.py --measure-pins OUTPUT`;
it produces `MEASURED_ONLY`, not PASS. Use its documented generate/verify flow
only with actual baseline native evidence. Automation evidence is additional.

## 4. Authenticated Master and Worker integration

Now use the normal four session routes and WSS route from contract v1. Supply
service credentials through `Authorization: Bearer ...` headers from the existing
private credential source inside the harness process. Never place token/grant
bytes in browser argv, shell command arguments, query strings, captured payloads
or logs. Personal and Worker credentials must not substitute for service auth.
Record opaque session/run IDs and exact Worker owner tuples only in private
evidence; public reports contain outcomes and hashes, not endpoint/path/host data.

Execute each matrix case on local ownership and remote ownership with **both
owner architectures**. Remote runs require separate isolated Master and Worker
hosts. Roles can be reversed after full cleanup; four permanent hosts are not
required. Observe one existing browser/context, one admitted client, actual
placement and one-use generation-bound relay grants. A rejected second client
must leave the first connection alive.

Use the PinProfit-compatible client harness with `firefox.connect`, exactly one
borrowed context and new pages inside that context. Attach the existing Camoufox
Myuri adapter once, using saved `identity_os` and `mistake_multiplier=0`; attach
failure ends the session. Check text/contenteditable and Unicode results on the
fixture, without claiming physical key events for Unicode fallback. Check remote
`set_input_files` by comparing received bytes/hash at the fixture. Close only
client-created pages; detach with the connected remote `browser.close()` and
release the session. Never
close the borrowed context or create a new Browser/context.

The matrix also requires Text/NUL fragmentation/coalescing, ordered delivery,
bounded queues/backpressure, explicit rejection above 16 MiB, and rejection of
binary/malformed records without payload logging. Exercise idempotency/races,
all shared admission gates, authorized assigned-user Stop, stale DELETE, 60-second
initial attach deadline, 10-second renew cadence and 30-second renew expiry.
Lease expiry revokes input; it does not prove process death or bound snapshot time.

Inject WSS loss, pipe loss, Worker control loss, generation change, Master restart,
delayed/lost save acknowledgment and failed save on disposable runs. Record that
the exact old route loses authority, uncertain ownership retains capacity, no new
browser adopts the old session, and confirmed cleanup/save releases only its run.
Check ordinary manual/noVNC, cookie/fingerprint helper, PageController, REST/MCP
status and Chrome/Camoufox behavior again after cleanup.

## 5. Recovery, rollback and final report

Use existing profile/catalog/extension-DB backup procedures before the test.
Preserve canonical data, Worker snapshot/receipt and run/lease state from the same
recovery point. Drain new work before rollback. Do not delete a lease, clear a
busy flag, force a new run or restore profile bytes while process/save ownership
is uncertain. Resolve the exact owner tuple through the existing recovery path.

Once clean stop/save is confirmed, restore the retained application/environment
artifacts and matching data/schema backup if rollback is needed. Do not run an
older application against schema v9 or replace current data with an unrelated
backup. Use retained artifacts, not new downloads during recovery.

Return the filled private matrix, candidate/application/environment hashes,
native harness receipt, measured per-architecture runtime manifests and a concise
sanitized report of PASS/FAIL/BLOCKED/NOT_RUN cases. Include latency/memory and
stop/save outcomes. Mark overall acceptance complete only when every required
local/remote case passes on both architectures; otherwise keep the exact blockers
and retain the affected ownership. Runtime acceptance does not authorize external
Pinterest actions or production rollout beyond the user's existing task scope.

## 6. Review regression checks on the live fixture

These extensions of the existing matrix remain **NOT RUN**. Run applicable
checks with local and Worker owners on both architectures; the personal-authority
and local-save checks apply to local ownership. Freeze the corrected source and
record its built artifacts using section 1; earlier receipts identify only their
original checkpoint. Private harness barriers and controlled faults
must preserve the selected product code, real ownership checks and accepted
manifest. Record state ordering, timings, exact cleanup and receipt/revision counts.

| Existing cases | Additional required observation |
| --- | --- |
| OWN-02, API-07 | Stall the native bind response and abort acknowledgement separately. The bind deadline/shutdown event and independent supervisor fallback must stop waiting; late readiness cannot revive the run. Keep an unrelated run alive as a control. |
| API-07, OWN-09, REC-03 | Issue Stop after successful binding but before the supervisor consumes the binding/readiness marker. Buffered exact-owner proof must permit one clean save without returning the run to ready/running. Reopen the synthetic state. |
| REC-01, REC-02, REC-03 | Fail the first local save after durable clean-exit evidence, then retry through Stop/maintenance and after Master restart. Require one receipt/revision. Changing the source before retry or lacking clean proof must retain ownership. |
| Existing multi-user A03/A13/A14/A16/A25 | Revoke assignment, session or account after final authorization and before the exact local claim. No browser effects may follow a losing claim; a claim that committed first remains owned and stoppable. Regranting must not revive a cancelled reservation. |
| REC-01/REC-02 and Worker DW-11/DW-12 | Recover an orphan extraction while another lease survives, then allow normal maintenance with and without active leases. Pause a return transfer between extraction and prepared intent: its data must survive. Prepared data/backups remain intact; orphan batches remove at most eight directories per job. |
| IO-01/IO-02/IO-03, OWN-07 | Count direct PID generation/UID/namespace checks separately from whole-process-table scans. Live validation must avoid full scans; dead-leader fallback retains its existing conservative behavior. A stale reference must leave a replacement run intact. |
| Transport and lease cases | Verify final owner output under backpressure, code 1011 on failed/expired draining, immediate client-disconnect revocation, and cancellation during attach without revoking another client. Delay attach/renew past its prior monotonic deadline; it must not extend authority. |
| Placement and recovery cases | Give an ordinary-ready Worker more free memory than an automation-accepted Worker: only the latter may receive automation. Block all readiness workers while expiring another lease; cleanup must proceed. Exercise shutdown with transient SQLite contention and verify exact terminal reconciliation after successful runtime cleanup. |

The [review report](../openspec/changes/add-pinprofit-automation-sessions/references/code-review-cc.md)
and the runtime lifecycle, service lifecycle, transport and measurement regression
tests identify the offline barriers. They do not establish native acceptance.
Persistent database unavailability or unproved process/save completion remains an
explicit unresolved cleanup outcome; a reported shutdown error is not success.
