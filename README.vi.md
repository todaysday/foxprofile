<div align="center">
  <img src="src/assets/icon.png" width="112" alt="FoxProfile logo" />
  <h1>FoxProfile</h1>
  <p><strong>Quản lý nhiều profile trình duyệt chống phát hiện, miễn phí và mã nguồn mở</strong></p>
  <p>Mỗi profile có fingerprint thiết bị, cookie và proxy riêng · Hai engine: Camoufox (Firefox) và Chrome · Giao diện tiếng Anh và tiếng Việt · REST API và MCP cho tự động hóa</p>

  <p>
    <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+" />
    <a href="LICENSE"><img src="https://img.shields.io/github/license/todaysday/foxprofile" alt="MIT License" /></a>
    <a href="https://buymeacoffee.com/chienbm98"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-%E2%98%95-FFDD00?logo=buymeacoffee&logoColor=black" alt="Buy me a coffee" /></a>
  </p>

  <p><a href="README.md">English</a> · Tiếng Việt</p>
  <p>
    <a href="#bắt-đầu-nhanh-chế-độ-cơ-bản">Bắt đầu nhanh</a> ·
    <a href="#tính-năng">Tính năng</a> ·
    <a href="#rest-api">REST API</a> ·
    <a href="#mcp-cho-ai-điều-khiển-trình-duyệt">MCP</a> ·
    <a href="#đóng-góp">Đóng góp</a>
  </p>
</div>

![FoxProfile](docs/images/main.png)

## Về fork này

