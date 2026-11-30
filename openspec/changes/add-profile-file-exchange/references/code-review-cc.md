# Files xhigh review and fixes

## Scope and status

Review scope: `caccfb674760bc2de1169ca57751c5296f8e8bb8..fc135f97187223b98dfe07d06752461b30273973`, on branch `codex/openspec-multi-user-manual-browser-workflow`. The user requested `code-review-cc -xhigh -fix`, independent verification in batches, and commits/pushes for completed logical parts. Findings use an immutable copy of the original head while fixes proceed separately.

**Completed for the available offline environment.** All non-security first-pass angles, 12 independent verification batches and the single fresh gap sweep are complete. Of 58 canonical candidates, 55 are CONFIRMED and fixed, 2 remain PLAUSIBLE deployment gates (CC26/37), and 1 is REFUTED (CC46; historical recovery retained). No confirmed finding remains unfixed. The user's later instruction disables the security angle; its earlier completed observations are retained only as duplicate historical evidence of independently found correctness defects. No further security review is performed. Native/deployed acceptance remains assigned to the separate deployment agent, with task 5.4 and slice 9 open.


## Final corrected-source evidence

Runtime source: **`fd62da3394277c3206abafb6f99df80398f15f5a`**, tree **`be228f2327e6f33909fff6d775f5befbb9c47a7e`**. The later evidence commit changes only the compatibility register and documentation/review data. Full sanitized findings are in [code-review-cc-audit.json](code-review-cc-audit.json); [code-review-cc.json](code-review-cc.json) ranks 15 entries, prioritizing the two remaining deployment actions and then fixed impact. Source locations refer to each finding's immutable `location_commit`; fixed findings are not current defects. Exact commands, hashes, artifact receipt and limits are in [offline-verification.json](offline-verification.json).

| Gate | Observed result |
|---|---|
| Whole offline suite | **1754 passed, 64 skipped, 24 deselected, 11 warnings in 319.27s (0:05:19)** |
| Ruff lint/format | PASS; 285 files formatted |
| JavaScript syntax | PASS for Files, panel and manual modules |
| Strict OpenSpec 1.16.0 | PASS; no issues; shared contract matches both input ZIPs |
| Compatibility and rehearsal | PASS; 90 routes, 107 hooks, 42 launch callsites; four deliberate drift cases rejected |
| Source/wheel/sdist/isolated install | PASS; all 251 runtime payload files match |

Whole-suite log SHA-256: `7dd386b2b5001de62352619f460e11052a0660f557e917f6e547c0ce4df5f450`. Compatibility log SHA-256: `230af69a3d3ea499bd39a400f0ae1bbf71024d735458c439f08ce0d5dae680a2`.

| Artifact from the source checkpoint | SHA-256 |
|---|---|
| `foxprofile-2.4.1-py3-none-any.whl` | `2a272d1e164282ee4b92d1ddd40b6b0c43065d81e0bacca53984d1d037f10c26` |
| `foxprofile-2.4.1.tar.gz` | `8eedf91b6f3d02bf6d4b0abe59985e614aeb97f3077952c4542a8e681884c550` |

64 prerequisite skips and 24 real-engine cases deselected. Linux filesystem, SQLite, owned process, local TLS/ASGI and Node DOM fixtures do not establish native browsers or deployed multi-host acceptance. Focused selections overlap and are not summed. No nginx executable was available. The observed Camoufox Python 0.5.9 environment does not validate the selected shared 0.5.10b2 runtime.

CC26 requires supported-browser concurrent attachment navigation with delayed headers. CC37 requires exact selected-runtime installation/activation and native evidence. Both remain in the handoff/TODO under the separately assigned deployment owner. Actual nginx streaming/deadline behavior and the existing task 5.4/slice 9 matrix also remain open. The earlier interrupted suite and its intermediate artifacts are not final acceptance evidence. Code Simplifier was applied before each logical fix commit and reviewed the final evidence organization; all review commits include `openspec/TODO.md`.

Final locked-metadata/package/UI selection: **44 passed, 3 warnings in 45.41s**. Log SHA-256: `b54a217e49427312d3a903f194648f437e2ac41f6c6de2ad150d44b397970cd8`. It checks the evidence register, compatibility hooks, package payload, sdist rebuild, isolated installation and actual Files DOM harness. Only receipt fields were filled afterward; executable/test source and hook contracts did not change.

