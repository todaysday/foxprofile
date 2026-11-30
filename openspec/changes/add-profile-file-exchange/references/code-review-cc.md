# Files xhigh review and fixes

## Scope and status

Review scope: `caccfb674760bc2de1169ca57751c5296f8e8bb8..fc135f97187223b98dfe07d06752461b30273973`, on branch `codex/openspec-multi-user-manual-browser-workflow`. The user requested `code-review-cc -xhigh -fix`, independent verification in batches, and commits/pushes for completed logical parts. Findings use an immutable copy of the original head while fixes proceed separately.

**In progress.** Remaining non-security finder angles, independent verdicts, the single fresh gap sweep and final corrected-source regression/artifacts are still required. The user's later instruction disables the security angle; its earlier completed observations are retained only as duplicate historical evidence of independently found correctness defects. No further security review is performed. Native/deployed acceptance remains assigned to the separate deployment agent, with task 5.4 and slice 9 open.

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
