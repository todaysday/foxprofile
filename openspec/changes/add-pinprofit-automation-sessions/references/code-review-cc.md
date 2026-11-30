# Automation sessions — xhigh review and fixes

Date: 2026-11-30. Branch: `codex/add-pinprofit-automation-sessions`.

## Frozen scope and independent verification

The reviewed range is `caccfb674760bc2de1169ca57751c5296f8e8bb8..cb6ff3b05768f338dd7b01f0800cde17be41c7a2`: 92 reviewed files and 9,422 changed lines. The generated schema-v7 snapshot was excluded from line review. The later fixes do not change these finding anchors.

Review effort was `code-review-cc -xhigh -fix`. Four shards and 18 independent angle/shard passes produced 37 raw findings, deduplicated into 24 mechanisms. Independent verification used three batches of eight, as requested: 23 confirmed and one refuted. A fresh functional gap sweep produced two further candidates; both were independently confirmed in a final batch. Final audit: **39 raw findings, 26 distinct candidates, 25 confirmed, zero plausible, one refuted**.

The main security angle completed normally. Automatic review rejected the broad additional gap sweep for possible cybersecurity risk. Under the user's explicit authorization, only that additional security portion was skipped; the narrower functional continuation completed. This limitation is not a claim that the omitted sweep passed.

The [ranked JSON report](code-review-cc.json) contains the 15 highest-priority surviving findings. The [complete audit](code-review-cc-audit.json) retains all 26 verdicts, original locations, resolutions and focused evidence. AP19 was refuted: remote starts already use the separate Worker-run executor. AP26 is a different, confirmed readiness-RPC starvation mechanism.

## Corrected behavior

- Admission cannot commit new work after shutdown retires its workers. Failed launch cleanup retains retry intent through SQLite errors. Attach and renew recheck the prior monotonic deadline after validation and writes, preventing late completion from extending expired authority.
- Cleanup has independent dispatch capacity, so four stalled readiness RPCs cannot block another session's Stop or expiry. Preparation workers do not impose an unbounded process-exit join. Shutdown attempts each independent phase, preserves the original error and reconciles exact terminal/save evidence after runtime cleanup.
- Bind observes shutdown and a finite deadline; an independent exact-owner supervisor timer covers an unresponsive driver or abort acknowledgement. A valid buffered binding may be recorded while stopping, permitting clean save without reviving the run.
- Personal launch authority is bound in the existing reservation transaction and checked at the production child-claim gate. Assignment, account and session revocation cancel losing unclaimed reservations. An already claimed run remains accounted for.
- Local automation records trusted clean-exit evidence before its first save attempt. Ordinary Stop, watcher and restart recovery can retry the exact dead owner against unchanged source data, creating or replaying the normal idempotent receipt. After browser effects were allowed, abnormal or unverifiable exits retain ownership; confirmed absence of browser effects may close as `not_started`. Deferred transfer cleanup resumes through ordinary maintenance, preserving active extraction and prepared journals.
- Owner EOF drains accepted responses under a bounded deadline while client EOF revokes immediately. Failed draining reports 1011. Cancellation during attach settles whether this route acquired ownership before cleanup; a rejected second client never disconnects the first.
- A protocol record is validated/encoded once per relay hop. Healthy remote frame validation uses one read snapshot, three SELECTs and no writer transaction per validation phase; both required phases remain. Live local owner checks avoid whole-process-table enumeration while preserving the dead-leader fallback.
- Cleanup backs off unchanged failures, resets on new evidence or explicit Stop, and avoids no-op writes on every tick. Terminal retention uses a partial expiry index and scheduled collection, while exact request-id expiry remains enforced at creation. Per-profile metadata uses the existing targeted status query.
- Placement requires fresh accepted automation readiness on the selected local/Worker host and rechecks executing-host artifacts. Unchanged executable measurement is shared across callers with bounded identity-based retention; all other acceptance/provenance metadata remains live.
- API authentication and malformed-body errors consistently expose contract codes. Linux-specific procfs socket fixtures skip before platform-specific operations. The separately deferred Files change is now explicitly recorded in the repository TODO.

Schema v8 adds local launch-authority and clean-exit evidence tables plus their indexes and the terminal-expiry index. Migration preserves all 27 v7 schema statements, adds five statements, and cancels only pre-v8 unclaimed local reservations whose initiating authority cannot be reconstructed. Claimed and remote ownership remains intact. Fresh creation, v7 migration, reopen, integrity and foreign-key checks agree with the canonical snapshot.

## Verification and publication

Focused results are recorded per finding in the audit. Overlapping selections are not added together. The first separately published fixes were verified from exact committed Git archives:

| Logical part | Published commit | Exact-source result |
| --- | --- | --- |
| API errors, targeted metadata and deferred Files backlog | `66e4e4f4b014d44ca9a479e8b20ece63c48cd8f5` | 39 passed, 36 deselected, 3 dependency warnings |
| Accepted local/Worker placement | `044692ab56411ed5e92733e521beba108d829b4d` | 57 passed, 1 deselected, 2 dependency warnings |
| Unchanged executable measurements | `e6c089146122354bedf176da5bd4144f0adbb573` | 19 passed, 1 dependency warning |