## Completed fix batches

### Storage entry and ownership boundaries

An independent verifier confirmed CC01, CC02, CC05, CC07 and CC08 on the original source.

| ID | Corrected behavior | Regression evidence |
|---|---|---|
| CC01 | Ready basenames up to the existing 255 UTF-8 byte limit work without constructing overlong companion paths. | ASCII and multibyte names at 244, 245, 250, 251 and 255 bytes; native list/read/delete and upload publication. |
| CC02 | Mixed-case `.part`/`.crdownload` suffixes hide and block the same exact-case companion across list, metadata, download validation, delete and upload. | Four suffix spellings; a different-case base remains independent; partial state remains untouched. |
| CC05 | A file removed after open yields an entry-scoped stale error and closes its FD; unrelated listing entries remain available. | Deterministic real unlink between open and named stat, covering list/metadata/download/delete. |
| CC07 | A failed initial root/Downloads identity check closes both opened descriptors, including the native helper's direct context. | Root and Downloads replacement with actual FD checks. Managed HTTP ownership already had a cleanup guard. |
| CC08 | Shared Master staging resides beside its extension database, outside profile names; deleting a pre-existing legal `.foxprofile-files` profile cannot remove staging. | Public upload succeeds before and after deleting the pre-existing profile through the authorized application path. Existing profile data is not moved. |

Validation: `python -m pytest -q tests/test_ext_files_storage.py tests/test_ext_files_http.py tests/test_ext_native_downloads.py` — **87 passed, 3 warnings**. Log SHA-256: `85a46c5f76905a5b8a4de6f8f9a76dc66e82de18a6f0bfe29708da54a18bfdb8`. The new regressions reproduced the original failures before the fix; the publication test uses the same linkable anonymous-file flags as production. Ruff lint/format and `git diff --check` pass. Code Simplifier retained one suffix parser, descriptor-relative scans and existing error/ownership types; no filename-limit reduction or partial-state deletion was introduced.

The pre-review whole-source and distribution receipts in `implementation-handoff.md` remain historical. They do not certify the corrected source. New exact-source receipts will be recorded after the complete review.

### Cancellation and joined cleanup

Independent batch v02 confirmed CC04, CC11, CC12 and CC13 on the original source.

| ID | Corrected behavior | Regression evidence |
|---|---|---|
| CC04 | Directory mutation locks use nonblocking attempts with deadline/cancellation checks while another owner holds the lock. | Upload and delete stop before the first owner unlocks, for cancellation and timeout; original bytes remain unchanged. |
| CC11 | Stop drain and shutdown retry failed cleanup only after the operation is closing with no live references. Failed cleanup remains charged. | Public list/upload/delete recover via cancel/drain, without manual access to private operations; transient handle and SQL-delete failures recover through drain/shutdown; a pinned leg stays open and charged. |
| CC12 | Both link and copy publication recheck authority after the final quota scan, immediately before publication. | Cancellation and timeout at the final scan publish no file for either path. |
| CC13 | Partial discovery, listing, quota and direct companion scans check operation cancellation/deadline on each entry. Master and Worker pass inexpensive operation checks to storage. | Deterministic cancellation/expiry at the fifth entry stops every scan there, including skipped directories; existing Worker/HTTP ownership regressions pass. |

Validation: `python -m pytest -q tests/test_ext_files_storage.py tests/test_ext_files_http.py tests/test_ext_files_transfers.py tests/test_ext_files_worker.py tests/test_ext_files_startup.py` — **147 passed, 3 warnings**. Log SHA-256: `cdacbd24ce2268d2c9157e9f773321eb77ba1c6975bfaca98bcb67e3fcf0f1ae`. The initial regression run reproduced all 19 targeted failures. An older mutation test now observes that file access waits for the lock; authority may be checked while waiting. It still proves stale deletion cannot remove the replacement, and always joins its thread on failure.

Code Simplifier extracted cheap cancellation/deadline checks from full authority checks, reused the existing shared quiescence loop with a cleanup callback, and preserved the operation's single ownership gate. No cleanup retry closes a live owner or releases a reservation by elapsed time alone. Ruff lint/format and whitespace checks pass.

### Transport progress and completion

Independent batch v03 confirmed CC09, CC10, CC14 and CC15.

