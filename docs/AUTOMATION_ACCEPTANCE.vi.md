# Bàn giao live acceptance cho automation

Với branch tích hợp Files/automation, dùng [integration record](../openspec/changes/add-pinprofit-automation-sessions/references/files-integration.md) và Master schema **9**. Source, test và artifact bên dưới thuộc checkpoint automation trước tích hợp. Build lại revision tích hợp đã chọn và ghi hash artifact mới trước live acceptance.

[English](AUTOMATION_ACCEPTANCE.md).

**Công việc deployment agent vẫn PENDING.** Người dùng đã cho phép một agent
khác thực hiện live acceptance cuối cùng. Tài liệu này không deploy, không bật
runtime, không xác nhận browser test đã pass. Browser/target host checks là
**NOT RUN**. Trong workspace triển khai, `socket(AF_UNIX)` bị `EPERM`. Full offline
suite source đã sửa có 1747 test pass, 67 prerequisite skip và 24 real-browser case bị deselect.
Ba skip là native socket fixture bị chặn; chạy chúng trên target runtime, không
thay bằng TCP. Xem
[review evidence](../openspec/changes/add-pinprofit-automation-sessions/references/code-review-cc.md).

Dùng [acceptance matrix](../deploy/automation/acceptance-matrix.json),
[contract v1](../openspec/contracts/foxprofile-pinprofit-v1.md),
[tasks 9.1/9.2](../openspec/changes/add-pinprofit-automation-sessions/tasks.md) và
[hướng dẫn artifact/manifest](AUTOMATION_RUNTIME.vi.md). Chỉ dùng profile dùng
một lần, Master/Worker state cô lập và fixture origin kiểm soát được, với cookie,
localStorage, text và upload giả lập. Không publish Pinterest, sửa Google Sheets,
đăng nhập tài khoản, xử lý CAPTCHA hay tác động tài khoản bên ngoài.

## 1. Khóa candidate thực tế

Runtime-source checkpoint đã ghi là
`f86560253e530335da29f1747c783424a7cd055f`. Matrix và
[application artifact manifest](../deploy/automation/application-artifacts.json)
gắn wheel/sdist hash với đúng source tree đó. Commit chỉ bổ sung evidence sau này
thay đổi compatibility metadata trong package nên là artifact input khác; build
lại và ghi hash mới nếu chọn commit đó hoặc revision khác. Điền installed
deployment receipt và interpreter vào bản private trước khi kiểm thử. Master và
Worker dùng cùng source revision đã chọn, runtime pin tương thích. Ghi cả
revision/hash của client harness.

Repo không định nghĩa container image. Ghi interpreter service, wheel/native
artifact và systemd/configuration receipt thực tế. Chỉ ghi image digest nếu
deployment thực sự có image; không tự tạo revision hoặc thay commit bằng branch
có thể thay đổi.

Chạy từ checkout đã chọn bằng Python của service; lưu đường dẫn, account data và
receipt gốc trong evidence private:

```bash
git rev-parse HEAD
git status --porcelain
.venv/bin/python --version
.venv/bin/python -m pip freeze --all
.venv/bin/python -c 'import json; from foxprofile_ext.automation.runtime import installed_package_runtime; print(json.dumps(installed_package_runtime(), sort_keys=True))'
```

So wheel hash với `deploy/automation/package-pins.json`,
`package-verification.json`, `myuri-build.json`; giữ LICENSE/NOTICE. Hash riêng
executable Camoufox thực tế trên **x86_64** và **aarch64**, đọc `version.json`
cạnh executable. Kiểm tra `direct_url.json` của Myuri đã cài chỉ đúng wheel
build từ source đã giữ. Package metadata/browser version chưa chứng minh native
compatibility.

## 2. Offline gate trên candidate đã cài

Giữ `FOXPROFILE_RUN_NATIVE_X_TESTS` chưa đặt hoặc bằng `0`. Các lệnh sau không bật
real-browser suites:

```bash
.venv/bin/ruff check src tests chrome_engine foxprofile_ext
.venv/bin/ruff format --check src tests chrome_engine foxprofile_ext
.venv/bin/python tools/check_extension_compatibility.py
.venv/bin/python -m pytest -q tests/test_ext_automation_store.py tests/test_ext_automation_admission.py tests/test_ext_automation_gate.py tests/test_ext_automation_http.py tests/test_ext_automation_service.py tests/test_ext_automation_runtime.py tests/test_ext_automation_transport.py tests/test_ext_automation_worker_relay.py
.venv/bin/python -m pytest -q tests/test_ext_automation_authority.py tests/test_ext_automation_gateway_cancellation.py tests/test_ext_automation_lifecycle_review.py tests/test_ext_automation_measurements.py tests/test_ext_automation_placement.py tests/test_ext_runtime_lifecycle_review.py
.venv/bin/python -m pytest -q tests/test_ext_manual_service.py tests/test_ext_manual_http.py tests/test_ext_runtime_hooks.py tests/test_process.py tests/test_control.py tests/test_session.py tests/test_ext_packaging.py chrome_engine/tests/test_engine_unit.py
```

Ghi command, revision, interpreter, exit code, số pass/fail/skip và lý do case bị
chặn. Native case skip/blocked vẫn chưa được xác minh. Khi thiếu accepted
manifest, automation POST phải fail closed. Thiếu/sai service authority vẫn bị
từ chối; personal browser session không cấp quyền automation.

## 3. Native evidence trước khi bật session backend

Thực hiện hai giai đoạn. **Không sửa source gate, monkeypatch acceptance, tạo
PASS giả hoặc tạm tắt authentication.**

Theo authorization live acceptance hiện có của người dùng, deployment agent
chuẩn bị rồi chạy **owner harness** dùng một lần, độc lập session API. Harness dùng Python/package đã
chọn, private run mount thật, confinement builder thật, các helper
`prepare_owner_registry` và `bind_persistent_context`. Nó chỉ mở persistent
Camoufox profile tổng hợp của chính nó, `humanize=False`. Harness private chưa là
CLI được đóng gói trong repo; ghi source hash và invocation chính xác, không giả
định repo đã có executable test command. Không dùng fake process/socket function
của offline tests để tạo native evidence.

Chạy độc lập trên hai Linux architecture:

| Native check bắt buộc | Evidence cần ghi |
| --- | --- |
| `persistent_context` | Một context có sẵn; synthetic cookie/localStorage, fingerprint và saved identity OS ổn định, gồm OS khác Linux host |
| `native_pipe_bind` | Title positional bắt buộc; không truyền `host`/`port`; pathname socket từ đúng owner |
| `private_registry` | `HOME=/tmp`, `TMPDIR=/tmp`, umask `0077`, directory mode `0700`, registry ghi được, GeoIP leaf mapping chỉ đọc không đổi |
| `long_path_connect` | Host path sâu kết nối qua parent fd đã pin và alias `/proc/self/fd/...`; thiếu procfs/alias quá dài phải fail closed |
| `symlink_rejection` | Từ chối traversal, basename sai, non-socket, symlink và thay root/parent/socket trước khi target khác nhận traffic |
| `unrelated_uid_denied` | UID test khác không truy cập được pipe private |
| `other_run_denied` | Run cô lập khác không truy cập được pipe; dừng R1 không ảnh hưởng R2 |
| `no_tcp_listener` | Không có raw Playwright TCP/public Worker listener mới; xác định riêng PageController/fixture HTTP listener hiện có |
| `stop_save` | Xác nhận cleanup process chính xác và persistent save; mở lại profile vẫn giữ synthetic state |

Host service UID và root thuộc phía tin cậy; không tuyên bố cô lập khỏi chúng.
Nếu namespace/socket/procfs bị chặn, ghi lỗi thực tế và giữ architecture chưa
accepted. Không dùng abstract socket hoặc TCP thay thế.

