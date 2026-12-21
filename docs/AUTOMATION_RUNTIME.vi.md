# Artifact runtime cho automation

[English](AUTOMATION_RUNTIME.md).

Quy trình riêng cho deployment agent và evidence nằm trong
[live acceptance handoff](AUTOMATION_ACCEPTANCE.vi.md).

Automation yêu cầu protected Linux runtime trên x86-64 hoặc ARM64. Dùng Python
3.12 cho môi trường chung đầu tiên; package yêu cầu tối thiểu Python 3.11. Với
deployment systemd hiện có, tạo lại virtual environment theo requirements mới.
Repo không định nghĩa container image; lưu revision thực tế của image/môi trường
trong evidence deployment.

Ma trận source/package nằm trong
[package-pins.json](../deploy/automation/package-pins.json). Owner và client cùng
dùng Playwright **1.62.0** và embedded driver **1.62.0**, Camoucat **0.5.12**, Camoucore **0.8.3**,
Myuri **5.1.1** từ source commit đầy đủ đã ghi, Cursory **2.1.0**. Browser candidate
là **v159.0-beta.51**. Chưa có browser hash hoặc acceptance cho từng architecture;
phải đo bằng quy trình live riêng trước khi bật backend.

## Build và giữ artifact nguồn

Build Myuri từ immutable source commit, thư mục `python`, bằng toolchain trong
[myuri-build.json](../deploy/automation/myuri-build.json). Receipt ghi hai lần build
wheel có hash giống nhau và hash LICENSE/NOTICE; không chứng minh browser native
tương thích. Giữ wheel, rồi cài bằng `pip install --no-deps --force-reinstall
<wheel-file>` trong môi trường owner. Chỉ cài từ VCS chưa đủ để bật backend:
distribution đã cài phải có `direct_url.json` chứa SHA-256 của wheel build từ
source. Giữ receipt cạnh deployment manifest. Requirements chung vẫn pin source
commit để tránh chọn wheel PyPI không liên quan.

Giữ license/notice đi kèm mỗi dependency. FoxProfile và Camoufox Python wrapper:
MIT; Camoufox browser: MPL-2.0; Playwright: Apache-2.0; Myuri:
LGPL-3.0-or-later cùng LICENSE/NOTICE; Cursory có notice LGPLv3+/GPLv3+. Không ghi
toàn bộ runtime là MIT.

## Manifest automation đã được chấp nhận

Đặt `FOXPROFILE_AUTOMATION_MANIFEST` thành đường dẫn tuyệt đối tới JSON mà service
đọc được, thuộc root hoặc service account, group/others không được ghi. Đây là
gate bổ sung; giữ Worker runtime manifest và native evidence hiện có.
[File mẫu](../deploy/automation/runtime-manifest.example.json) có `runtimes` rỗng,
không thể bật automation.

Document gồm `format_version: 1`, `contract_version: 1`, `host_os: "linux"` và
`runtimes` có key `x86_64` và/hoặc `aarch64`. Mỗi entry đã kiểm chứng cần:

| Field | Giá trị bắt buộc |
| --- | --- |
| `status` | `ACCEPTED`, chỉ sau khi native procedure pass |
| `runtime` | Đúng chín field version công khai của contract v1 |
| `myuri_wheel_sha256` | SHA-256 wheel đã cài, build từ source đã pin |
| `native_evidence.status` | `PASS` |
| `native_evidence.architecture` | Architecture key của entry |
| `native_evidence.pins_sha256` | `canonical_digest({"runtime": runtime, "myuri_wheel_sha256": hash})` |
| `native_evidence.checks` | Tất cả check bên dưới bằng `true` |

Chín field runtime: `python_version`, `playwright_version`, `driver_version`,
`camoucat_version`, `browser_version`, `browser_sha256`, `myuri_version`,
`myuri_source_commit`, `cursory_version`. Tất cả là string. Python dùng patch
version đã cài; `browser_sha256` là hash executable Camoufox thực tế đã cấu hình;
`browser_version` đối chiếu `version.json` cạnh executable. Receipt build đã được
chấp nhận liên kết hash Myuri wheel với immutable source commit. Runtime công
khai không chứa endpoint, host address, credential, process hay private path.

Các native check bắt buộc: `persistent_context`, `native_pipe_bind`,
`private_registry`, `long_path_connect`, `symlink_rejection`,
`unrelated_uid_denied`, `other_run_denied`, `no_tcp_listener`, `stop_save`.
Đây là evidence, không phải công tắc cấu hình; không điền từ unit test offline.
Live acceptance thuộc [task 9](../openspec/changes/add-pinprofit-automation-sessions/tasks.md).

## Ranh giới owner

Cờ run đã được admission quản lý runner Camoufox: giữ profile identity, dùng
`humanize=False`, chuẩn bị tab/page control rồi bind đúng một persistent context
hiện có bằng `Browser.bind("FoxProfile automation")`, không truyền keyword
`host`, `port` hoặc keyword khác. Run thông thường giữ hành vi humanization cũ.

Child giữ `HOME=/tmp`, `TMPDIR=/tmp`, GeoIP leaf mapping hiện có và umask `0077`.
Registry ghi được nằm tại `/tmp/.cache/ms-playwright/b`. Host tạo `.cache` mode
`0700` trước mount GeoIP của bubblewrap. Chỉ trusted supervisor nhận pipe marker,
kiểm tra rồi ghi binding đúng run. Gateway kiểm tra lại private directory/socket
trước connect. Cleanup đã xác nhận chỉ xoá file/binding của run đó; process/save
chưa rõ kết quả vẫn giữ ownership.

## Readiness và lifecycle sau review

Placement automation dùng accepted-runtime readiness mới cùng engine readiness
thông thường. Worker reconnect xoá report cũ; Worker thực thi kiểm tra lại artifact
đã pin trước staging và launch. Run chưa rõ kết quả giữ owner ban đầu. Cache giới
hạn trong process tái sử dụng phép đo executable không đổi sau khi mở và kiểm tra
lại file identity; manifest, package, driver, browser version và nguồn gốc Myuri
vẫn được kiểm tra mỗi lần.

Binding theo dõi shutdown và startup deadline 30 giây. Timer độc lập của supervisor
xử lý driver bị kẹt, không xem forced termination là clean save. Owner EOF gửi hết
output đã nhận trong tối đa năm giây, vẫn kiểm tra authority; drain lỗi đóng với
code 1011. Client EOF thu hồi route ngay, không gửi tiếp command đang chờ.

Schema v8 ghi personal authority khởi tạo cho local run chưa claim và chứng cứ
clean exit chính xác để retry save automation local. Migration huỷ reservation
local chưa claim từ trước v8 khi không thể dựng lại authority; run đã claim và
remote giữ owner. Với run chưa lưu, retry xác minh clean-exit evidence khớp, cùng
owner đã chết và source data không đổi. Chỉ giải phóng ownership sau khi durable
save receipt bình thường tồn tại; receipt có sẵn được trả lại idempotently.
Liveness unknown hoặc exit abnormal sau khi browser effect được cho phép vẫn giữ
ownership. Nếu xác nhận chưa có browser effect, run có thể đóng với `not_started`.
Giữ backup application/catalog/profile/database cùng recovery point; không mở DB
v8 bằng code cũ.