| ID | Corrected behavior | Regression evidence |
|---|---|---|
| CC09 | Blocking Files work uses the existing AnyIO worker pool, leaving asyncio's default executor available for command replies, heartbeats and browser Stop. | Two Files waiters can receive replies through a two-thread control executor; both shared Worker and personal API helpers are covered. Independent verification also exercised real ProfileFiles/RemoteFiles/hub request/result handling. |
| CC10 | Prepared upload cleanup has its own idempotent task; repeated cancellation joins it without cancelling it before startup. A failed close stays owned for a later retry. | Duplicate cancel, simultaneous drain and cancel-then-drain all close the actual anonymous stage on the first drain. |
| CC14 | Cancellation-time join is shielded from AnyIO level cancellation while still joining the original I/O owner and preserving asyncio cancellation propagation. | Actual Worker response disconnect under ASGI 2.3 joins blocked I/O without thousands of shield retries. |
| CC15 | Each chunk is validated after reading; the final payload is held until expected length, EOF and source version pass. Empty-file headers are also delayed until validation. | h11 client parsing proves changed empty, one-chunk and final-chunk sources cannot produce a complete 200 attachment; unchanged controls still match exactly. Buffering remains one chunk plus the EOF probe. |

Validation: Files review/HTTP/Worker plus Worker agent/review selection — **103 passed, 3 warnings** (log SHA-256 `807efba2ef292c4aac40451b43d6908f6dff98cac001451e4059ff643a63a8b7`). Final new-regression selection — **12 passed, 3 warnings** (log SHA-256 `4550a4735f9e2bcab712005462237908f755c66981413db016638546890fb53f`). The same corrected test harness against the immutable pre-review runtime yields **9 failed, 3 passed**, as expected. An earlier diagnostic harness mishandled empty h11 wire fragments and was interrupted; it is not acceptance evidence.

Code Simplifier reused one owned-I/O helper for both public and Worker transport, kept lifecycle shielding in the existing join helper, and folded final attachment validation into the streaming loop instead of introducing a second buffer or whole-file copy. Ruff, formatting, whitespace and compatibility checks pass (90 routes, 105 hooks, 42 launch callsites).

### Local runtime readiness and maintenance

Independent batch v04 confirmed CC16, CC17, CC18 and CC19. CC19 is a pre-existing defect in the touched maintenance function, rather than a newly introduced regression.

| ID | Corrected behavior | Regression evidence |
|---|---|---|
| CC16 | Local Files requires the current runtime host, matching retained supervisor descriptor and verified run liveness. Operation revalidation repeats the same check. | Initial list, scoped refresh, upload, download and delete reject foreign-host, UNKNOWN, missing-descriptor and mismatched-supervisor runs. A separately verified healthy run still works while the global recovery bit is set. |
| CC17 | After Files reclaims dead ownership, startup reuses local-only ledger recovery to recompute admission readiness; current remote placements/generations are preserved. | UNKNOWN-to-DEAD startup closes the last run and admits a replacement. Another unresolved local owner preserves the block, and a current remote RUNNING generation remains unchanged. |
| CC18 | The configured data root is canonicalized before appending the validated profile name, consistently with RuntimeSupervisor. | Equivalent parent-component spelling supports list/upload/download and returns the exact bytes. Profile/Downloads rooted opens retain their existing behavior. |
| CC19 | Maintenance accepts a historical descriptor only when run/profile/host/supervisor PID/start identity exactly match a closed run. Descriptor history is retained. | Real register/RUNNING/DEAD-close sequence passes; changed profile, host or supervisor identity and the existing orphan/active-state cases still fail. |

Validation: `python -m pytest -q tests/test_ext_files_http.py tests/test_ext_files_startup.py tests/test_ext_maintenance.py tests/test_ext_capacity.py tests/test_ext_access.py` — **134 passed, 1 skipped, 3 warnings**. Log SHA-256: `669ffec04f7b8ec612d8c14084a11c54b4682ea3c01c02d6f3f7d7559b198696`. The new targeted tests first produced 7 failures and 5 passing controls. The existing restart fixture now registers the replacement supervisor through the real registry before asserting the new run's availability; stale-scope and stale-entry assertions remain. Ruff lint/format, whitespace and compatibility checks pass.