Đây là fork cá nhân của [FoxProfile](https://github.com/chienbm98/foxprofile), được duy trì tại [todaysday/foxprofile](https://github.com/todaysday/foxprofile). Dự án upstream cung cấp desktop app, web panel, REST API, MCP server cùng engine Camoufox và Chrome. Fork này bổ sung protected multi-user server mode tùy chọn và truy cập noVNC thủ công cho các lượt Camoufox được hỗ trợ trên Linux. So sánh tính năng dựa trên upstream baseline [commit `801fa63`](https://github.com/chienbm98/foxprofile/commit/801fa6389c9f89895330f68fd276e83dfe8f7014).

| FoxProfile upstream | Fork này |
| --- | --- |
| Desktop profile manager, web panel, REST API, MCP, Camoufox và Chrome | Giữ ứng dụng upstream, bổ sung tài khoản cá nhân, quyền profile được gán, managed transfer và một giới hạn browser đang chạy dùng chung (mặc định 10) |
| Desktop app hỗ trợ Windows, macOS và Linux | Protected server mode hiện dành cho Linux; noVNC thủ công chỉ dùng với virtual Camoufox |

## Ủng hộ dự án upstream

Link mời cà phê hỗ trợ maintainer upstream tại `chienbm98`. Link này không tài trợ hay đại diện cho fork cá nhân này.

<a href="https://buymeacoffee.com/chienbm98"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-%E2%98%95-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Buy me a coffee" /></a>

## Mục lục

- [Về fork này](#về-fork-này)
- [Ủng hộ dự án upstream](#ủng-hộ-dự-án-upstream)
- [Tính năng](#tính-năng)
- [Yêu cầu](#yêu-cầu)
- [Bắt đầu nhanh (chế độ cơ bản)](#bắt-đầu-nhanh-chế-độ-cơ-bản)
- [Timezone, locale và Kiểm tra IP](#timezone-locale-và-kiểm-tra-ip)
- [Chế độ server và web panel](#chế-độ-server-và-web-panel)
- [Chế độ multi-user được bảo vệ](#chế-độ-multi-user-được-bảo-vệ)
- [Worker phân tán](#worker-phân-tán)
- [Session tự động hóa PinProfit](#session-tự-động-hóa-pinprofit)
- [MCP: cho AI điều khiển trình duyệt](#mcp-cho-ai-điều-khiển-trình-duyệt)
- [Engine Chrome](#engine-chrome)
- [Cookie và fingerprint](#cookie-và-fingerprint)
- [Cấu hình](#cấu-hình)
- [REST API](#rest-api)
- [Phát triển](#phát-triển)
- [Đóng góp](#đóng-góp)
- [Lưu ý sử dụng](#lưu-ý-sử-dụng)
- [Giấy phép](#giấy-phép)
- [Ghi công](#ghi-công)

## Tính năng

- **Fingerprint cố định cho từng profile.** Lần mở đầu tiên sinh ra một thiết bị (màn hình, GPU, số nhân CPU, font, nhiễu canvas/audio) và lưu lại; các lần sau mở lại đúng thiết bị đó. Có thể chủ động tạo fingerprint mới.
- **Hai engine.** Camoufox (Firefox, mặc định) hoặc Chrome (fingerprint-chromium), chọn khi tạo profile. Bản Chrome được tự tải về khi cần.
- **Giữ phiên làm việc.** Lịch sử, cookie và đăng nhập nằm trong thư mục của profile; các tab đang mở được mở lại ở lần khởi động sau.
- **Mỗi profile một proxy riêng**, hỗ trợ HTTP/HTTPS/SOCKS4/SOCKS5 có hoặc không có mật khẩu, kể cả dạng `host:port:user:pass`, có nút kiểm tra proxy.
- **Timezone và locale** tự khớp theo IP hoặc đặt cố định cho từng profile. Nút **Kiểm tra IP** đối chiếu IP ra với Cloudflare, ipinfo, ip-api và cảnh báo khi lệch quốc gia/timezone hoặc IP bị gắn datacenter.
- **Xuất/nhập cookie** dạng JSON Cookie-Editor / EditThisCookie (GoLogin, GPM, Multilogin, extension Cookie-Editor) và `cookies.txt` Netscape (yt-dlp, curl, wget).
- **Xuất/nhập cả profile** ra file ZIP để chuyển sang máy khác, có hoặc không kèm dữ liệu trình duyệt. Fingerprint luôn đi kèm.
- **Bảng profile dễ quét**: mỗi dòng cho thấy engine, thiết bị đang giả lập, proxy (đã ẩn mật khẩu), timezone/locale và trạng thái. Trạng thái phân biệt bằng cả hình lẫn màu: dấu tím viền kép kèm giờ mở là đang chạy, viền xám là đang mở, dấu đỏ gạch ngang là mở lỗi.
- **Lọc và tìm kiếm**: lọc theo đang chạy, có/không proxy, engine Chrome (kèm số đếm); tìm theo tên hoặc proxy.
- **Thao tác hàng loạt**: chọn nhiều profile để mở, dừng hoặc xóa cùng lúc.
- **MCP server**: Claude, Cursor... tự mở profile, lướt web, click, gõ, chụp màn hình.
- **Chế độ server + web panel**: chạy trên VPS, quản lý và xem màn hình từ xa qua trình duyệt, có token bảo vệ.
- **REST API** để điều khiển bằng script, có trang tài liệu Swagger.
- Giao diện **tiếng Anh** (mặc định) và tiếng Việt, đổi ngay trong app. Font đóng gói sẵn, không cần mạng.

## Yêu cầu

- Python 3.11 trở lên; dùng Python 3.12 cho runtime tự động hóa đã khóa phiên bản
- Vài trăm MB dung lượng trống cho Camoufox và cơ sở dữ liệu GeoIP, thêm ~140-190 MB nếu dùng engine Chrome

## Bắt đầu nhanh (chế độ cơ bản)

Cách này chạy desktop app tiêu chuẩn, protected multi-user mode vẫn tắt. Để cấu hình protected server tùy chọn của fork, xem [Chế độ multi-user được bảo vệ](#chế-độ-multi-user-được-bảo-vệ) và [hướng dẫn triển khai](docs/EXTENSION_DEPLOY.vi.md).

```bash
git clone --branch codex/openspec-multi-user-manual-browser-workflow https://github.com/todaysday/foxprofile.git
cd foxprofile
python -m venv .venv
```

Kích hoạt môi trường bằng terminal bạn đang dùng:

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Linux/macOS:**

```bash
source .venv/bin/activate
```

Cài ứng dụng cơ bản và browser:

```bash
pip install -r requirements.txt
python -m camoucat fetch
```

`camoucat fetch` tải browser Camoufox và model fingerprint fpgen được khóa checksum từ GitHub release upstream tương ứng. Lần mở profile đầu tiên tải thêm cơ sở dữ liệu GeoIP.

Chạy ứng dụng:

```bash
python -m src.main
```

Trên Windows có thể bấm đúp `run_foxprofile.bat`. Ứng dụng mở cửa sổ quản lý và đồng thời chạy API tại `http://127.0.0.1:8000`; tài liệu API ở `http://127.0.0.1:8000/docs`. Đặt `FOXPROFILE_LANG=vi` để dùng giao diện tiếng Việt.

## Timezone, locale và Kiểm tra IP

Mặc định, mỗi lần mở profile, cả hai engine đều tra IP đi ra (qua proxy của profile) và đặt timezone, locale, toạ độ theo IP đó; Camoufox còn báo IP này qua WebRTC. Có ba điều nên biết:

- **Locale tự động được chọn một lần cho mỗi quốc gia rồi giữ cố định.** Lần mở đầu tiên từ một quốc gia sẽ chọn theo tỷ lệ người nói từng ngôn ngữ ở đó (IP Pháp cho `fr-FR` khoảng 60% số lần, còn lại là `en-FR`, `es-FR`…), và profile giữ locale đó ở mọi lần mở sau, cho đến khi proxy chuyển sang quốc gia khác. Muốn một locale cụ thể thì đặt tay. "Fingerprint mới" cũng xoá locale đang giữ.
- **Các cơ sở dữ liệu GeoIP không phải lúc nào cũng thống nhất.** Cùng một IP có thể được Cloudflare xếp vào nước này, Google vào nước khác; Camoufox cũng có thể chọn một timezone cùng giờ nhưng khác tên (ví dụ IP Việt Nam ra `Asia/Bangkok` thay vì `Asia/Ho_Chi_Minh`).
- **IP datacenter dễ bị bắt captcha** bất kể cấu hình trình duyệt. Với các trang dùng Cloudflare, proxy residential hoặc 4G quan trọng hơn mọi tinh chỉnh khác.

![Hộp thoại tạo profile](docs/images/profile-dialog.png)

Trong hộp thoại tạo/sửa profile có hai ô **Timezone** (tên IANA, ví dụ `Asia/Ho_Chi_Minh`) và **Locale** (dạng `vi-VN`); để trống là tự động theo IP. Nút **Kiểm tra IP** lấy IP đi ra qua proxy, đối chiếu với Cloudflare, ipinfo và ip-api, rồi cảnh báo khi lệch quốc gia hoặc timezone, khi IP bị gắn datacenter và khi proxy ra Internet bằng IPv4 và IPv6 khác nhau. Khi kiểm tra theo profile (API hoặc MCP `check_profile_ip`), kết quả còn hiện locale mà profile đang giữ.

## Chế độ server và web panel

Không cần cửa sổ desktop: chỉ chạy API và web panel, trình duyệt chạy headless. Phù hợp để chạy trên VPS.

```bash
python -m src.server                     # http://127.0.0.1:8000
python -m src.server --host 0.0.0.0      # mở ra mạng: BẮT BUỘC đặt token
```

Mở `http://<địa-chỉ>:8000/` để vào **web panel**: cùng bảng profile, bộ lọc và thao tác hàng loạt như app desktop; tạo, sửa, mở/dừng profile, xuất/nhập cookie và **xem màn hình từ xa**. Bạn có thể bấm thẳng lên ảnh màn hình và gõ phím để tự đăng nhập hay giải captcha, kể cả khi trình duyệt đang chạy headless trên server.

Với Camoufox Beta run thông thường, văn bản từ Viewer, REST `/page/type` và `/page/keyboard`, cùng MCP `browser_type` được Myuri gõ từng ký tự với timing mặc định. Launch thông thường bật `humanize=True`; không cần noVNC. Gõ theo selector xóa nội dung ô trước, trừ khi `clear=false`; `submit=true` nhấn Enter sau khi gõ xong. Viewer gõ vào ô đang focus; giữ focus ở đó đến khi request hoàn tất. Control request vẫn có giới hạn transport 60 giây hiện tại: gửi văn bản dài qua các request nhỏ tuần tự, dùng `clear=false` sau request gõ theo selector đầu tiên.

| Web panel | Xem màn hình từ xa |
| --- | --- |
| ![Web panel](docs/images/panel.png) | ![Xem màn hình từ xa](docs/images/panel-viewer.png) |

**Bảo mật:** khi nghe ngoài `127.0.0.1`, server **từ chối khởi động** nếu chưa đặt `FOXPROFILE_API_TOKEN` (tối thiểu 24 ký tự). Ở chế độ legacy mặc định, web panel, REST API và MCP dùng chung token này. Chế độ được bảo vệ bên dưới dùng session cá nhân cho panel và service credential riêng.

```bash
# Tạo token ngẫu nhiên
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Khi đưa lên VPS, nên đặt server sau reverse proxy có HTTPS (Caddy, Nginx) để token không bị gửi đi dưới dạng chữ thường. Trên Linux không có màn hình, đặt `FOXPROFILE_HEADLESS=virtual` (cần cài `xvfb`) để trình duyệt chạy trên màn hình ảo, khó bị phát hiện hơn chế độ headless thường.

Hướng dẫn triển khai đầy đủ (Ubuntu, systemd, nginx, HTTPS): [docs/DEPLOY.md](docs/DEPLOY.md).

## Chế độ multi-user được bảo vệ

Protected mode là tính năng fork bổ sung, tùy chọn và mặc định tắt. Chế độ này thêm tài khoản cá nhân admin/user, quyền truy cập profile được gán, managed transfer và một giới hạn browser đang chạy dùng chung cho installation (mặc định 10, gồm cả browser-backed helper). Admin tạo tài khoản, gán profile và đặt capacity; user thường đăng nhập bằng tài khoản riêng, chỉ dùng profile được gán. Service credential cho MCP/API được giữ riêng ở server; đăng nhập cá nhân không nhận credential này.

Trong Viewer Camoufox của chế độ cá nhân, vòng tròn đánh dấu vị trí nhấp trong lúc chờ. Con trỏ giữ vị trí khi đổi tab trong cùng cửa sổ. Vị trí cập nhật theo ảnh và mỗi giây khi thao tác kéo dài. Kéo rồi thả thanh cuộn bên phải để di chuyển trong trang chính. Bật **Đảo chiều cuộn** trong phần chỉnh sửa profile để đảo chiều cuộn dọc bằng chuột và bàn di chuột trong Viewer. Cuộn ngang và kéo thanh cuộn vẫn như cũ. Dấu tích hoặc dấu nhân cho biết kết quả lệnh. Khi có nhiều tab, nhấn × cạnh tiêu đề để đóng tab đó. Tab cuối cùng luôn được giữ lại.

Trong Viewer Camoufox cá nhân, nhấp đúp trong 450 ms để gửi một lệnh nhấp đúp. Dấu nhấp xuất hiện ngay. Nhấp chuột giữa để mở liên kết theo cài đặt trình duyệt. Nhấp chuột phải để xem menu của trang. Với menu gốc của trình duyệt, bảng điều khiển tự mở noVNC được bảo vệ trên máy có xwininfo và xprop. Sau khi chọn mục hoặc đóng menu, nhấn nút quay lại Viewer để thoát noVNC. Cuộn bằng chuột hoặc bàn di chuột giữ nguyên vị trí con trỏ từ xa.

Với virtual Camoufox run được hỗ trợ trên Linux, **Mở trong noVNC** dùng Viewer hiện tại cùng browser/display đang chạy. Mỗi installation chỉ có một manual session tạm thời. **Quay lại** đóng quyền điều khiển thủ công, nhả phím/nút đang giữ và khôi phục Viewer thường, đồng thời để browser tiếp tục chạy. Phát hiện mất kết nối và cleanup dùng chung tối đa 60 giây (20 giây phát hiện, 40 giây cleanup). FoxProfile không gửi thông điệp cho agent, không đánh giá kết quả CAPTCHA và không thêm Pause/Resume; hãy tự báo agent khi sẵn sàng. Chrome vẫn có các thao tác quản lý được cấp quyền và capacity; chưa hỗ trợ noVNC thủ công.

Tự động kết nối lại được bật mặc định. Khi mất kết nối đột ngột, bảng điều khiển yêu cầu phiên mới tối đa ba lần, mỗi lần cách nhau 5 giây. Có thể đổi thời gian chờ trong noVNC hoặc quay về Viewer để hủy.

Mở **Bộ nhớ tạm** trên thanh điều khiển noVNC bên trái. Dán vào ô văn bản rồi dán trong trình duyệt từ xa. Khi sao chép từ xa, nội dung hiện trong cùng ô. Chọn văn bản và nhấn Ctrl+C hoặc ⌘C để sao chép về máy. Thoát noVNC sẽ xóa ô này. Cài [trình hỗ trợ Unicode](docs/EXTENSION_DEPLOY.md#unicode-clipboard) để truyền UTF-8. Giới hạn 256 KiB mỗi lần.

Khi profile đang chạy, Viewer có panel **Files** cho thư mục `Downloads` của profile. Tải file từ máy lên đó, hoặc tải xuống/xoá file trong danh sách; bấm **Làm mới** để kiểm tra browser download sau khi hoàn tất. File đã tải lên vẫn có thể được chọn bằng file chooser thông thường của browser; người dùng noVNC Camoufox được hỗ trợ tự chọn file. Files dùng tài khoản cá nhân đang đăng nhập, chỉ có trong protected mode và không bổ sung noVNC cho Chrome.

Thiết lập protected mode theo thứ tự sau:

1. Cài Python dependency tùy chọn trong environment riêng:

   ```bash
   pip install -r requirements-extension.txt
   ```

2. Chuẩn bị Linux host và service configuration riêng tư.

   - Cài và xác minh browser build, model, bubblewrap với user/PID namespace hoạt động, Xvfb, xauth, tzdata và binary x11vnc có SHA-256 đã xác minh độc lập. Cấu hình HTTPS/WSS cùng origin.
   - Copy `deploy/extension/runtime.env.example` và `deploy/extension/secrets.env.example` vào thư mục config service riêng tư (thư mục mode `0700`, file `0600`). Đây là template, chưa dùng deploy trực tiếp được: resolve mọi path và `LOCKED_COMMIT`, thay digest placeholder của x11vnc bằng hash đã xác minh.
   - Đặt các giá trị sau trong `runtime.env` trước khi Python import `src.core.config`:

   ```dotenv
   FOXPROFILE_EXT_ENABLED=true
   FOXPROFILE_EXT_DB=/srv/foxprofile-extension/state.sqlite3
   FOXPROFILE_DATA_DIR=/srv/foxprofile-extension/profiles
   FOXPROFILE_PROFILES_FILE=/srv/foxprofile-extension/catalog.json
   FOXPROFILE_HEADLESS=virtual
   ```

   Path trên lấy từ template đã đóng gói, cần thay bằng path thực của host. Đặt `FOXPROFILE_API_TOKEN` trong file `secrets.env` riêng tư.

3. Xem [hướng dẫn triển khai protected](docs/EXTENSION_DEPLOY.vi.md) để chọn flow cài mới hoặc migrate dữ liệu hiện có. Dataset hiện tại phải đi qua đầy đủ các bước dừng, backup, staging và production migration trong hướng dẫn. Không bật protected mode trên dữ liệu đang chạy hoặc chưa migrate, và không tắt mode này để thao tác trên dữ liệu đã quản lý. Khi tới bước bootstrap admin đầu tiên, đặt `FOXPROFILE_EXT_DB` trong local interactive terminal thành cùng path đã resolve trong `runtime.env`:

   ```bash
   export FOXPROFILE_EXT_DB=/srv/foxprofile-extension/state.sqlite3
   python -m foxprofile_ext.bootstrap \
     --database "$FOXPROFILE_EXT_DB" \
     --username admin0
   ```

   Thay path mẫu bằng giá trị thực trong `runtime.env`. Lệnh yêu cầu terminal tương tác, sẽ hỏi password và nhập lại để xác nhận; không truyền password qua argument.

4. Chuẩn bị [DNS và kiểm tra sau cập nhật](docs/EXTENSION_DEPLOY.md#dns-isolation-on-systemd-resolved-hosts) trước khi khởi động Master. Khởi động service một manager đã resolve từ `deploy/extension/foxprofile-extension.service.example`; service chạy `python -m src.server`. Mỗi installation chỉ dùng một lifecycle manager và một ASGI worker. Mở web panel qua HTTPS đã cấu hình, đăng nhập bằng admin, tạo tài khoản, gán profile và đặt capacity.

Live acceptance hiện mới hoàn tất một phần: một số kiểm tra authentication và noVNC đã PASS trên Linux x86-64 và ARM64; kiểm tra isolation đầy đủ và failure handling vẫn đang mở. Xem [implementation handoff](openspec/changes/add-multi-user-manual-browser-workflow/references/implementation-handoff.md) và [danh sách việc còn mở](openspec/TODO.md) để biết chứng cứ mới nhất.

## Worker phân tán

Chế độ được bảo vệ có thể chạy browser trên Worker Ubuntu 24.04 đã đăng ký khi Master không còn đủ RAM an toàn. Master giữ tài khoản, quyền, metadata profile, dữ liệu browser chuẩn và giới hạn browser chung cho installation. Mỗi Worker kết nối outbound qua WSS/HTTPS có xác thực, chạy bản sao profile riêng được cách ly và không mở client API hay cổng VNC công khai. Hệ thống tự chọn host; REST, MCP và Viewer hiện có vẫn truy cập qua Master.

Đặt `FOXPROFILE_WORKERS_ENABLED=true`, cấu hình HTTPS `FOXPROFILE_MASTER_URL` và khóa `FOXPROFILE_RUNTIME_MANIFEST_SHA256`. Master cũng xác minh runtime cục bộ qua `FOXPROFILE_RUNTIME_MANIFEST` và `FOXPROFILE_NATIVE_EVIDENCE`. [Mẫu cấu hình Master](deploy/extension/worker-master.env.example) liệt kê đường dẫn và ngân sách cần thiết. Ngân sách RAM cho browser, RAM dự phòng hệ thống và dung lượng staging tính bằng byte; cần đo trên host dự kiến trước rollout. [Hướng dẫn triển khai Worker](deploy/worker/README.md) mô tả đăng ký, runtime preflight, service systemd và vận hành. Admin có thể xem Worker và bật drain trong hộp thoại quản trị hiện có; hàng profile hiển thị nơi thực thi và trạng thái truyền dữ liệu/phục hồi.

Khi dừng bình thường, Worker trả về toàn bộ dữ liệu browser để commit một revision chuẩn mới. Nếu lưu thất bại, reservation của profile vẫn được giữ; nhấn **Dừng** lần nữa để thử lưu lại. Run mất kết nối hoặc chưa xác minh vẫn bị khóa cho đến khi có bằng chứng tiến trình đã chết đúng run hoặc admin xác minh host đã được tắt/cách ly. Nếu session lỗi không thể lưu, hàng profile hiển thị **Session chưa được lưu**; lần mở tiếp theo dùng bản profile chuẩn đã lưu trước đó. Lease manual session duy nhất hiện có cũng áp dụng cho noVNC Camoufox từ xa; **Quay lại** đóng quyền manual nhưng giữ browser chạy. Di chuyển profile không giữ nguyên IP công khai của host nếu không dùng proxy.

Trước production rollout vẫn phải hoàn tất live acceptance trên hai host, đo RAM browser và kiểm chứng runtime native tương đương. Kiểm thử offline không chứng minh các điều kiện đó. Xem [chứng cứ triển khai](openspec/changes/add-distributed-browser-workers/references/implementation-evidence.md) và [danh sách việc còn mở](openspec/TODO.md); live acceptance của thay đổi manual-browser trước đó vẫn mở riêng.

## Session tự động hóa PinProfit

Chế độ được bảo vệ cung cấp session tự động hóa Camoufox theo contract v1 qua Master tại `/api/v1/ext/automation-sessions`. Service Bearer credential dùng để tạo session idempotent, đọc trạng thái, gia hạn lease và dừng đúng run. Một client có thể kết nối WSS vào persistent browser context hiện có, dù run nằm trên Master hay Worker. Identity và dữ liệu browser vẫn thuộc profile đó; automation dùng Myuri phía client và tắt humanization phía owner riêng cho run này.

Session giữ profile và capacity browser dùng chung trong cùng một transaction. Start cạnh tranh, input thủ công, helper và thay đổi dữ liệu bị chặn cho đến khi xác nhận cleanup đúng tiến trình và lưu dữ liệu thành công. Vẫn cho phép đọc trạng thái và lệnh Dừng rõ ràng của người có quyền. Lần kết nối đầu có cửa sổ 60 giây; client đã kết nối gia hạn mỗi 10 giây với lease 30 giây. Mất kết nối hoặc hết hạn sẽ dừng run; không hỗ trợ reconnect hay handoff.

Automation chưa khả dụng cho đến khi cài runtime manifest được chấp nhận riêng. Host automation hỗ trợ Linux x86-64 và ARM64; kiểm tra package chưa chứng minh tương thích browser native. Xem [cấu hình runtime](docs/AUTOMATION_RUNTIME.vi.md), [contract chung](openspec/contracts/foxprofile-pinprofit-v1.md) và [handoff live acceptance](docs/AUTOMATION_ACCEPTANCE.vi.md). Client adapter PinProfit và kiểm thử host live là công việc riêng.

## MCP: cho AI điều khiển trình duyệt

FoxProfile có sẵn MCP server, để Claude Code, Claude Desktop, Cursor, VS Code... tự quản lý profile và thao tác trên trang: mở URL, đọc trang, click, gõ, chụp màn hình.

**Cách nhanh nhất:** bấm **Kết nối AI (MCP)** ở thanh bên trái của app desktop hoặc web panel. Hộp thoại sinh sẵn cấu hình cho từng ứng dụng AI, đúng địa chỉ và token của bạn, chỉ cần bấm Sao chép rồi dán.

![Kết nối AI (MCP)](docs/images/mcp-guide.png)

MCP được phục vụ qua HTTP tại `/mcp`, ngay trên cổng của FoxProfile, nên dùng được cả khi FoxProfile chạy trên VPS:

```bash
# Claude Code
claude mcp add --transport http foxprofile http://127.0.0.1:8000/mcp
# Server có token:
claude mcp add --transport http foxprofile https://vps.cua-ban.com/mcp --header "Authorization: Bearer <token>"
```

```jsonc
// Cursor: ~/.cursor/mcp.json
{ "mcpServers": { "foxprofile": { "url": "http://127.0.0.1:8000/mcp" } } }
```

Claude Desktop chỉ chạy được server MCP cục bộ: dùng `foxprofile_mcp.py` (cùng máy) hoặc cầu nối `npx mcp-remote` (máy khác). Hộp thoại "Kết nối AI" sinh sẵn cả hai.

Sau đó chỉ cần nhắn AI, ví dụ: *"Mở profile tiktok-us-02, vào tiktok.com và chụp màn hình cho tôi"*.

| Nhóm | Tool |
| --- | --- |
| Profile | `list_profiles`, `get_profile`, `create_profile`, `update_profile`, `launch_profile`, `stop_profile`, `running_profiles` |
| Cookie & fingerprint | `export_cookies`, `import_cookies`, `get_fingerprint`, `reset_fingerprint`, `check_proxy`, `check_profile_ip` |
| Trang | `browser_navigate`, `browser_back`, `browser_snapshot`, `browser_get_text`, `browser_click`, `browser_click_at`, `browser_type`, `browser_press`, `browser_wait_for`, `browser_screenshot`, `browser_evaluate` |
| Tab | `browser_tabs`, `browser_tab_new`, `browser_tab_select`, `browser_tab_close` |

MCP **không** có tool xóa profile, để AI không thể vô tình xóa cookie của tài khoản. Trang chỉ mở được `http`, `https` và `about:blank`; `file://` và `about:config` bị chặn.

## Engine Chrome

Ngoài Camoufox (Firefox), profile có thể chạy trên engine **Chrome**: một bản Chromium đã vá fingerprint ở tầng C++ ([fingerprint-chromium](https://github.com/adryfish/fingerprint-chromium), giấy phép BSD-3). Chọn ở ô **Engine** khi tạo profile; không đổi được sau khi tạo. Bản trình duyệt (~140-190 MB tuỳ hệ điều hành, tải từ GitHub của fingerprint-chromium và kiểm tra SHA-256) được tự tải ở nền ngay khi tạo profile Chrome đầu tiên, hoặc lúc mở profile nếu chưa có; tiến độ hiện trong log. Muốn tải trước bằng tay: `python -m chrome_engine fetch`.

Nên chọn đúng hệ điều hành của máy đang chạy FoxProfile: persona khác hệ điều hành sẽ lộ font, giọng đọc và chi tiết GPU của máy, và persona Linux trên Windows/macOS bị từ chối vì WebGL lộ GPU thật. **Trên máy Mac chỉ dùng persona macOS:** persona Windows trên Mac bị fingerprint.com chấm là máy ảo / thiết bị hiếm. Hỗ trợ Windows x64, macOS Apple Silicon và Linux x64 (hiện ít kiểm thử trên máy thật hơn). Chi tiết và kết quả kiểm thử: [chrome_engine/README.md](chrome_engine/README.md).

Giới hạn đã biết (danh sách đầy đủ kèm số đo ở [chrome_engine/README.md](chrome_engine/README.md)):

- **Font, giọng đọc và chi tiết GPU lấy từ máy.** Persona khác hệ điều hành sẽ hiện chúng (danh sách font, 190 giọng macOS, WebGPU `apple`/`metal-3`, tham số WebGL), vì vậy persona nên dùng đúng hệ điều hành của máy. Trên máy macOS, persona Windows còn có scrollbar overlay 0px.
- **Các profile dùng chung IP có thể bị nối với nhau.** Khoảng chục giá trị lấy thẳng từ máy và giống hệt giữa các profile (tham số WebGL, WebGPU, giọng đọc, phần cứng âm thanh, pin, màn hình khi có cửa sổ). Khi thử, bản demo của fingerprint.com gán cùng một Visitor ID cho hai profile khác seed dùng chung một IP. **Mỗi profile nên có proxy riêng.**
- **`measureText()` của canvas trả độ rộng ≈ 0 px** trong bản build fingerprint-chromium (lỗi của bản fork; CreepJS hiện ra, và trang vẽ chữ lên canvas hiển thị sai). `python -m chrome_engine probe` báo các giới hạn này ở mức cảnh báo.
- **Cửa sổ hiện trên màn hình báo màn hình thật.** fingerprint-chromium 148 bỏ qua các switch giả kích thước màn hình khi có cửa sổ, nên các profile trên cùng một máy có chung kích thước màn hình (persona macOS vẫn báo tỉ lệ pixel 2). Persona macOS chạy ẩn (headless) có màn hình kiểu MacBook riêng; các persona khác báo 1920x1080.
- **Không có Widevine.** Bản build dựa trên ungoogled-chromium nên video có DRM (các dịch vụ streaming) không phát được, và trang web kiểm tra được điều này.
- **Chậm hơn Chrome hiện hành vài phiên bản.** FoxProfile ghim fingerprint-chromium 148 vì bản 150 bị crash khi trang vẽ emoji lên canvas.
- **WebRTC khi có proxy không gửi UDP**, giống chính sách của extension WebRTC Leak Prevent: không lộ địa chỉ nào, nhưng cuộc gọi WebRTC chỉ chạy được qua TURN server dùng TCP.
- **Proxy bridge chỉ mở cho trình duyệt, chưa phải rào bảo mật.** Chromium không gửi được mật khẩu cho bridge loopback, nên bridge chỉ nhận kết nối do runner của FoxProfile hoặc tiến trình con (trình duyệt) mở. Việc đó ngăn chương trình khác mượn proxy của profile đang chạy; nó không chặn được mã chạy cùng tài khoản người dùng.

## Cookie và fingerprint

![Cookie & fingerprint](docs/images/cookies.png)

Bấm nút cookie trên dòng profile để mở hộp thoại **Cookie & fingerprint**. **Trình duyệt của profile phải đang tắt**, vì FoxProfile mở profile ở chế độ headless để đọc và ghi cookie.

- Cookie phiên (session) khi nhập vào sẽ được đặt hạn 1 năm. Nếu không, trình duyệt sẽ xóa chúng ngay khi đóng.
- "Tạo fingerprint mới" xóa fingerprint đã lưu; lần mở sau profile sẽ là một thiết bị khác. Đổi hệ điều hành của profile cũng tự sinh fingerprint mới.

## Cấu hình

Mọi cấu hình đều không bắt buộc. Muốn đổi thì sao chép `.env.example` thành `.env`.

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `FOXPROFILE_LANG` | `en` | Ngôn ngữ giao diện: `en` hoặc `vi` |
| `FOXPROFILE_PROFILES_FILE` | `profiles.json` | File lưu danh sách profile |
| `FOXPROFILE_DATA_DIR` | `camoufox_data` | Thư mục dữ liệu, mỗi profile một thư mục con |
| `FOXPROFILE_LOG_DIR` | `logs` | Thư mục log |
| `FOXPROFILE_LOG_LEVEL` | `INFO` | Mức log |
| `FOXPROFILE_PROXY_TIMEOUT` | `10` | Thời gian chờ khi kiểm tra proxy (giây) |
| `FOXPROFILE_LAUNCH_TIMEOUT` | `90` | Thời gian API chờ trình duyệt mở xong (giây) |
| `FOXPROFILE_HEADLESS` | `false` (`true` ở chế độ server) | Chạy trình duyệt ẩn: `true`, `false` hoặc `virtual` (Linux + Xvfb) |
| `FOXPROFILE_RESTORE_TABS` | `true` | Mở lại các tab của lần chạy trước |
| `FOXPROFILE_API_TOKEN` | *(trống)* | Token cho API, web panel và MCP. Bắt buộc khi API nghe ngoài `127.0.0.1` |
| `FOXPROFILE_API_HOST` | `127.0.0.1` | Địa chỉ API |
| `FOXPROFILE_API_PORT` | `8000` | Cổng API |

### Định dạng proxy

`host:port`, `http://host:port`, `https://...`, `socks4://...`, `socks5://...`, có thể kèm `user:pass@`. Dạng `host:port:user:pass` mà nhà cung cấp proxy hay đưa cũng dùng được. Để trống nghĩa là kết nối trực tiếp.

### Dữ liệu được lưu ở đâu

```text
profiles.json                                     danh sách profile (tên, engine, proxy, hệ điều hành, timezone, locale)
camoufox_data/<tên-profile>/                      dữ liệu trình duyệt: cookie, lịch sử, localStorage
camoufox_data/<tên-profile>/fingerprint.json      fingerprint thiết bị (engine Camoufox)
camoufox_data/<tên-profile>/chrome_persona.json   fingerprint thiết bị (engine Chrome)
camoufox_data/<tên-profile>/tabs.json             các tab sẽ được mở lại
logs/foxprofile_YYYYMMDD.log                      log theo ngày
```

> [!WARNING]
> `camoufox_data/` chứa cookie đăng nhập của mọi tài khoản. Không commit, không chia sẻ thư mục này.

## REST API

Tiền tố: `/api/v1`. Xem đầy đủ tại `/docs` khi ứng dụng đang chạy.

| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/health` | Kiểm tra API |
| `GET` / `POST` | `/profiles` | Liệt kê / tạo profile |
| `GET` / `PATCH` / `DELETE` | `/profiles/{name}` | Xem / sửa / xóa profile (không đổi được `engine`) |
| `GET` | `/profiles/{name}/data-dir` | Đường dẫn thư mục dữ liệu của profile |
| `POST` | `/profiles/{name}/export` | Xuất profile ra ZIP |
| `POST` | `/profiles/import` | Nhập profile từ ZIP |
| `GET` | `/profiles/{name}/cookies?format=json\|netscape` | Xuất cookie |
| `POST` | `/profiles/{name}/cookies` | Nhập cookie (`{"content": "<JSON hoặc cookies.txt>"}`) |
| `GET` / `DELETE` | `/profiles/{name}/fingerprint` | Xem / tạo fingerprint mới |
| `GET` | `/profiles/{name}/ip-check` | Kiểm tra IP ra của profile: quốc gia, timezone theo Cloudflare/ipinfo/ip-api, cảnh báo lệch |
| `GET` | `/browser` | Danh sách profile đang chạy |
| `GET` | `/browser/{name}/status` | Profile có đang chạy không |
| `POST` | `/browser/{name}/launch` | Mở trình duyệt, chờ đến khi mở xong hoặc lỗi (409 nếu đang chạy hoặc đang bận) |
| `POST` | `/browser/{name}/stop` | Đóng trình duyệt |
| `POST` | `/proxy/check` | Kiểm tra proxy |
| `POST` | `/proxy/geo-check` | Như `ip-check` cho tổ hợp `{proxy, timezone, locale}` chưa lưu |
| `POST` | `/browser/{name}/page/navigate` · `back` | Mở URL trong tab đang chọn, quay lại trang trước |
| `GET` | `/browser/{name}/page/snapshot` · `text` | Cây accessibility của trang (để chọn selector), chữ trên trang |
| `POST` | `/browser/{name}/page/click` · `type` · `press` · `wait` | Click, gõ, bấm phím, chờ phần tử (selector Playwright) |
| `POST` | `/browser/{name}/page/click-at` · `keyboard` | Click theo tọa độ, gõ vào ô đang chọn |
| `GET` | `/browser/{name}/page/screenshot` | Ảnh PNG của tab (`?format=json` để nhận base64) |
| `POST` | `/browser/{name}/page/evaluate` | Chạy JavaScript |
| `GET` / `POST` | `/browser/{name}/page/tabs` | Liệt kê / mở tab mới |
| `POST` / `DELETE` | `/browser/{name}/page/tabs/{index}/select` · `/page/tabs/{index}` | Chọn / đóng tab |
| `GET` | `/mcp/setup?base_url=...` | Cấu hình MCP cho từng ứng dụng AI (dùng bởi hộp thoại Kết nối AI) |

Khi cấu hình `FOXPROFILE_API_TOKEN`, trusted service client dùng `Authorization: Bearer <token>` cho protected REST data route; `/health` và `/info` vẫn public. Ở chế độ cơ bản, token dùng chung này cũng bảo vệ web panel và MCP. Trong protected mode, người dùng panel đăng nhập bằng tài khoản và session riêng có CSRF protection; service credential được giữ trong `secrets.env` cho API/MCP client đáng tin cậy, không cấp cho người dùng.

Ví dụ:

```bash
# Tạo profile macOS có proxy. "engine": "chrome" để dùng engine Chrome (mặc định "camoufox").
curl -X POST http://127.0.0.1:8000/api/v1/profiles \
  -H "Content-Type: application/json" \
  -d '{"name": "tiktok-us-02", "os_type": "macos", "proxy": "socks5://user:pass@203.0.113.10:1080"}'

# Mở trình duyệt. Trả 200 khi đã mở, 502 kèm lý do nếu lỗi.
# Thêm ?wait=false để trả về ngay (202).
curl -X POST http://127.0.0.1:8000/api/v1/browser/tiktok-us-02/launch

# Xuất cookie dạng cookies.txt
curl "http://127.0.0.1:8000/api/v1/profiles/tiktok-us-02/cookies?format=netscape" -o cookies.txt
```

## Phát triển

```bash
pip install -r requirements-dev.txt
ruff check src tests chrome_engine
ruff format --check src tests chrome_engine
pytest                  # test cần trình duyệt thật sẽ tự bỏ qua nếu chưa tải
```

Cấu trúc thư mục, quy ước code và quy trình gửi PR nằm trong [CONTRIBUTING.md](CONTRIBUTING.md). Thay đổi giao diện theo [DESIGN.md](DESIGN.md) và sửa cả app desktop lẫn web panel. Lịch sử thay đổi: [CHANGELOG.md](CHANGELOG.md).

## Đóng góp

Mọi đóng góp đều được chào đón: báo lỗi, đề xuất tính năng, sửa tài liệu, dịch thuật hay viết code.

- Báo lỗi upstream hoặc đề xuất: mở [issue](https://github.com/chienbm98/foxprofile/issues/new/choose) theo mẫu.
- Gửi code: đọc [CONTRIBUTING.md](CONTRIBUTING.md) trước khi mở Pull Request.
- Lỗ hổng bảo mật: **không** mở issue công khai, xem [SECURITY.md](SECURITY.md).
- Mọi người tham gia cần tuân theo [Quy tắc ứng xử](CODE_OF_CONDUCT.md).

Nếu dự án upstream có ích với bạn, hãy cho dự án một ⭐ trên GitHub.

## Lưu ý sử dụng

Antidetect browser là công cụ hợp pháp, thường dùng để bảo vệ quyền riêng tư, kiểm thử web, hoặc để agency quản lý tài khoản của nhiều khách hàng. Tuy vậy, dùng nhiều tài khoản trên cùng một nền tảng có thể vi phạm điều khoản của Facebook, TikTok, Google, Shopee... Bạn tự chịu trách nhiệm về cách mình sử dụng.

## Giấy phép

Phát hành theo [giấy phép MIT](LICENSE). Copyright (c) 2026 chienbm98.

## Ghi công

- [FoxProfile](https://github.com/chienbm98/foxprofile) của chienbm98, dự án upstream mà fork này kế thừa.
- Trình duyệt [Camoufox](https://github.com/daijro/camoufox) của daijro.
- [fingerprint-chromium](https://github.com/adryfish/fingerprint-chromium) của adryfish cho engine Chrome (BSD-3).
- Font [Be Vietnam Pro](https://github.com/bettergui/BeVietnamPro) và [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono), giấy phép SIL Open Font License (`src/assets/fonts/`).
