# Profile Files implementation handoff

## Ownership and acceptance boundary

Implementation: `IMPLEMENTATION_AGENT`, branch `codex/openspec-multi-user-manual-browser-workflow` in `todaysday/foxprofile`. The user authorized commits and pushes for each completed logical part. Final native browser and deployed Master/Worker acceptance belong to a separate `DEPLOYMENT_AGENT`; they are **NOT RUN** here. This change stays unarchived until its acceptance is actually recorded.

Source: the approved `add-profile-file-exchange` package and shared `foxprofile-pinprofit-v1.md` contract from `Foxprofile_OpenSpec.zip`. This historical Files implementation was delivered separately from `add-pinprofit-automation-sessions`. The subsequent [integration](../../add-pinprofit-automation-sessions/references/files-integration.md) combines both features, stamps the durable automation marker at admission and migrates Master state to schema 9. That integration has its own validation scope; the source/artifact receipts below remain tied to their original commits.

## Review status

The requested non-security `code-review-cc -xhigh -fix` is complete for available offline checks. All 55 confirmed findings are fixed; CC26/37 remain explicit deployment gates, and CC46 was refuted. The 12 independent batches and one fresh sweep are recorded in [code-review-cc.md](code-review-cc.md), with all 58 candidates in [code-review-cc-audit.json](code-review-cc-audit.json).

## Reviewed Files source and distributions before integration

Use runtime source **`fd62da3394277c3206abafb6f99df80398f15f5a`**, tree **`be228f2327e6f33909fff6d775f5befbb9c47a7e`**, and the matching artifacts below. Whole-source verification: **1754 passed, 64 skipped, 24 deselected, 11 warnings in 319.27s (0:05:19)**. Ruff/format (285 files), three JavaScript modules, strict OpenSpec and compatibility/rehearsal (90 routes, 107 hooks, 42 launch callsites) pass. All 251 runtime payload files match the exact source archive, wheel, sdist and isolated installation. [offline-verification.json](offline-verification.json) contains command/log hashes, input identities and the complete receipt.

| Artifact | SHA-256 |
|---|---|
| `foxprofile-2.4.1-py3-none-any.whl` | `2a272d1e164282ee4b92d1ddd40b6b0c43065d81e0bacca53984d1d037f10c26` |
| `foxprofile-2.4.1.tar.gz` | `8eedf91b6f3d02bf6d4b0abe59985e614aeb97f3077952c4542a8e681884c550` |

Build timestamp: `SOURCE_DATE_EPOCH=1796006954`. The subsequent evidence commit changes packaged `compatibility.json` and is a distinct artifact input; rebuilding any later revision requires recording its own hashes. Executable/test source remains the reviewed checkpoint. Earlier receipts below are historical only.

64 prerequisite skips and 24 real-engine cases deselected. Linux filesystem, SQLite, owned process, local TLS/ASGI and Node DOM fixtures do not establish native browsers or deployed multi-host acceptance. Focused selections overlap and are not summed. No nginx executable was available. The observed Camoufox Python 0.5.9 environment does not validate the selected shared 0.5.10b2 runtime.

Final locked-metadata/package/UI selection: **44 passed, 3 warnings in 45.41s**. Log SHA-256: `b54a217e49427312d3a903f194648f437e2ac41f6c6de2ad150d44b397970cd8`. It checks the evidence register, compatibility hooks, package payload, sdist rebuild, isolated installation and actual Files DOM harness. Only receipt fields were filled afterward; executable/test source and hook contracts did not change.

## Implemented surfaces