Code Simplifier reused RuntimeRegistry/process probing and CapacityLedger recovery instead of adding a parallel readiness state. Maintenance uses an exact NOT EXISTS predicate so orphan descriptors cannot disappear through an inner join.

### Physical disk admission

Independent batch v05 confirmed CC03. Master and Worker preflight now distinguish retained logical reservations from pending physical allocation. Current free space already excludes allocated blocks of an owned stage, so its allocated bytes are not added again as future demand. Full logical reservations remain in the ledger until confirmed cleanup. Buffered/unwritten bytes remain charged. A stage whose FD is unavailable to the manager, including another manager's retained stage, conservatively keeps its full pending charge; no cross-process progress is inferred or reservation released.

Code Simplifier shares one `pending_stage_bytes` calculation between Master and Worker and reads only positive reservations (bounded by transfer admission). It uses allocated blocks rather than apparent file length and adds no progress schema, background job or per-chunk database writes.

Validation: `python -m pytest -q tests/test_ext_files_transfers.py tests/test_ext_files_review.py tests/test_ext_files_worker.py` — **68 passed, 3 warnings**; log SHA-256 `e10f4c2083c2e74fbd22c951a6678ed1223e8a86940dc61733c0436c2409cba6`. Real staged files with modeled current free space cover written/unwritten Master and Worker stages, unchanged retained logical totals, and conservative opaque-manager accounting. The new cases first produced 2 failures and 3 passing controls. Existing zero-space and full logical-budget denials remain covered. Actual low-disk deployment behavior remains assigned to the deployment agent. Ruff/format/whitespace checks pass.


### Worker protocol errors

Independent batch v05 confirmed CC20/21/22. Worker response parsing now accumulates fragmented JSON to EOF within the existing 4 KiB cap, applying the cap before either success or error handling. The outbound source generator retains its actual Files/storage exception when aiohttp wraps a body-writer failure, so a changed source reaches the Master as `stale_entry`/412. Async wait handlers use `asyncio.TimeoutError`, including Python versions where it differs from the built-in exception. Cancellation and remote connection failures retain their existing semantics.

Validation: Files protocol/Worker/transport-review selection — **55 passed, 3 warnings**; log SHA-256 `80411d1ca37a08fd9b86f45615bd29c5f8aa052d7399f748d9cdd30504664443`. The final regression harness against the immutable original runtime produces **6 failed, 4 passed**, including real loopback aiohttp source truncation, fragmented error responses and a distinct asyncio-timeout-class model. The model is not a claim of an executed Python 3.10 interpreter. Intermediate stream-fixture failures were corrected by providing a connected protocol; they are not acceptance results. The existing HTTPX response adapter now models consuming reads and EOF.

Code Simplifier keeps bounded parsing in one response helper and preserves the locally captured source exception without depending on aiohttp exception-chain internals. Ruff lint/format and whitespace checks pass.


### Late browser completion and Files drainage

Independent batch v07 confirmed CC29/30/31/34. The Worker records verified clean tree/helper completion before the bounded Files wait, retains one completion task for that exact run, and resumes archive/proof publication after handles close. Connection replacement retains the clean-save intent and cannot authorize the old generation. The local trusted supervisor stays available to journal its clean-session receipt before releasing the claim. The parent watcher also retains exact-dead abnormal-run reconciliation across late Files cleanup, stopping without release on unknown liveness, process replacement or manager shutdown. No elapsed timeout releases a live or unknown Files owner.

CC31 required no additional executor change: the previously committed AnyIO Files isolation already permits browser Stop while Files threads are occupied. Its new saturation regression fails on the immutable original runtime and passes on the corrected implementation.

Validation: new exit regressions plus affected existing Worker/supervisor/runtime cases — **25 passed, 2 warnings**; log SHA-256 `225314d25bda57b3d06a16f15c56dae6b0e19d5f89f6fc2939609cd1af5143ed`. Twelve new cases include actual SQLite state, owned file handles, a synthetic child/supervisor and receipt-before-release checks; native browsers are not exercised. Initial implementation reproduced five failures and four controls. The new Worker fixture declares its Linux primitive dependency; pure protocol tests remain portable. Source compatibility contracts report no drift.

Code Simplifier reuses the current supervisor, watcher, finalization lock and Files drain instead of creating another cleanup service. Completion tasks are joined on disconnect/shutdown; exact generation checks are repeated after the awaited drain. Ruff lint/format and whitespace checks pass.