The definitive integrated run and refreshed source-artifact receipt are recorded below. Historical receipt `d275ec07c02d82185f5b5b98a4013cccdcd55117` remains evidence for that earlier source only.

The first full run passed 1742 cases and found five test-seam mismatches. Three synthetic compatibility mutations used a now-ambiguous admission-call string; the UI status double lacked the existing coordinator method; the relay test observed a writer guard replaced by read validation. These were corrected without another production change. The respective targeted selections passed 33, 10 and 21 cases, retaining or strengthening the original denial, privacy, responsiveness and revocation assertions. The final full run uses those corrected fixtures.

## Native acceptance and limits

Final deployment/native acceptance belongs to `DEPLOYMENT_AGENT`. Tasks 9.1/9.2 remain open, the committed runtime example has no accepted browser hashes, and no target runtime or production service was enabled. The English/Vietnamese [handoff](../../../../docs/AUTOMATION_ACCEPTANCE.md) extends existing case IDs with the verified bind, cancellation, deadline, stop/save, placement and recovery races. The matrix retains pending local/Worker checks on x86-64 and ARM64.

Offline evidence uses real temporary SQLite databases, bounded writer contention, synthetic accepted artifacts, actual installed Playwright channel behavior, controlled process doubles and fake transports/socketpairs. It does not establish native browser state persistence, confinement, non-Linux execution or deployed two-host timing. Pathname AF_UNIX fixtures that encounter EPERM remain blocked; no TCP substitute is introduced. Persistent database unavailability or unproved death/save completion retains conservative ownership and must be reported as incomplete cleanup.

The separate Files work, existing proxy-argument follow-up and live obligations remain in [openspec/TODO.md](../../../TODO.md). This OpenSpec change remains unarchived. No external account action or PR comment was performed.

Code Simplifier was applied before each logical commit. Compatibility metadata changes cover reviewed signatures, required admission/bind calls and schema v8; drift-rejection assertions are preserved. Publication uses GitHub noreply identities, matching local/remote trees and non-forced updates against the observed branch parent under the user's push authorization.


## Definitive integrated evidence

All **25 confirmed findings are fixed**. AP19 remains refuted and requires no change. The full run used the same source tree as published checkpoint [`f86560253e530335da29f1747c783424a7cd055f`](https://github.com/todaysday/foxprofile/commit/f86560253e530335da29f1747c783424a7cd055f), tree `5e485481ec6cf735e4a011caa84b8c32c366adc8`. No production change followed the first run; the five fixture/instrumentation corrections also pass in this definitive run.

| Check | Result |
| --- | --- |
| `python -m pytest -q -rs -m 'not browser' --maxfail=8` | 1747 passed, 67 skipped, 24 deselected, 11 warnings in 303.44s (0:05:03); log SHA-256 `29e976d36b2d0b09cc3c83b79cae78460da6fe76689fcaad80e89cd1bf573a02` |
| `ruff check src tests chrome_engine foxprofile_ext tools` | PASS |
| `ruff format --check src tests chrome_engine foxprofile_ext tools` | PASS; 280 files formatted |
| Compatibility gate and disposable drift rehearsal | PASS; 90 route/method entries, 98 hooks, 42 launch callsites; the full suite includes all rejected-drift controls |
| OpenSpec 1.16.0 strict change validation | PASS; one change, zero issues |
| `git diff --check` | PASS |
| Exact-source build and isolated installation | PASS; 248 runtime payload files byte-match in wheel, sdist and installed output |
| Final locked metadata/compatibility/distribution selection | 39 passed, 3 warnings in 44.31s; log SHA-256 `02923d9ab676c747db185aab0ca387e3b116941f5382918b94ea18c3314176e9` |

Artifacts were built from a fresh Git archive of `f86560253e530335da29f1747c783424a7cd055f` with `SOURCE_DATE_EPOCH=1796006536`. Python 3.12.14; setuptools 84.2.1, wheel 0.48.0, packaging 26.4.

| Artifact | SHA-256 |
| --- | --- |
| `foxprofile-2.4.1-py3-none-any.whl` | `406b6f8323bbb781678ccaf19cd7563c3fad903d636b5115ef93594e0c018d9f` |
| `foxprofile-2.4.1.tar.gz` | `7d54edb7057ba351ead63616793e2e5dfde7d5f631a90f234912be5032c2cf84` |

The [artifact receipt](../../../../deploy/automation/application-artifacts.json) and [live matrix](../../../../deploy/automation/acceptance-matrix.json) identify that exact input. The following evidence-only commit updates packaged compatibility metadata and is a distinct artifact input; the hashes above do not describe a rebuild of the later branch tip. Historical pre-review evidence is retained in the compatibility register.