- `foxprofile_ext/files/contracts.py`, `transfers.py`: exact-run fingerprints, per-operation durable admission, shared byte and transfer limits, private anonymous staging, handle ownership, cancellation and proven-dead recovery.
- `foxprofile_ext/files/storage.py`: pinned no-follow profile/Downloads descriptors; flat regular-file metadata, version checks, partial filtering, serialized API mutations and atomic no-clobber publication.
- `foxprofile_ext/files/service.py`, `src/api/routes/ext_files.py`: personal authorization, canonical profile/run resolution, raw upload, FD attachment delivery, confirmed/versioned delete, bounded metadata and cancellation-aware response ownership.
- `foxprofile_ext/files/remote.py`, `worker_http.py`, `foxprofile_ext/workers/files.py`: separate exact-bound one-use file grants and outbound Worker HTTPS legs; the WSS control channel carries JSON metadata only.
- `foxprofile_ext/storage/database.py`, `capacity.py`, `runtime/coordinator.py`, `runtime/supervisor.py`, `workers/coordinator.py`, `workers/execution.py`, `workers/agent.py`, `workers/channel.py`, `src/core/container.py`: stop/recovery barriers and composition. Schema 8 records the Master host/process owner of retained file operations.
- `foxprofile_ext/files/native.py`, `src/services/browser/runner.py`, `chrome_engine/engine.py`, `chrome_engine/runner.py`, `requirements.txt`: protected native download preferences and the exact Playwright 1.62.0 persistent-launch adapter. Legacy launch behavior stays on its existing path.
- `foxprofile_ext/assets/panel-files.js`, `panel.js`, `panel.css`, `src/web/index.html`: one shared personal Files panel in the existing Viewer/noVNC wrapper, raw-body CSRF transport, EN/VI labels, explicit refresh, confirmed delete, browser attachment links and view-generation cancellation. A closed file picker cannot submit into a newly selected profile. The same-origin attachment iframe observes bounded JSON errors without fetching file bytes into a JS Blob.

## HTTP contract

All public routes live under `/api/v1/ext/profiles/{profile_id}/files` and require a currently authorized personal account. A service token cannot use Files. The path identifier is the canonical profile ID, while disk access uses the server-resolved actual profile directory name.

| Operation | Preconditions and body | Result |
|---|---|---|
| Initial `GET /files` | Personal cookie | `{run_scope, items, limits}` |
| Later `GET /files` | `?run_scope=...` | Same pinned run, or `409 stale_run` |
| `POST /files/{basename}` | Exact Origin + session CSRF, `X-Foxprofile-Run-Scope`, raw `application/octet-stream` | `201` metadata after complete no-clobber commit |
| `GET /files/{basename}` | `?run_scope=...&entry_version=...` | Attachment from the owned safe FD; no-store |
| `DELETE /files/{basename}` | Exact Origin + session CSRF, scope header and `If-Match` entry version | `204` after version/authority recheck |

`run_scope` is a stateless fingerprint, not an authorization token. Local scope binds profile/run; remote scope also binds Worker, boot and connection generation. `entry_version` binds that scope to device, inode, size, mtime and ctime. A stale view must close/reopen explicitly. No automatic owner retargeting or file refresh is performed.

Limits: 100 MiB per upload; 256 MiB observed folder admission; one upload per profile; 2 GiB per download; 2 GiB Master staging reservations; four logical transfers. Unknown-length uploads reserve the full upload cap. Metadata is bounded by 16 MiB. Claim/connect/idle/total/stop-drain defaults are 300/10/30/900/10 seconds. Reservations remain held until all owned legs and handles have closed. Native browser downloads do not pass through Files upload admission.

## Data and recovery semantics

Uploaded bytes become visible only at final no-clobber publication. A lost response after publication leaves the complete file in place; retry cannot overwrite it. Native `.part`/`.crdownload` entries and recognized companions are hidden from Files without deleting them. Existing snapshot selection remains responsible for regular browser partial state.

Local downloads use their original safe source FD. A Worker download hashes, rewinds and sends that same FD to verified Master staging, without a Worker download copy. The Master validates count/digest and current authority before attachment delivery.

Stop closes file admission and starts exact browser termination concurrently with Files drain. Unconfirmed handles retain the run and its reservations, and cannot authorize snapshot/cleanup. Dead-Master recovery requires the original host/boot and PID-start identity to be proven dead; a retained Worker leg additionally requires exact Worker quiescence or host-fence proof. Service restart, elapsed time and lost acknowledgments alone are insufficient.

Snapshot limits remain 512 MiB compressed, 2 GiB expanded and 100,000 members. Native downloads can exceed those bounds. A successful Files upload/download is not proof that a later full profile snapshot will fit; failed return keeps the existing unsaved/recovery behavior.

## Historical pre-review verification record

The runtime/source checkpoint is **`11b7d695314d2cda5b10b4bbcf5bf733c26be3b3`**, tree **`9cba9c51ffbc05c31ef44c85c7edefafc2600917`**. The foundation commit is `183e2dd66911905904477f0854aef6fe1226fb77`; the personal API/Worker backend is `99754929a727b8a36d85eee2dff28546bad8b788`; native launch is `6c766c3ad05f703a873c428400f86c53dff7f62b`; maintenance is `c3ed821fe7c6b19c2a49b0742905306d4f9c8027`; shared UI is `7f760fd9cb5fab38790022b5fc2ede7871c49ba8`. The checkpoint also aligns existing migration, native-runner and Worker-proof regression fixtures with the implemented contracts.