### Portable fixture boundaries

Independent CC06 identified native Files construction inside otherwise portable injected-Container tests. Nine test files now guard real Linux Files fixture boundaries, model runner namespace/download-path dependencies explicitly, and use an opt-in Files double for unrelated Container/access/UI composition. Unexpected Files operations through that double fail immediately. Portable preference, capability, schema and launch-contract assertions remain active; production eager Files initialization and recovery are unchanged.

The isolated patch passed its eight affected Linux modules: **226 passed, 2 prerequisite skips**. Its final trace-path assertion passed separately. After integration with the protocol/lifecycle fixes, the absent-capability/PureWindowsPath model passed **30 tests with 3 expected native-fixture skips**, and observed zero unexpected native calls; log SHA-256 `88a07737d73155fc32e5752851620a3dea148a71b0f573fff744f81be3b46396`. This is a synthetic absence model, not native Windows/macOS acceptance. Existing Linux Files storage tests retain their real implementations.

Code Simplifier keeps opt-in doubles explicit and guards mixed modules at the native fixture/case boundary, avoiding blanket module skips. Ruff lint/format and whitespace checks pass.


### Native Chromium preference setup

Independent v06 confirmed CC24 and CC28. Protected native launch now merges its Downloads directory and the existing selected WebRTC policy in the same regular-file reader; it no longer first enters the older blocking preference reader. Ordinary non-native launch keeps its previous setter. The Preferences descriptor has one raw owner encompassing fstat, fdopen construction and JSON parsing, so a parsing exception cannot double-close a reused descriptor.

Validation: native review/download contracts and Chromium engine unit tests — **45 passed, 1 warning**; log SHA-256 `992999871a05fb6f5621a231de1d86cc601893650932d40b63444f040f5ad9dc`. Eight new cases first reproduced two failures and six controls: FIFO routing before any blocking read, unrelated FD survival after parse failure, descriptor cleanup on fstat/fdopen errors, and preservation of direct/proxy policies and unrelated fields in both launch modes. The FIFO integration uses a bounded assertion at the older blocking reader; independent verification also observed the actual baseline FIFO block in a killed/reaped synthetic subprocess. No native browser is launched.

Code Simplifier combines the two native preference writes and gives raw-FD closure one finally block. The compatibility register records the optional policy parameter and its new coverage; source contracts pass after that intentional signature update. Ruff lint/format and whitespace checks pass.


### Files UI errors and recovery

Independent v06/v09 confirmed CC23/25/27/39/42. Both attachment-frame errors and request errors now use the panel's shared translator, preserving Worker/domain messages and treating uppercase/lowercase stale-run responses identically. Files mappings have one exported definition; error codes stay in view state so locale changes retranslate them. Existing validation errors again explain invalid input in EN/VI. An unsuccessful first list explicitly instructs close/reopen, while Refresh remains scoped and stale views never bind a replacement run. Locale changes also update the retained drop instruction and iframe title.

Validation: Files UI and API/UI contracts — **32 passed, 3 warnings**; log SHA-256 `f7b048c8d3246361630bfe1b0aba93dac8fd86b687f8088ec69f77ca5ff45d1e`. The expanded offline DOM harness executes the actual shared request/translation helpers and covers both languages, request versus iframe delivery, domain/Files/unknown codes, stale clearing, initial network failure, explicit reopen and retained-label updates. Existing upload/drop/delete/version/late-result behavior remains covered. Node syntax checks pass; no browser navigation claim is made.

Code Simplifier shares the error registry and existing translator instead of retaining a second mapping, and reuses view message variables for retranslatable codes. Ruff/format/whitespace pass. CC26 remains PLAUSIBLE: actual concurrent attachment navigation requires the separately assigned browser test; its exact delayed-header scenario is recorded in the handoff/TODO.


### Cancellation across adapters and transfer state

Independent v09/v10 confirmed CC40/41/45/49. List/delete and initial download metadata now forward the logical/client cancellation event into the existing hub command waiter. Both public and private HTTP legs share the existing cancellation/deadline-aware guarded wait; a blocked send/body is cancelled and joined before releasing its HTTP pin. Private response completion records the actual final send, preserving successful ASGI 2.3 delivery when disconnect wins the waiter's rescheduling race. Public cancellation behavior remains unchanged, while the private response owns its final completion/cancellation decision.