Sau khi các check pass, agent có thể tạo accepted automation manifest cho
architecture **trong installation acceptance cô lập**, bằng runtime đã đo,
Myuri source-wheel hash và evidence digest theo `AUTOMATION_RUNTIME.vi.md`.
Overall deployment acceptance vẫn pending. Chạy `load_runtime_manifest()` thật
dưới service identity, không giả return value. Artifact/interpreter thay đổi làm
evidence cũ không còn hợp lệ và phải acceptance lại.

Giữ Worker native manifest/preflight riêng. Lệnh hiện có
`python tools/worker_preflight.py --measure-pins OUTPUT` tạo `MEASURED_ONLY`, không
PASS. Chỉ dùng generate/verify flow đã mô tả với baseline native evidence thật.
Evidence automation là phần bổ sung.

## 4. Tích hợp Master/Worker có authentication

Dùng bốn session route và WSS route bình thường trong contract v1. Harness đọc
credential từ nguồn private hiện có và đặt `Authorization: Bearer ...` header
trong bộ nhớ process. Không để token/grant trong browser argv, shell command
argument, query string, payload capture hoặc log. Personal/Worker credential
không thay service auth. Chỉ lưu opaque session/run ID và exact Worker owner tuple
trong evidence private; report công khai giữ kết quả/hash, bỏ endpoint/path/host.

Chạy matrix với local và remote ownership trên **cả hai owner architecture**.
Remote trial cần Master/Worker host riêng, state cô lập. Có thể đổi vai trò sau
cleanup đầy đủ; không bắt buộc bốn host thường trực. Xác minh một browser/context,
một client được admission, placement thật và one-use relay grant gắn generation.
Từ chối client thứ hai không được đóng kết nối đầu tiên.

Client harness tương thích PinProfit dùng `firefox.connect`, đúng một borrowed
context và page mới bên trong context đó. Gọi Camoufox Myuri adapter một lần với
saved `identity_os`, `mistake_multiplier=0`; attach lỗi phải kết thúc session.
Kiểm tra text/contenteditable/Unicode trên fixture, không tuyên bố physical key
event cho Unicode fallback. Kiểm tra `set_input_files` remote bằng byte/hash nhận
ở fixture. Chỉ đóng page do client tạo, detach bằng `browser.close()` của remote
Browser đã connect rồi release
session. Không đóng borrowed context hoặc tạo Browser/context khác.

Matrix còn yêu cầu Text/NUL fragmentation/coalescing, đúng thứ tự, queue giới hạn,
backpressure, từ chối rõ ràng message lớn hơn 16 MiB, binary/malformed record
không log payload. Kiểm tra idempotency/race, mọi shared gate, assigned-user Stop
được phép, DELETE cũ, attach deadline 60 giây, renew mỗi 10 giây và expiry 30 giây.
Expiry thu hồi input, không chứng minh process chết hay giới hạn thời gian snapshot.

Trên run dùng một lần, gây WSS/pipe/Worker control loss, generation change, Master
restart, mất/chậm save acknowledgment và save failure. Xác minh route cũ mất quyền,
ownership chưa rõ vẫn giữ capacity, không browser mới adopt session cũ, cleanup/save
chỉ giải phóng đúng run. Sau cleanup kiểm tra lại manual/noVNC, cookie/fingerprint
helper, PageController, REST/MCP status và Chrome/Camoufox bình thường.

## 5. Recovery, rollback và báo cáo

Dùng quy trình backup profile/catalog/extension DB hiện có trước test. Giữ
canonical data, Worker snapshot/receipt và run/lease state tại cùng recovery point.
Drain công việc mới trước rollback. Không xoá lease, clear busy, ép run mới hoặc
restore profile khi process/save ownership chưa rõ. Dùng recovery path hiện có để
xác minh exact owner tuple.

Sau clean stop/save đã xác nhận, nếu cần rollback thì restore application,
environment artifact và data/schema backup phù hợp. Không chạy application cũ trên
schema v9 hoặc dùng backup không liên quan. Dùng artifact đã giữ, không download
mới trong recovery.