Observed environment: Linux x86-64, Python 3.12.14, Playwright Python/driver 1.62.0 and Camoufox Python 0.5.9. `references/dependency-identities.json` records package/driver source hashes, both input archive hashes and the unchanged v1 shared-contract hash. `foxprofile-pinprofit-v1.md` at this historical checkpoint is byte-identical to the copies in `Foxprofile_OpenSpec.zip` and `PinProfit_OpenSpec.zip`: SHA-256 `5139d0f498340c581be0dd3d4b69fd82ef4f0bed80efd52aee84b490b40facf6`. All three relative links in the change resolve. `deploy/extension/dependencies-files-py312-linux.txt` records resolved installed versions, without source locations or credentials. These are offline package identities, not live browser executable receipts.

Definitive whole-source verification on the checkpoint above:

| Command | Observed result |
|---|---|
| `python -m pytest -q -rs -m 'not browser' --maxfail=10` | **1510 passed, 64 skipped, 24 deselected, 11 warnings in 293.81s (0:04:53)** |
| `ruff check src tests chrome_engine foxprofile_ext` and `ruff format --check src tests chrome_engine foxprofile_ext` | PASS; 272 files formatted |
| `node --check` for `panel-files.js`, `panel.js`, `panel-manual.js` | PASS |
| `OPENSPEC_TELEMETRY=0 openspec validate add-profile-file-exchange --type change --strict --no-interactive --json` | OpenSpec **1.16.0**: `valid: true`, `issues: []` |
| `python tools/check_extension_compatibility.py` and `--rehearse` | PASS: **90 routes, 105 hooks, 42 launch callsites**; all four deliberate unsafe changes rejected; restored source passes |

Full-suite log SHA-256: `2d0ecefa28795f6d2ce724c37af8efcbc7d8e39c24e3279b6004a89bbf267558`. Compatibility/rehearsal log SHA-256: `f2c4bc598c53380b4c60b5d69c311b1d9ddb10f3d7ab10f4517cafbbb15b3595`. Strict OpenSpec log SHA-256: `ddf38787f974d16435fb70e2ba4afe437ef8bc7e03b492a563dc92cfcd4defc7`. The compatibility register retains the other command receipts.

The 64 skips comprise **44 browser DOM/module** cases without isolated Chromium and **20 native/confinement** cases without their prerequisites. The 24 deselected cases require the actual Chromium engine. Files UI behavior uses the Node DOM harness; actual browser/desktop behavior remains a live obligation. Focused runs overlap this suite and are not summed. Earlier failing diagnostic runs are superseded by the corrected whole-source result; their causes and fixes are retained in `completion.review`.

After locking the register and expanding the existing UI harness to dispatch actual drop events, the final selection passed **44 passed, 3 warnings in 43.37s**:

```bash
python -m pytest -q tests/test_ext_compatibility.py tests/test_ext_compatibility_gate.py tests/test_ext_packaging.py tests/test_ext_files_ui.py
```

Log SHA-256: `343cc58b64eb34fc486e927fe6a56aa1bddec529ce0e934b88f955bc0af8b328`. This separately verifies the final metadata, distribution allowlists, sdist rebuild, isolated installed payload and drop handling while active, busy or stale. Drops cannot bubble to the surrounding page or upload into a newly selected profile. The component required no runtime correction. Final OpenSpec validation still passes. Only receipt fields were filled after this run; executable source and hook contracts did not change.


## Historical pre-review distribution identity

Fresh distributions were built from `git archive 11b7d695314d2cda5b10b4bbcf5bf733c26be3b3` with `SOURCE_DATE_EPOCH=1795997332`, using installed build tools without downloading dependencies. All **250 runtime payload files** match that exact source archive in the wheel, sdist and an isolated `pip install --no-index --no-deps --no-compile` target.

| Artifact | SHA-256 |
|---|---|
| `foxprofile-2.4.1-py3-none-any.whl` | `77d84ad94bd59322c72373b4683b0581a6ff1e8abcdab016ae5d4f95a3b8fa8e` |
| `foxprofile-2.4.1.tar.gz` | `e03c557555e945818c38da163c7eefe35c71a834be338c0a2e3b2a4c47069894` |