Remote capability checks invoke the operation authorizer once per boundary. A genuinely distinct additional callback still runs; owner/connection checks remain. Finished capability success is derived from its error value instead of maintaining a redundant completed flag. The transfer's separate local completion/cleanup flag remains.

Validation: Files adapters/protocol/Worker/public HTTP/transport-review selection — **101 passed, 3 warnings**; log SHA-256 `f91f6865afaac722456d1ad280d8dd47917090e2e03afab1eadb4a0a201bbaa7`. Seven initial cancellation/deadline regressions failed before correction. Actual hub waits, SQLite reservations and staged HTTP pins now settle within the short test bound; the delegated wait is joined before final closure. Two counter cases prove one authoritative validation and preservation of distinct policy callbacks. Existing real bridge upload/download regressions cover final-send/disconnect ordering. An intermediate integration run exposed that ordering and an obsolete timeout monkeypatch; both were corrected before this result.

Code Simplifier moves one guarded waiter into the shared Files HTTP module, reuses existing cancellation events and hub support, removes the duplicate private timeout implementation and redundant capability success state. Tests now target the shared timeout owner and observable finish/error state. Ruff lint/format, whitespace and compatibility checks pass.


### Worker event fairness and heartbeat continuity

Independent v07/v08 confirmed CC32/33/38. Full heartbeat inventories resume admission at the first omitted exact event and wrap, so retained suffixes receive service while unacknowledged prefixes remain retryable. Queue saturation no longer disconnects a healthy Worker on a running event. The updated Worker includes a bounded `running_runs` heartbeat inventory from current RUNNING rows; readiness and stopped proofs use the existing event queue, count/byte caps, execution-time owner checks and coordinator state transition. A missing field remains accepted for older peers; reliable saturation retry requires the updated Worker. Deploy matched Master/Worker revisions.

Malformed retained proof identities are skipped before Files operations, while the durable malformed record is preserved. Valid proofs, unrelated heartbeat acknowledgments and running-run leases continue. No malformed record becomes quiescence proof.

Validation: new channel regressions plus existing Worker channel/agent/telemetry/late-exit selections — **107 passed, 2 warnings**; log SHA-256 `1504c5884f3657c5c22256d68f00d4930b71cd3d553c1e4f8ed1958fffabfb15`. Sixteen new cases cover repeated full inventories, count/byte saturation, callback-owned command replies, delayed/replaced readiness and nine malformed identity shapes. Twelve initial cases failed before correction. Local ASGI/WebSocket and real SQLite fixtures establish these results; deployed network loss remains separate.

Code Simplifier reuses inventory validation and the existing bounded queue, retaining only one cursor per connection and creating each proof reference once. Ruff lint/format, whitespace and compatibility checks pass with unchanged public inventories.


### Storage reuse and bounded filesystem work

Independent quality batches confirmed CC43/44/47/48/53/54. Copied anonymous temporary inodes reuse the existing final link-publication sequence, including late authorization and no-clobber errors. Native preference code reuses equivalent descriptor flags and stat identity/content comparisons. Write-only cached identities and waiter-free Condition notifications are removed; the same critical sections retain a reentrant lock and durable drain polling.

Listing checks entries relative to the pinned Downloads descriptor, keeping per-entry cancellation plus initial/final root and leaf checks. A 1,000-file listing now performs **3 root traversals instead of 1,003**; two files likewise require 3 instead of 5. Anonymous same-filesystem publication performs **one locked quota scan instead of two**. Copy publication keeps both its preflight and final locked scan. Final-scan cancellation tests now identify the actual locked scan rather than assuming a call number.

Validation: **115 focused storage/transfer/native tests passed** after the changes; the final publication error-scope refinement and integrated final scan matrix passed **24 tests, 1 warning**, log SHA-256 `d4adc7b0cbaf63997131ad0a9b83da31c7ef45b75b29dfe4425e3de169419373`. Three new counter regressions failed before correction, with 17 behavior controls already passing. The matrix covers root/leaf replacement, cancellation, late collisions, partial companions, quota changes, cross-filesystem preflight and both publication paths. Source compatibility contracts pass.