Trả matrix private đã điền, candidate/application/environment hash, harness
receipt, runtime manifest đo trên từng architecture và report đã lọc
PASS/FAIL/BLOCKED/NOT_RUN. Kèm latency/memory, stop/save outcome. Chỉ hoàn tất
overall acceptance khi mọi required local/remote case pass trên hai architecture;
nếu chưa, ghi blocker chính xác và giữ ownership bị ảnh hưởng. Acceptance runtime
không cho phép tác động Pinterest hoặc rollout production ngoài scope hiện có.

## 6. Kiểm tra regression sau review trên live fixture

Các phần mở rộng matrix hiện có vẫn **NOT RUN**. Chạy case phù hợp với local và
Worker owner trên hai architecture; personal authority và local save chỉ áp dụng
local ownership. Khoá source đã sửa rồi build và ghi artifact theo mục 1; receipt
cũ chỉ xác định checkpoint ban đầu của nó. Barrier/fault
của harness private phải giữ product code đã chọn, ownership check thật và
accepted manifest. Ghi thứ tự state, timing, cleanup chính xác, receipt/revision count.

| Case hiện có | Quan sát bổ sung bắt buộc |
| --- | --- |
| OWN-02, API-07 | Gây kẹt native bind response và abort acknowledgement riêng. Bind deadline/shutdown event cùng supervisor fallback độc lập phải ngừng chờ; readiness muộn không revive run. Giữ run khác hoạt động làm control. |
| API-07, OWN-09, REC-03 | Stop sau bind thành công nhưng trước khi supervisor đọc binding/readiness marker. Proof buffered đúng owner phải cho phép một clean save, không trả run về ready/running. Mở lại synthetic state. |
| REC-01, REC-02, REC-03 | Làm local save đầu tiên lỗi sau durable clean-exit evidence, retry bằng Stop/maintenance và sau Master restart. Yêu cầu một receipt/revision. Source thay đổi trước retry hoặc thiếu clean proof phải giữ ownership. |
| Multi-user A03/A13/A14/A16/A25 hiện có | Revoke assignment/session/account sau authorization cuối và trước exact local claim. Claim thua không được tạo browser effect; claim đã commit trước vẫn có owner và Stop được. Regrant không revive reservation đã huỷ. |
| REC-01/REC-02 và Worker DW-11/DW-12 | Recover orphan extraction khi lease khác còn sống, sau đó chạy maintenance khi còn và không còn lease. Pause return transfer giữa extraction và prepared intent: data phải còn. Giữ prepared data/backup; mỗi job xoá tối đa tám orphan directory. |
| IO-01/IO-02/IO-03, OWN-07 | Đếm riêng kiểm tra PID generation/UID/namespace và quét toàn bộ process table. Live validation không full scan; dead-leader fallback giữ hành vi bảo thủ. Reference cũ không ảnh hưởng replacement run. |
| Transport và lease case | Kiểm tra output cuối của owner khi backpressure, code 1011 khi drain lỗi/hết hạn, revoke ngay khi client disconnect, cancellation trong attach không revoke client khác. Delay attach/renew qua monotonic deadline cũ: không được gia hạn authority. |
| Placement và recovery case | Cho Worker ordinary-ready nhiều RAM hơn Worker automation-accepted: chỉ Worker sau được nhận automation. Chặn mọi readiness worker trong khi lease khác hết hạn: cleanup vẫn chạy. Shutdown khi SQLite contention tạm thời, xác minh terminal reconciliation chính xác sau runtime cleanup thành công. |

[Review report](../openspec/changes/add-pinprofit-automation-sessions/references/code-review-cc.md)
và regression test runtime lifecycle, service lifecycle, transport, measurement
chỉ rõ offline barrier; chúng không chứng minh native acceptance. DB liên tục
không truy cập được hoặc process/save chưa chứng minh hoàn tất vẫn là cleanup
chưa giải quyết; shutdown trả lỗi không phải thành công.