These original hashes remain historical receipts for their own source checkpoint. They do not certify the review corrections. Use the current reviewed source/artifact pair near the top of this handoff, or rebuild a later chosen revision and record new hashes.

## Requirement coverage

The table maps C1–C17 to implemented offline checks. Native/deployed observations remain in the separate matrix below; passing a source fixture does not close them.

| Check | Offline evidence | Remaining native/deployed observation |
|---|---|---|
| C1 root/mount identity | `test_ext_files_http.py` actual profile-name roundtrip; `test_ext_native_downloads.py` actual mounted basename; `test_ext_worker_profile_store.py` snapshot return | Actual browser picker and Files share the same mounted Downloads folder on Master/Worker |
| C2 isolation | `test_ext_files_http.py` personal/profile/service denials; `test_ext_files_worker.py` actor/owner/capability bindings | Deployed two-user/two-profile routing |
| C3 auth/lease | HTTP exact Origin, CSRF, personal principal and automation-owner read/mutation tests | Deployed personal sessions; real automation admission when its separate change is implemented |
| C4 filesystem safety | `test_ext_files_storage.py` names, symlinks, special files and partials; HTTP/Worker rejection and cleanup tests | Target filesystem behavior is part of the deployment transfer matrix |
| C5 entry versions | Storage same-FD/changed-entry/cap tests; HTTP stale-version tests | No additional standalone gate; actual native downloads are covered by C10 |
| C6 publication | HTTP collision, interrupted body and lost-response tests; Worker no-clobber, lost-ACK and cancellation tests | Actual remote transfer interruption/ACK loss |
| C7 admission/storage | `test_ext_files_transfers.py` permits/reservations; HTTP cap/quota/ENOSPC; Worker disk preflight | Physical disk use and intended concurrent load |
| C8 capabilities | Worker exact field binding, expiry/replay and stale-generation tests | Deployed Worker replacement/connection generation |
| C9 lifecycle | Two-engine partial-preserving snapshot/return fixture; blocked-stop and startup recovery tests | Real clean return/reopen and failed return/Worker loss |
| C10 native downloads | `test_ext_native_downloads.py` preparation, prefs, preserved options and version refusal; runtime readiness ordering | Real binaries, suggested filename, Downloads UI, prompt, picker, hash and persistence |
| C11 shared UI | `test_ext_files_ui.py` and `ext_files_ui_harness.mjs`: shared panel, refresh, scopes, delete, locale, escaping, generation cancellation, attachment links and dispatched drop events (including busy/stale targets and stopped propagation) | Actual Browser UI/Camoufox noVNC, native chooser, input and Back |
| C12 metadata bound | HTTP and Worker oversized metadata return explicit errors | No additional standalone gate |
| C13 stale run | HTTP same-profile restart; Worker old-owner/generation; UI stale response and attachment scope/version tests | Actual owner replacement while a view is open |
| C14 retained budget | Transfer held-stage/permit/download-cap tests; storage/HTTP quota checks | Measured staging resources and large transfers on target hosts |
| C15 remote FD | Worker direct-source FD/no-copy, changed-source and digest-validation tests | Real Worker-to-Master byte stream and hashes |
| C16 deadlines | Capability TTL, Worker/transfer timeout/cancel and sequential-leg permit tests | Actual network interruption, deadline behavior and resource cleanup |
| C17 drain/UI boundaries | Local/Worker held-handle stop, proof-based recovery, WSS ACK/event teardown, UI stale-generation/escaping tests | Real stop/drain and manual UI behavior during transfers |

## DEPLOYMENT_AGENT: required live matrix

Use synthetic users, profiles and bytes only, on the intended supported protected Linux hosts. Record source and distribution hashes, architecture, Python package/driver versions, the actual Camoufox and Chromium executable paths, reported versions and SHA-256 hashes before testing. No live executable receipt is available from this implementation environment.

| Gate | Required observations | Status |
|---|---|---|
| x86-64 and ARM64, both engines | Browser-visible Downloads path uses the actual mounted basename; native suggested filename and ordinary Downloads UI; normal prompt behavior | NOT RUN |
| Local Master and remote Worker | Upload known bytes, select them through the ordinary native file picker, compare hashes; download native browser output through Files | NOT RUN |
| Browser UI and existing Camoufox noVNC | Same panel, manual refresh, upload/drop confined to panel, delete confirmation, language switch, close/switch and stale-view behavior; noVNC input/Back still work | NOT RUN |
| Personal isolation and automation marker | Two users/two profiles; denied cross-profile/service access; reads allowed and mutations busy during the trusted automation-owned run | NOT RUN |
| Clean stop, return and reopen | Committed Downloads and ordinary partial browser state survive the existing snapshot/receipt path on both hosts | NOT RUN |
| Failure and recovery | Actual full disk, client abort, Worker loss/partition/reboot, Master crash, lost ACK and failed snapshot; no premature reservation release or recovery claim | NOT RUN |
| Resource limits | Concurrent 100 MiB uploads/2 GiB downloads and aggregate budget; physical disk use, process/FD cleanup and measured drain/deadline behavior | NOT RUN |