Code Simplifier reuses the regular-file and final-publication primitives without changing validation bodies or lock scope. The historical named-stage recovery remains: independent CC46 verification executed the actual producer at commit `183e2dd`, so removing its recovery is REFUTED. Unknown historical host ownership still remains retained; no automatic attribution is invented. Ruff lint/format and whitespace checks pass.


### Files rendering cost and numeric typography

Independent CC52/55 confirmed repeated date formatter construction and missing existing data typography for limit amounts. The component now keeps one formatter for its active locale and replaces it only when that locale changes. Limits render their numeric values in the established `.data` span while labels retain their normal style.

Validation: **5 Files UI tests passed, 3 warnings**; log SHA-256 `39988be1a86f51972d9d0aef61a984f6d7c1fece3ace5ed10f2a13fd1e1a285c`. The actual DOM harness renders 250 entries, then refreshes and switches EN→VI. Construction is at most one for opening the whole view, zero for busy/refresh renders, and one for the locale switch; output matches a fresh locale formatter. All six limit amounts use `.data`, including transfer counts. Earlier independent baseline measurement created 250/500/250 formatters for those same phases. Node syntax and whitespace checks pass. Code Simplifier keeps a single bounded formatter, without a cache of arbitrary locales or another rendering subsystem.

### One local stop budget

Independent CC56 confirmed that local Stop could renew the caller's timeout after the concurrent browser-stop/Files-drain phase. One monotonic deadline now begins before cancellation; browser stop, Files drain and final reconciliation receive only the remaining budget. Browser stop still starts concurrently, its executor is joined, and waits hold no catalog/database lock. Zero time still initiates Stop and can observe an already closed run; unresolved occupancy stays retained. The no-Files path is unchanged.

Validation: **21 passed, 1 warning**; log SHA-256 `55be2ce1806d6eca0dbcecfe4f540396f663afb39cf2a24c52c739a2fb31d4bd`. Nineteen new deterministic cases use controlled clocks, joined executor threads, real SQLite, RuntimeSupervisor and TransferManager. Existing concurrent-stop/database-lock and runtime-deadline cases also pass. Four regressions failed before correction. Code Simplifier reuses one remaining-time browser callable for initial Stop and final readiness, without another lifecycle owner. Ruff lint/format and whitespace checks pass. Actual deployment timing remains in the live matrix.

Final contract integration also preserves the independent 10-second Files drain maximum when the caller's Stop budget is longer. Drain receives the smaller of that existing constant and remaining caller time; browser stop still shares the original caller deadline. Added 30-second caller cases first failed twice with two short-budget controls passing. The final affected selection passed **23 tests, 1 warning**, log SHA-256 `7360392244d2385aa5d1dbaea53e360f6120bcfc6d2283116b7e017b135dca6a`. Code Simplifier reuses `STOP_DRAIN_SECONDS`. The earlier in-progress whole-suite run was deliberately interrupted to include this correction; it is not a final acceptance result, and its source artifacts are superseded by the final checkpoint.

### Exact-target validation cost

Independent CC50/51 confirmed repeated whole-catalog resolution on Master and whole-map JSON decoding on Worker. Master now refreshes personal authority, resolves the exact profile through the existing assignment gate once under the catalog lock, and reads the exact run. Shared target checks retain fresh local process/descriptor or remote connection checks, full owner/host/name/directory identity, the run barrier and mutation ownership. There is no authorization cache. The existing automation-owner query has one shared helper.

Worker reads a durable context revision on every call and decodes the map again only when that revision changes; callers receive detached copies. Persistent insert/update triggers change the revision transactionally, covering other database instances, recovery, raw SQL and replacement. Existing Worker databases initialize the additive column/triggers in their existing migration transaction. The Worker table inventory and Master schema 8 remain unchanged. Run status, generation, directory and closed-run checks remain live.

A separate bounded integration reviewer found no blocker and independently checked minimal historical migration, recursive-trigger mode, raw UPDATE/REPLACE invalidation, unrelated writes and rollback after a later migration failure. Two explicit compatibility hooks record `ProfileFiles.revalidate` and `WorkerExecutionDatabase.run_context`; helper internals are not blanket-registered.

