# Changelog

Định dạng theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/); phiên bản theo [Semantic Versioning](https://semver.org/lang/vi/).

## [Unreleased]

- Protected Camoucat profiles request Widevine and OpenH264 during the browser’s background startup check. / Hồ sơ Camoucat được bảo vệ yêu cầu Widevine và OpenH264 khi trình duyệt kiểm tra trong nền lúc khởi động.

- noVNC stays open through temporary status check failures. After a dropped connection, the panel retries up to three times with a default delay of 5 seconds. / noVNC vẫn mở khi kiểm tra trạng thái tạm thời thất bại. Mặc định, bảng điều khiển thử kết nối lại tối đa ba lần, mỗi lần cách nhau 5 giây.

- Personal Camoufox Viewer supports double, middle and right clicks. Scrolling keeps the remote pointer in place. / Viewer Camoufox cá nhân hỗ trợ nhấp đúp, nhấp chuột giữa và chuột phải. Khi cuộn, con trỏ từ xa giữ nguyên vị trí.

- Viewer captures WebP at quality 90 directly in the browser. Standard PNG screenshots remain available. / Viewer chụp WebP trực tiếp trong trình duyệt ở mức chất lượng 90. API vẫn hỗ trợ ảnh PNG.

- Camoufox Viewer returns the updated image with scrollbar actions and retries slow frames without repeating input. / Viewer Camoufox trả về ảnh sau khi cuộn và thử tải lại ảnh chậm mà không lặp thao tác.

- Profile settings can reverse vertical wheel and trackpad input in Viewer. / Cài đặt profile cho phép đảo chiều cuộn dọc bằng chuột và bàn di chuột trong Viewer.

- The Viewer adds a native page scrollbar and keeps the Myuri pointer across actions and tab switches. / Viewer có thanh cuộn trang và giữ vị trí con trỏ Myuri khi thao tác và chuyển tab.

- Close individual Viewer tabs with × while keeping the last tab open. / Đóng từng tab trong Viewer bằng nút × và giữ lại tab cuối cùng.

- In the personal Camoufox Viewer, a ring marks the target while a click is pending. For longer clicks the arrow shows the last mouse position sampled once per second when Myuri exposes it. A check or cross marks the command result. / Trong Viewer Camoufox của chế độ cá nhân, vòng tròn đánh dấu vị trí nhấp trong lúc chờ. Nếu thao tác kéo dài, mũi tên hiển thị vị trí chuột do Myuri cung cấp mỗi giây. Dấu tích hoặc dấu nhân cho biết kết quả lệnh.

- Camoufox Auto now selects a concrete resolution at creation. The protected catalog and imported archives use the saved screen size for existing Auto profiles. Chrome retains its own resolution policy.

### Changed / Thay đổi
- Added a two-way text clipboard sidebar for noVNC. / Thêm thanh bên trao đổi văn bản hai chiều qua bộ nhớ tạm trong noVNC.
- Camoufox profiles now have a uBlock Origin switch. It defaults to off for new profiles and changes apply at the next launch. / Profile Camoufox có công tắc uBlock Origin, mặc định tắt cho profile mới. Thay đổi áp dụng từ lần mở trình duyệt tiếp theo.
- The Viewer marks each click with a ring while waiting, then a check or cross when the command succeeds or fails. / Viewer đánh dấu từng cú nhấp bằng vòng tròn khi chờ, sau đó hiện dấu tích hoặc dấu nhân khi lệnh thành công hoặc thất bại.
- New Camoufox profiles use screen width to select a size. Small is the default on all operating systems (up to 1440 px), Medium covers 1441–1920 px and Large starts at 1921 px. Each profile keeps its exact resolution until edited. / Profile Camoufox mới chọn kích thước theo chiều rộng màn hình. Nhỏ là mặc định trên mọi hệ điều hành (tối đa 1440 px), Vừa từ 1441 đến 1920 px và Lớn từ 1921 px. Profile giữ nguyên độ phân giải cho đến khi chỉnh sửa.
- The ordinary Viewer now supports direct typing, paste, keyboard navigation, wheel scrolling and drag on release, with screenshot-scaled coordinates. / Viewer thông thường hiện hỗ trợ gõ trực tiếp, dán, điều hướng bàn phím, cuộn bánh xe và kéo-thả khi nhả chuột, với tọa độ được scale theo ảnh chụp.
- Raised the Python minimum to 3.11 (initial automation runtime 3.12) and pinned Playwright/driver 1.62.0, Camoufox 0.5.10b2, source-built Myuri 5.1.0 and Cursory 2.1.0. / Nâng Python tối thiểu lên 3.11 (runtime automation ban đầu 3.12), khóa Playwright/driver 1.62.0, Camoufox 0.5.10b2, Myuri 5.1.0 build từ source và Cursory 2.1.0.
- Clarified fork provenance, added features, installation and protected-mode setup in both READMEs. / Làm rõ nguồn gốc fork, tính năng bổ sung, cách cài đặt và cấu hình chế độ được bảo vệ trong cả hai README.

### Fixed / Sửa

- Protected Stop preserves concurrent completed state, and unrelated nondumpable host processes no longer block cleanup when their current PID namespace is positively established. / Stop trong protected mode giữ trạng thái hoàn tất đồng thời; process host không cho dump nhưng được xác minh thuộc PID namespace hiện tại không còn chặn cleanup.
- Corrected Windows profile export, shared-catalog lock contention and matched backup restore while retaining file identity checks and preserving concurrent destination contents. / Sửa export profile, tranh chấp lock catalog dùng chung và restore backup đồng bộ trên Windows; giữ kiểm tra identity của file và nội dung destination được tạo đồng thời.
- Selector text input clears the field separately and always uses sequential typing; ordinary Camoufox Beta Viewer, REST and MCP input retain Myuri's default key timing and existing interfaces. / Input văn bản theo selector xóa ô riêng rồi luôn gõ tuần tự; input từ Viewer, REST và MCP trên Camoufox Beta thông thường giữ timing phím mặc định của Myuri và interface hiện có.
- Automation HTTP errors consistently expose the contract code for invalid Bearer credentials and malformed JSON; single-profile metadata reads no longer reload every active profile. / Lỗi HTTP automation trả mã theo contract cho Bearer không hợp lệ và JSON lỗi; đọc metadata một profile không còn tải lại mọi profile đang hoạt động.
- Automation placement requires fresh accepted runtime readiness on the selected host and rechecks it before Worker staging and launch; ordinary browser placement keeps its existing rules. / Placement automation yêu cầu runtime được chấp nhận và readiness mới trên host đã chọn, kiểm tra lại trước staging và launch trên Worker; placement browser thông thường giữ quy tắc hiện có.
- Reuse executable hashes only while the checked file identity remains unchanged; each automation admission and preparation still rereads acceptance and package provenance. / Chỉ tái sử dụng hash executable khi identity của file đã kiểm tra không đổi; mỗi lần admission và preparation automation vẫn đọc lại acceptance và nguồn gốc package.
- Preserve exact automation ownership across delayed attach/renew, cancelled attachment, stopping bind, startup stalls and shutdown failures; retry clean local saves and deferred transfer cleanup from durable evidence. / Giữ automation ownership chính xác khi attach/renew chậm, attach bị huỷ, bind trong lúc stopping, startup bị kẹt và shutdown lỗi; retry clean local save và cleanup transfer trì hoãn từ durable evidence.
- Drain accepted owner output on EOF, reserve independent cleanup workers, and reduce repeated protocol parsing, database writes and process scans. Schema v8 preserves local launch authority and clean-exit proof. / Gửi hết owner output đã nhận khi EOF, dành worker cleanup độc lập và giảm parse protocol, ghi DB, quét process lặp lại. Schema v8 giữ local launch authority và clean-exit proof.
- Corrected distributed Worker reconnect and stop ownership, watchdog recovery, bounded profile transfer and crash-safe saving; local completed sessions now retain exact revision receipts. / Sửa quyền sở hữu run khi Worker kết nối lại hoặc dừng, phục hồi watchdog, giới hạn truyền profile và lưu an toàn khi crash; session local hoàn tất giữ receipt đúng revision.
- Kept catalog operations responsive during profile staging, allowed independent bulk stops in parallel, and bounded retained Worker state. / Giữ thao tác catalog phản hồi khi staging profile, cho phép dừng hàng loạt các run độc lập song song và giới hạn trạng thái Worker được giữ lại.
- Corrected Worker state translations, missing-memory labels and two-line status layout on desktop and web; metadata editing and stale Stop callbacks preserve their intended actions. / Sửa bản dịch trạng thái Worker, nhãn RAM chưa có dữ liệu và bố cục trạng thái hai dòng trên desktop và web; chỉnh metadata và callback Stop cũ giữ đúng hành động.
- Returning from noVNC updates the connection status after successful cleanup and preserves connection and close errors. / Khi trở lại từ noVNC, trạng thái kết nối được cập nhật sau cleanup thành công và lỗi kết nối hoặc đóng vẫn được giữ lại.
- Protected browser controls use the existing authenticated core control header. / Điều khiển browser được bảo vệ dùng header xác thực hiện có của core.
- Protected Linux runtime exposes the system shell, keeps generated fontconfig in a private writable cache and mounts only the prepared GeoIP leaf read-only; deployment explicitly preloads the pinned fingerprint model. / Protected runtime Linux cung cấp system shell, giữ fontconfig sinh ra trong cache ghi được riêng và chỉ mount GeoIP leaf đã chuẩn bị ở chế độ chỉ đọc; deployment preload model fingerprint đã khóa.
- Corrected protected launch readiness, cancellation and cleanup, archive validation and streaming, desktop state refresh and bulk deletion, MCP profile defaults, Windows catalog-lock waiting and acceptance-session cleanup. / Sửa readiness, cancellation và cleanup khi launch được bảo vệ, validation và streaming archive, refresh trạng thái và xóa hàng loạt trên desktop, mặc định profile MCP, chờ catalog lock trên Windows và cleanup session kiểm thử.

### Added / Thêm
- Added a shared Files panel for active profile Downloads in the protected Viewer, with manual refresh, upload, attachment download and confirmed delete. / Thêm panel Files dùng chung cho thư mục Downloads của profile đang chạy trong Viewer protected mode, có làm mới thủ công, tải lên, tải xuống dạng attachment và xác nhận trước khi xoá.

- PinProfit contract-v1 automation sessions: service Bearer API, atomic profile/capacity reservation, one persistent-context WSS attachment, exact-run lease/cleanup/save and a generation-bound outbound Worker relay. Shared admission blocks competing control and mutations while preserving read-only access and authorized Stop. / Session automation PinProfit contract v1: service Bearer API, giữ profile/capacity nguyên tử, một kết nối WSS vào persistent context, lease/cleanup/save đúng run và outbound Worker relay gắn với generation. Admission dùng chung chặn điều khiển và thay đổi cạnh tranh, vẫn cho phép đọc và Dừng có quyền.
- Optional Ubuntu 24.04 browser Workers: authenticated outbound connections, automatic memory-aware placement, global profile exclusivity, revisioned full-data return, exact-run remote controls and private noVNC relay. Unknown process death and failed saving retain their reservations. / Worker browser Ubuntu 24.04 tùy chọn: kết nối outbound có xác thực, tự chọn host theo RAM, khóa profile toàn cục, trả toàn bộ dữ liệu theo revision, điều khiển đúng run và relay noVNC riêng. Chưa xác minh tiến trình chết hoặc lưu thất bại thì vẫn giữ reservation.
- Optional protected multi-user mode: personal accounts and revocable sessions, stable local profile identities and assignments, managed transfers, shared durable capacity admission and confined process lifecycle. / Chế độ multi-user tùy chọn với tài khoản cá nhân, session có thể thu hồi, profile ID và assignment ổn định, managed transfer, capacity admission dùng chung và process lifecycle được cách ly.
- Temporary noVNC in the existing Viewer for supported Linux Camoufox virtual runs; Back preserves the browser and restores ordinary controls. One manual session per installation, no agent messages or Pause/Resume. / noVNC tạm thời trong Viewer hiện tại cho Camoufox virtual run trên Linux; Quay lại giữ browser và khôi phục điều khiển thường. Mỗi installation một manual session, không gửi thông điệp agent hay thêm Pause/Resume.
- Protected web/Flet entry and administrator controls, local noVNC assets, compatibility gates, packaging checks, disposable acceptance fixtures and offline backup/migration/restore tooling with deployment templates. / Thêm đăng nhập và công cụ admin cho web/Flet, noVNC asset nội bộ, compatibility gate, kiểm tra package, acceptance fixture dùng một lần và công cụ backup/migration/restore offline cùng template triển khai.

### Validation status / Trạng thái kiểm thử
- Reviewed automation source `f865602`: all 25 confirmed findings fixed; 1747 offline tests passed, 67 prerequisite skips and 24 real-browser cases deselected. Exact-source artifacts verified; native acceptance remains pending. / Source automation `f865602` sau review: đã sửa 25 finding được xác nhận; 1747 offline test pass, 67 prerequisite skip và 24 real-browser case bị deselect. Đã xác minh artifact đúng source; native acceptance vẫn pending.
- Automation source `d275ec0`: 1570 offline tests passed, 67 prerequisite cases skipped and 24 real-browser cases deselected. Exact-source wheel/sdist and isolated installation verified; live acceptance remains pending. / Automation source `d275ec0`: 1570 offline test pass, 67 case thiếu prerequisite được skip và 24 real-browser case bị deselect. Đã xác minh wheel/sdist đúng source và cài đặt isolated; live acceptance vẫn pending.
- Automation native and two-host acceptance belongs to a separate deployment agent; the committed example has no accepted browser hashes and cannot enable automation. The runtime guide and acceptance matrix retain pending evidence for both Linux architectures. / Live acceptance automation native và hai host thuộc agent triển khai riêng; mẫu đã commit chưa có browser hash được chấp nhận nên không bật được automation. Hướng dẫn runtime và acceptance matrix giữ chứng cứ pending cho cả hai kiến trúc Linux.
- Runtime checkpoint `a37cd81`: 1113 tests passed with native fixtures, 24 actual Chromium-engine cases deselected; bounded fork authorization/noVNC checks ran on x86 and ARM, with last-slot admission verified on ARM; full live acceptance remains open. / Runtime checkpoint `a37cd81`: 1113 kiểm thử đạt với native fixture, 24 ca Chromium thực tế không được chọn; đã chạy kiểm tra authorization/noVNC của fork trong phạm vi giới hạn trên x86 và ARM, xác minh admission cho slot cuối trên ARM; toàn bộ live acceptance vẫn chưa hoàn tất.
- Subsequent fork review source `2e42a93`: 1110 offline tests passed with native X and isolated Chromium, 24 actual-engine cases deselected; live acceptance remains open. / Source `2e42a93` sau review fork: 1110 kiểm thử offline đạt với native X và Chromium isolated, 24 case engine thực bị deselect; live acceptance vẫn chưa hoàn tất.
- Exact d20bf66 passed the native-enabled full offline suite (1049 passed, 24 deselected, zero skips/failures); distributions and all 92 retained dependency wheels passed isolated/offline installation checks. Independent UI review is closed and a separate deployment agent has verified and accepted the offline handoff. At that historical checkpoint, real browser/host acceptance was NOT RUN; later bounded results are recorded above and full live acceptance remains open. Slice 09 belongs to a separate deployment agent; this change is not archived. / d20bf66 đã đạt full offline suite có native fixture (1049 passed, 24 deselected, không skip/fail); distribution và 92 dependency wheel lưu giữ đã qua kiểm tra cài đặt isolated/offline. UI review độc lập đã đóng; agent triển khai riêng đã xác minh và nhận handoff offline. Tại checkpoint lịch sử đó, live acceptance và đo tài nguyên trên ARM64/x86-64 chưa chạy; kết quả giới hạn mới hơn được ghi ở trên; agent triển khai riêng phụ trách slice 09, chưa archive change.
## [2.6.0] - 2026-12-14

### Sửa
- Chrome engine: gỡ được danh sách `--disable-features` của Playwright 1.53 trở lên. Playwright đổi cách khai báo danh sách (thành hàm, rồi nằm trong `coreBundle.js`) nên bộ đọc cũ trả về rỗng và cờ này lọt qua: fingerprint.com gọi trình duyệt là "bad bot (chromium_automation)" ở mọi lượt chạy, và tắt lưu trữ phân vùng bên thứ ba, nâng cấp HTTPS. Bộ đọc nay hiểu các dạng đã biết; đọc không được thì engine ghi đè bằng `--disable-features=` rỗng và báo cảnh báo thay vì âm thầm để lọt. Test đọc thẳng driver Playwright đang cài (không cần browser) nên lần sau Playwright đổi định dạng là CI đỏ. Ghim `playwright>=1.53,<1.63` trong `requirements.txt`.
- Chrome engine, headless trên macOS: bỏ `--use-angle` rỗng của Playwright (làm tắt GPU: không WebGL/WebGPU, canvas vẽ bằng phần mềm, probe báo `webgl_unavailable`) và `--enable-use-zoom-for-dsf=false`; dùng `--use-angle=metal`. Canvas của cùng một profile nay giống nhau giữa chạy có cửa sổ và headless; fingerprint.com không còn báo máy ảo ở headless.
- Chrome engine, locale qua proxy: IP của quốc gia có một ngôn ngữ chiếm ít nhất nửa dân số lấy ngôn ngữ đó ở lần chọn đầu (IP Mỹ → `en-US`, trước đây khoảng 1/11 lần ra `es-US`), cả Camoufox lẫn Chrome. Vẫn chọn một lần theo quốc gia rồi giữ; profile đã có `geo_locale.json` giữ nguyên.

### Thay đổi
- Chrome engine, persona macOS: có màn hình Retina riêng (kích thước kiểu MacBook, thanh menu, DPR 2) lưu trong `chrome_persona.json`; persona cũ chưa có các trường này nhận màn hình suy ra từ seed của nó. Headless khai đúng màn hình đó, kèm vùng làm việc (`availHeight` không còn bằng `height`; persona Windows trừ taskbar 40px); có cửa sổ thì ép DPR 2 (kích thước vẫn là của màn hình thật, vì fork bỏ qua `--screen-info` khi có cửa sổ).
- Chrome engine, proxy bridge loopback chỉ phục vụ kết nối từ tiến trình chạy engine và tiến trình con của nó (trình duyệt), nhận ra qua cổng nguồn của socket bằng `psutil`; chương trình khác trên máy không mượn được proxy của profile đang mở nữa. Không nhận ra được chính mình lúc khởi động thì bỏ kiểm tra và cảnh báo; `ChromeEngine(restrict_bridge=False)` để tắt. Thêm phụ thuộc `psutil>=5.9`.
- `probe.check()` báo thêm ở mức cảnh báo: `measureText` ≈ 0, WebGPU lộ GPU thật, giọng đọc của máy chủ, font lõi thiếu hoặc của hệ điều hành khác, Widevine, `availHeight` bằng `height`; và lỗi `device_pixel_ratio` khi lệch persona. `python -m chrome_engine probe` in riêng "known limit" và chỉ thoát mã 1 khi có lỗi.

### Tài liệu
- `chrome_engine/README.md`, `README.md`, `README.vi.md`: cập nhật Giới hạn đã biết theo kết quả rà soát 11/12/2026 (headless không còn "0 issue" như cũ, `measureText`, WebGPU, giọng đọc, Visitor ID trùng khi chung IP → mỗi profile một proxy, trên Mac chỉ dùng persona macOS) và bảng kết quả đo trước/sau.

### Phụ thuộc
- Ghim `camoufox[geoip]>=0.5.9,<0.5.11`. Bản 0.5.11 (chỉ cài được trên Python 3.11 trở lên) chuyển thành lớp vỏ của gói mới `camoucore`, đổi cấu trúc module nên FoxProfile không chạy được (`No module named 'camoufox.virtdisplay'`), và bật mặc định telemetry gửi thống kê anti-bot kèm tên miền nhà cung cấp proxy về server của Camoufox.

## [2.5.0] - 2026-11-25

### Thêm
- App desktop và web panel có thêm link "Buy me a coffee" ở cuối thanh bên cùng dòng phiên bản, bản quyền và giấy phép (bấm vào mở trang GitHub). Đây chỉ là link, không tải gì từ mạng cho tới khi người dùng bấm. Khi khởi động, server mode và app desktop in thêm một dòng link ủng hộ.

## [2.4.1] - 2026-11-18

### Sửa
- CI: kiểm tra timezone của Chrome engine không còn báo sai khi hệ điều hành dùng tz database mới (Linux gần đây đã bỏ các tên cũ như `Asia/Saigon`, `Asia/Calcutta`, `Europe/Kiev`). Các tên cũ được quy về tên chuẩn trước khi so sánh, không còn phụ thuộc hệ thống còn giữ tên cũ hay không.

### Phụ thuộc
- Nâng `camoufox` lên `>=0.5.9`, `tzdata` lên `>=2026.6`; `flet` lên `>=1.1.2` (đã chạy thử app desktop với bản mới). Dev: `pytest` `>=9.2.0`, `ruff` `>=0.17.4`.

## [2.4.0] - 2026-10-30

### Thay đổi
- Engine Chrome không còn là thử nghiệm: bỏ nhãn "experimental"/"thử nghiệm" trong app, web panel, API và MCP. README có mục "Giới hạn đã biết" (font lấy từ máy, kích thước màn hình thật khi chạy có cửa sổ, không có Widevine, ghim bản 148, WebRTC khi có proxy).
- Locale tự động được chọn một lần cho mỗi quốc gia rồi giữ cố định theo profile (file `geo_locale.json` trong thư mục profile), trên cả Camoufox và Chrome. Trước đây locale bị chọn lại ngẫu nhiên ở mỗi lần mở, nên cùng một tài khoản có thể hôm nay là `en-US`, hôm sau là `es-US`. Locale này đi kèm khi xuất profile và bị xoá khi tạo fingerprint mới.
- Kiểm tra IP không còn cảnh báo "locale ngẫu nhiên"; khi kiểm tra theo profile (`/profiles/{name}/ip-check`, MCP `check_profile_ip`) kết quả hiện locale mà profile đang giữ.
- Ngôn ngữ giao diện mặc định của app desktop và web panel là English; đặt `FOXPROFILE_LANG=vi` (hoặc bấm "Tiếng Việt" trong app) để dùng tiếng Việt.

### Sửa
- App desktop: nút "Launch" không còn bị gãy chữ thành hai dòng khi dùng giao diện English.
- Proxy dạng `host:port:user:pass` có `@` hoặc `:` trong mật khẩu không còn bị bỏ qua (trước đây profile mở mà không qua proxy). Chấp nhận proxy IPv6 dạng `[2001:db8::1]`; host proxy tối đa 253 ký tự.
- Tên profile không phân biệt hoa thường: "Demo" và "demo" không còn tạo được hai profile dùng chung một thư mục dữ liệu trên Windows/macOS. Đổi tên chỉ khác hoa thường vẫn giữ nguyên dữ liệu; tên chứa ký tự điều khiển bị từ chối.
- Đổi tên profile sang tên có thư mục dữ liệu sót lại trả về lỗi 409 thay vì làm hỏng danh sách profile. `profiles.json` được ghi nguyên tử, và các thao tác đồng thời (API, MCP, app) không còn ghi đè lẫn nhau, gây lỗi 500 hay xoá nhầm thư mục của profile vừa tạo lại.
- Proxy không vào được mạng báo lỗi dễ hiểu ("no internet connection through proxy host:port") thay vì chuỗi lỗi nội bộ; chi tiết vẫn có trong log.
- MCP `update_profile(proxy="")` xoá được proxy.
- Điều khiển trang từ chối cả scheme bị mã hoá phần trăm (`%66ile:`) và URL hỏng như `[::1`.
- Web panel: xác nhận "New fingerprint" không còn đóng luôn hộp thoại cookie; Esc đóng màn hình xem trực tiếp và đúng hộp thoại trên cùng; hiện lỗi kèm nút Thử lại khi không kết nối được server thay vì trang trắng; nút Lưu và các thao tác cookie bị khoá khi đang chạy; lỗi 422 hiển thị dễ đọc.
- App desktop: hỏi xác nhận trước khi tạo fingerprint mới; ô chọn ở tiêu đề bảng không còn bỏ chọn các profile ở trang khác; rail hiện số profile và số trình duyệt đang chạy; hộp thoại xoá nói rõ cookie và dữ liệu sẽ mất vĩnh viễn.

## [2.3.1] - 2026-10-09

### Sửa
- Web panel: bảng profile không còn tràn mất cột thao tác (Mở/Dừng) khi cửa sổ trình duyệt hẹp hơn khoảng 1460px; bảng giờ đổi bố cục theo bề rộng thực của chính nó.
- Profile không còn kẹt ở trạng thái "Đang mở" trên app desktop khi cùng lúc được mở qua API hoặc MCP; hai lệnh mở đồng thời cho cùng một profile không còn khởi chạy hai trình duyệt.

## [2.3.0] - 2026-10-09

### Thay đổi
- Thiết kế lại giao diện app desktop và web panel theo một hệ thống chung (xem `DESIGN.md`): nền giấy sáng, rail xanh, bảng profile thẳng cột với cột Thiết bị / Proxy / Timezone · Locale, và "dấu" trạng thái (đang chạy, đang mở, lỗi) phân biệt bằng cả hình dạng lẫn màu. Font Be Vietnam Pro và JetBrains Mono được đóng gói sẵn (OFL), chạy được không cần mạng.
- Thêm bộ lọc profile kèm số đếm (tất cả, đang chạy, có/không proxy, engine Chrome) trên cả hai giao diện; web panel có thêm thao tác hàng loạt và hộp thoại xác nhận riêng; app desktop đổi được Tiếng Việt / English ngay khi đang chạy.
- Thuật ngữ chuyên ngành giữ tiếng Anh trong giao diện tiếng Việt (fingerprint, engine, timezone, locale).

### Thêm
- Nhân **Chrome (thử nghiệm)** bên cạnh Camoufox, dựa trên fingerprint-chromium: chọn khi tạo profile trên app, web panel, REST API (`"engine": "chrome"`) và MCP (`create_profile(engine="chrome")`). Nhân cố định sau khi tạo. Cookie, fingerprint, điều khiển trang, mở lại tab và Kiểm tra IP dùng được như profile Camoufox. Bản trình duyệt được tự tải ở nền khi tạo profile Chrome đầu tiên, hoặc lúc mở profile nếu chưa có (cũng tải tay được bằng `python -m chrome_engine fetch`).
- Proxy dạng `host:port:user:pass` (định dạng thường gặp của nhà bán proxy) được chấp nhận ở mọi nơi nhập proxy, kể cả có tiền tố `socks5://`.
- Mở lại các tab đang mở khi profile được dừng (lưu vào `camoufox_data/<profile>/tabs.json` mỗi 2 giây khi tab thay đổi, chỉ `http`/`https`, tối đa 30 tab). Tắt bằng `FOXPROFILE_RESTORE_TABS=false`.

### Sửa
- Rò rỉ DNS khi dùng proxy `socks5://`/`socks4://`: việc tra IP đi ra lúc mở profile và nút **Kiểm tra IP** từng phân giải tên miền bằng DNS của máy (lộ nhà mạng thật). Nay chuyển sang `socks5h://`/`socks4a://` để proxy phân giải. Bản thân trình duyệt không bị ảnh hưởng.
- Chế độ `HEADLESS=virtual` (server Linux) không còn bỏ sót tiến trình Xvfb khi profile mở lỗi (ví dụ proxy không vào được) hoặc khi runner bị kill cứng/crash. Runner tự quản lý màn hình ảo và ghi lại Xvfb nó đã bật (theo PID và thời điểm khởi động, trong thư mục tạm riêng của user) để launcher, hoặc lần mở sau, tắt đúng Xvfb đó.

## [2.2.0] - 2026-10-08

### Thêm
- Đặt cố định múi giờ (IANA) và ngôn ngữ (`vi-VN`) cho từng profile; để trống vẫn tự động theo IP.
- Nút **Kiểm tra IP**: đối chiếu IP đi ra với Cloudflare, ipinfo và ip-api, cảnh báo lệch quốc gia/múi giờ, IP datacenter, proxy dual-stack và ngôn ngữ ngẫu nhiên. Có trên app, web panel, REST API (`GET /profiles/{name}/ip-check`, `POST /proxy/geo-check`) và MCP (`check_profile_ip`).
- Hướng dẫn triển khai lên server Linux (`docs/DEPLOY.md`, `deploy/`) và các script e2e thủ công (`tests/e2e/`).

## [2.1.0] - 2026-10-08

### Thêm
- MCP server (27 tool) cho AI agent, qua stdio và qua HTTP tại `/mcp`.
- Web panel có token bảo vệ, xem và điều khiển màn hình trình duyệt từ xa.
- Server mode chạy ẩn trình duyệt (`python -m src.server`).
- Hộp thoại hướng dẫn kết nối MCP cho Claude Code, Cursor, VS Code và Claude Desktop.

### Sửa
- Server mode đọc đúng `FOXPROFILE_HEADLESS` từ `.env`.

## [2.0.0] - 2026-10-08

Phát hành đầu tiên của FoxProfile: vân tay cố định theo profile, proxy riêng, xuất/nhập cookie (JSON và Netscape), REST API, giao diện tiếng Việt/tiếng Anh.

[Unreleased]: https://github.com/chienbm98/foxprofile/compare/v2.6.0...HEAD
[2.6.0]: https://github.com/chienbm98/foxprofile/compare/v2.5.0...v2.6.0
[2.5.0]: https://github.com/chienbm98/foxprofile/compare/v2.4.1...v2.5.0
[2.4.1]: https://github.com/chienbm98/foxprofile/compare/v2.4.0...v2.4.1
[2.4.0]: https://github.com/chienbm98/foxprofile/compare/v2.3.1...v2.4.0
[2.3.1]: https://github.com/chienbm98/foxprofile/compare/v2.3.0...v2.3.1
[2.3.0]: https://github.com/chienbm98/foxprofile/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/chienbm98/foxprofile/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/chienbm98/foxprofile/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/chienbm98/foxprofile/releases/tag/v2.0.0