Keep slice 9 unchecked until each result has evidence. Retain unresolved native/save/recovery observations in the repository-level `openspec/TODO.md`; do not remove uncertain Worker data or infer clean return from a timeout.


### Review handoff — concurrent attachment navigation (CC26, PLAUSIBLE)

The current view uses one iframe target for attachment links. Offline verification establishes shared targets and potentially long remote staging before headers, but does not establish browser cancellation behavior. On each supported browser, create two synthetic ready files, delay the first attachment response headers, and click both links before those headers arrive. Record connection cancellation and actual filenames/bytes received; compare independent frame targets as a control. If confirmed, retain ordinary attachments and per-request scope/version checks while introducing verified independent targets or visible preparation serialization. Do not mark this passed from the DOM harness. This belongs to task 5.4/slice 9 and remains open.


### Worker heartbeat retry compatibility

The reviewed Worker adds `running_runs` (current RUNNING profile/run pairs) to its bounded heartbeat inventory. The reviewed Master validates that inventory as a subset of `active_runs`, then retries readiness through the existing bounded reconciliation queue alongside retained stop proofs. Missing `running_runs` remains accepted, but an older sender cannot retry a one-shot readiness event omitted under queue pressure. Install the matching reviewed revision on both peers; include proof-queue saturation plus a concurrent start in the deployment test. A delayed readiness callback must not revive a stopping/closed run or a replacement owner.

### Worker context revision initialization

The reviewed Worker adds `capacity_recovery.run_context_revision` and the persistent `worker_context_insert`/`worker_context_update` triggers in its existing transactional initialization. This bounds repeated parsing of unchanged context maps while retaining a fresh SQLite revision check on each read. Cross-instance and raw SQL context writes invalidate the cache; returned context values are detached. Existing Worker databases gain the column/triggers atomically, with migration rollback and reopening covered offline. The Worker table allowlist and `user_version = 1` remain as before; the separate Master schema stays at version 8. No Files owner, liveness or run-state validation is cached.

### Review handoff — actual nginx ingress (CC35/36)

Use the updated shared proxy location with `proxy_request_buffering off`, HTTP/1.1 and `proxy_read_timeout 960s`. This allows the 30-second metadata command plus 900-second transfer budget before remote attachment headers, with 30 seconds of margin. Response streaming, `proxy_send_timeout 90s`, unlimited archive import and application keepalive remain. On the target host run `nginx -t`, verify early application admission/rejection for both personal uploads and Worker POSTs, and observe proxy temporary disk use. Exercise a progressing remote download whose personal GET stays silent beyond 90 seconds before delivering verified bytes. The five offline configuration tests do not substitute for these installed-proxy checks; no nginx executable was available here.

### Review handoff — selected shared runtime (CC37, PLAUSIBLE)

The recorded offline Camoufox Python 0.5.9 environment is historical test evidence only. It does not validate the selected matrix in `openspec/contracts/foxprofile-pinprofit-v1.md`: Python 3.12 for the first common runtime (dependency floor 3.11), exact Playwright Python/driver 1.62.0, and Camoufox Python 0.5.10b2 from the specified source with wheel SHA-256 `e387227d256d260f74b71d7c8c57eb1011be06983bfe5ca92d78b283122b3ff4`. At that historical checkpoint, generic application requirements and the offline dependency snapshot did not enforce this deployment selection. The later automation integration pins Camoufox 0.5.10b2 and checks the selected package with Files offline regressions; architecture-specific native acceptance remains open. Before activation, the deployment owner must constrain and verify the installed owner/client packages, record actual architecture-specific Camoufox/Chromium binary hashes, and run the native matrix. The shared contract's Camoufox browser candidate `v159.0-beta.43` still needs those native observations. Do not relabel historical 0.5.9 receipts or infer beta compatibility from the offline launch seam. This remains part of task 5.4/slice 9.