Validation after integration with cancellation and Stop fixes: **133 passed, 3 warnings**; log SHA-256 `c8b27baa31f1a0d0ed3783e1265567416fd43982b943365120fc021149110105`. Fifty-eight new cases cover counters, revocation before send, account/session/assignment/name changes, exact owners, liveness, independent writers, corruption, rollback, recovery, detached returns and pruning. The agent's bounded four-chunk before/after exercise preserves all 196,615 bytes, matching SHA-256 and all 14 Master checks. Catalog reloads fall from 70 to 14; 100 unchanged Worker checks decode once instead of 100 times. Local timing samples are not production throughput claims. Code Simplifier reuses target validation and mutation ownership, retaining one revision-bound parse cache. Ruff/format/whitespace and existing source compatibility checks pass.

### Streaming ingress and deployment contracts

Independent CC35/36 confirmed the supplied nginx template's complete request buffering and 90-second response silence timeout conflict with Files admission and remote preparation. The existing shared location now disables request buffering and sets a 960-second upstream read timeout: 30 seconds for metadata, 900 seconds for the admitted transfer and 30 seconds of margin. HTTP/1.1, WebSocket Upgrade, 90-second upstream send timeout, response streaming and unlimited archive imports remain. Files idle/total timers and the separate application keepalive remain authoritative. English/Vietnamese deployment docs explain these settings with official nginx references.

Validation: **5 passed, 2 warnings**; log SHA-256 `ec5ec13fe3ded88cafa39abb30eecf627fa0deec1b22818e47b6696fd6e15d04`. Config contracts use actual registered Files routes, the metadata-command timeout and application deadline constants; the pre-fix config failed 3 cases with 2 controls passing. Ruff/format/whitespace pass. Code Simplifier preserves the single shared location rather than duplicating proxy configuration. No nginx executable is available, so `nginx -t`, actual proxy body spooling and delayed-header traffic remain deployment gates.

CC37 remains PLAUSIBLE, narrowly as a selected-runtime installation/activation gap. The truthful offline Camoufox 0.5.9 receipt does not establish the shared contract's Camoufox 0.5.10b2 matrix. Exact package/Python selection and architecture-specific native executable evidence are explicitly required in the live handoff; historical receipts and the byte-identical shared contract remain unchanged.

### Single fresh gap sweep

The one fresh sweep reviewed the original scope and immutable corrected checkpoint `43a35c76558f7987566a746b30f0174c6bf57c48`, excluding all 56 already verified mechanisms. Its two new candidates were independently verified together as CC57/58, both CONFIRMED. Both concern review corrections rather than the immutable original implementation. No additional sweep or security angle was launched.

**CC57 — one prepared-upload cleanup owner.** A late Worker commit could claim a prepared operation while its separate cancellation cleanup was already closing it. Real prepared-command/O_TMPFILE verification observed two closers and premature quiescence. The commit now checks cancellation/deadline and cleanup ownership under the existing registry lock before claiming the task or entering its closing finally. Existing timeout/error codes, normal publication and failed-close retry remain. Five new cases first failed 4 times with one normal-commit control; the affected Worker/CC10 selection then passed **39 tests, 3 warnings**, log SHA-256 `800c116e55afd561abd14a3ec53c775a070d76fdcb6b60dadc684b9f60a740a2`. Actual descriptor reuse and live transport timing are not claimed.

**CC58 — bounded companion discovery during a stream.** Independent verification measured nine scans/1,809 entry visits for a four-chunk response in a 201-entry directory. Each Downloads context now retains at most one negative companion observation for one exact basename. It reuses that result only after fresh pinned-directory device/inode/size/mtime/ctime checks, and only if the original complete scan saw an unchanged before/after signature. Changes, positive matches and context closure discard the observation. Root pins, source versions, authority and cancellation still run; partial-name case handling and 255-byte names are preserved. This does not promise CAS against independent browser writes or unmeasured filesystem timestamp behavior.

Eight new companion cases first produced **3 failures and 5 passing controls**. The affected storage/HTTP selection passed **127 tests, 3 warnings**, log SHA-256 `8e6d77f44a7910c48abdcbb6122c099dbb4ae1d553181a1cc010def8a6874ba4`. Four-chunk delivery from 1- and 501-entry folders performs one preparation scan and no extra scans across all nine unchanged stream validations, preserving every byte. New mixed-case companion creation/removal/rename, restored mtime, mutation during discovery, name/context isolation, cancellation, changed source and replaced directory are covered. Code Simplifier reuses the existing stat comparison and cancellation/ownership checks, adding no new background owner or full-directory cache. Ruff/format/whitespace pass.
