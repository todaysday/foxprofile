<div align="center">
  <img src="src/assets/icon.png" width="112" alt="FoxProfile logo" />
  <h1>FoxProfile</h1>
  <p><strong>Free, open-source manager for anti-detect browser profiles</strong></p>
  <p>Per-profile device fingerprint, cookies and proxy · Two engines: Camoufox (Firefox) and Chrome · English and Vietnamese UI · REST API and MCP for automation</p>

  <p>
    <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+" />
    <a href="LICENSE"><img src="https://img.shields.io/github/license/todaysday/foxprofile" alt="MIT License" /></a>
    <a href="https://buymeacoffee.com/chienbm98"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-%E2%98%95-FFDD00?logo=buymeacoffee&logoColor=black" alt="Buy me a coffee" /></a>
  </p>

  <p>English · <a href="README.vi.md">Tiếng Việt</a></p>
  <p>
    <a href="#quick-start-basic-mode">Quick start</a> ·
    <a href="#features">Features</a> ·
    <a href="#rest-api">REST API</a> ·
    <a href="#mcp-let-ai-agents-drive-the-browser">MCP</a> ·
    <a href="#contributing">Contributing</a>
  </p>
</div>

![FoxProfile](docs/images/en/main.png)

## About this fork

This repository is a personal fork of [FoxProfile](https://github.com/chienbm98/foxprofile), maintained under [todaysday/foxprofile](https://github.com/todaysday/foxprofile). The upstream project provides the desktop app, web panel, REST API, MCP server, and Camoufox and Chrome engines. This fork adds an optional protected multi-user server mode and manual noVNC access for supported Linux Camoufox runs. The feature comparison uses upstream baseline [commit `801fa63`](https://github.com/chienbm98/foxprofile/commit/801fa6389c9f89895330f68fd276e83dfe8f7014).

| Upstream FoxProfile | This fork |
| --- | --- |
| Desktop profile manager, web panel, REST API, MCP, Camoufox and Chrome | Retains the upstream app and adds optional personal accounts, assigned-profile access, managed transfers, and one global active-browser limit (default 10) |
| Desktop app supports Windows, macOS and Linux | Protected server mode currently targets Linux; manual noVNC access is limited to virtual Camoufox runs |

## Support the upstream project

The coffee link supports the upstream project maintainer at `chienbm98`. It does not fund or represent this personal fork.

<a href="https://buymeacoffee.com/chienbm98"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-%E2%98%95-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Buy me a coffee" /></a>

## Contents

- [About this fork](#about-this-fork)
- [Support the upstream project](#support-the-upstream-project)
- [Features](#features)
- [Requirements](#requirements)
- [Quick start (basic mode)](#quick-start-basic-mode)
- [Timezone, locale and Check IP](#timezone-locale-and-check-ip)
- [Server mode and web panel](#server-mode-and-web-panel)
- [Protected multi-user mode](#protected-multi-user-mode)
- [Distributed workers](#distributed-workers)
- [PinProfit automation sessions](#pinprofit-automation-sessions)
- [MCP: let AI agents drive the browser](#mcp-let-ai-agents-drive-the-browser)
- [Chrome engine](#chrome-engine)
- [Cookies and fingerprints](#cookies-and-fingerprints)
- [Configuration](#configuration)
- [REST API](#rest-api)
- [Development](#development)
- [Contributing](#contributing)
- [Responsible use](#responsible-use)
- [License](#license)
- [Acknowledgements](#acknowledgements)

## Features

- **Persistent per-profile fingerprint.** The first launch generates a device (screen, GPU, CPU cores, fonts, canvas/audio noise) and stores it; later launches reuse the same device. Generate a new one on demand.
- **Two engines.** Camoufox (Firefox, default) or Chrome (fingerprint-chromium), chosen when the profile is created. The Chrome build is downloaded automatically when needed.
- **Sessions that stick.** History, cookies and logins live in the profile directory; the tabs that were open are reopened on the next launch.
- **Per-profile proxy**: HTTP/HTTPS/SOCKS4/SOCKS5, with or without auth, including the `host:port:user:pass` format, plus a proxy checker.
- **Timezone and locale** follow the exit IP or can be pinned per profile. **Check IP** compares the exit IP across Cloudflare, ipinfo and ip-api and warns about country/timezone mismatches and datacenter IPs.
- **Cookie export/import** as Cookie-Editor / EditThisCookie JSON (GoLogin, GPM, Multilogin, the Cookie-Editor extension) and Netscape `cookies.txt` (yt-dlp, curl, wget).
- **Profile export/import** as ZIP, with or without browser data, to move profiles between machines. The fingerprint always travels with the profile.
- **A profile table built for scanning**: every row shows the engine, the emulated device, the proxy (credentials hidden), timezone/locale and the state. States differ in shape as well as colour: a violet double-ruled stamp with the launch time means running, a grey rule means starting, a struck red stamp means the launch failed.
- **Filters and search**: filter by running, with/without proxy and Chrome engine (with counts); search by name or proxy.
- **Bulk actions**: launch, stop or delete many profiles at once.
- **MCP server** so AI agents (Claude, Cursor...) can launch profiles, browse, click, type and take screenshots.
- **Server mode + web panel** for VPS deployments: manage profiles and view their screens remotely, protected by a token.
- **REST API** with Swagger docs for scripting.
- **English** (default) and Vietnamese UI, switchable inside the app. Fonts are bundled, no network needed.

## Requirements

- Python 3.11+; use Python 3.12 for the pinned automation runtime
- A few hundred MB of free disk space for Camoufox and the GeoIP database, plus ~140-190 MB for the Chrome engine if you use it

## Quick start (basic mode)

This starts the standard desktop app with protected multi-user mode off. For this fork's optional protected server setup, see [Protected multi-user mode](#protected-multi-user-mode) and its [deployment guide](docs/EXTENSION_DEPLOY.md).

```bash
git clone --branch codex/openspec-multi-user-manual-browser-workflow https://github.com/todaysday/foxprofile.git
cd foxprofile
python -m venv .venv
```

Activate the environment in the terminal you use:

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Linux/macOS:**

```bash
source .venv/bin/activate
```

Then install the base app and browser:

```bash
pip install -r requirements.txt
python -m camoucat fetch
```

`camoucat fetch` downloads the Camoufox browser and the checksum-pinned fpgen fingerprint model from their upstream GitHub releases. The first profile launch also downloads the GeoIP database.

Run the app:

```bash
python -m src.main
```

On Windows you can also double-click `run_foxprofile.bat`. The app opens the manager window and serves the API on `http://127.0.0.1:8000`; API docs are at `http://127.0.0.1:8000/docs`. Set `FOXPROFILE_LANG=vi` for the Vietnamese UI.

## Timezone, locale and Check IP

By default, every launch looks up the exit IP (through the profile's proxy) and sets the timezone, locale and geolocation from it, on both engines; Camoufox also reports that IP over WebRTC. Worth knowing:

- **The automatic locale is picked once per country and then kept.** The first launch from a country draws it weighted by how many people speak each language there (a French IP gives `fr-FR` roughly 60% of the time, `en-FR`, `es-FR`… otherwise), and the profile keeps that locale on every later launch until its proxy moves to another country. Pin the locale if you want a specific one. "New fingerprint" also forgets the kept locale.
- **GeoIP databases disagree.** Cloudflare may place an IP in one country and Google in another, and Camoufox may pick a same-offset timezone with a different name (a Vietnamese IP gets `Asia/Bangkok` rather than `Asia/Ho_Chi_Minh`).
- **Datacenter IPs get captchas** whatever the browser looks like. For Cloudflare-protected sites a residential or mobile proxy matters more than any other setting.

![Create profile dialog](docs/images/en/profile-dialog.png)

The profile dialog has **Timezone** (IANA name, e.g. `Asia/Ho_Chi_Minh`) and **Locale** (e.g. `vi-VN`) fields; blank means follow the IP. **Check IP** resolves the exit IP through the proxy, compares it with Cloudflare, ipinfo and ip-api, and warns about country or timezone mismatches, datacenter IPs and proxies that leave over different IPv4/IPv6 addresses. Run from a profile (API or MCP `check_profile_ip`), it also shows the locale that profile keeps.

## Server mode and web panel

No desktop window: API + web panel only, browsers run hidden. Suited to a VPS.

```bash
python -m src.server                     # http://127.0.0.1:8000
python -m src.server --host 0.0.0.0      # exposed: FOXPROFILE_API_TOKEN is required
```

Open `http://<host>:8000/` for the **web panel**: the same profile table, filters and bulk actions as the desktop app; create, edit, launch and stop profiles, move cookies, and **view a profile's screen remotely**. Click on the screenshot and type to log in or solve a captcha even when the browser runs hidden on a server.

On ordinary Camoufox Beta runs, text from the Viewer, REST `/page/type` and `/page/keyboard`, and MCP `browser_type` uses Myuri's character-by-character typing with its default timing. Normal launches enable `humanize=True`; noVNC is not required. Selector typing clears the field first unless `clear=false`, and `submit=true` presses Enter after typing finishes. The Viewer types into the focused field; keep focus there until the request completes. Control requests retain their existing 60-second transport limit: send long text in sequential smaller requests, using `clear=false` after the first selector-typing request.

| Web panel | Remote screen view |
| --- | --- |
| ![Web panel](docs/images/en/panel.png) | ![Remote screen view](docs/images/en/panel-viewer.png) |

**Security:** when listening on anything but `127.0.0.1`, the server **refuses to start** without `FOXPROFILE_API_TOKEN` (24+ characters). In default legacy mode, the panel, REST API and MCP share that token. Protected mode below uses personal panel sessions and a separate service credential.

```bash
# Generate a random token
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

On a VPS, put the server behind an HTTPS reverse proxy (Caddy, Nginx) so the token is never sent in clear text. On a display-less Linux box, `FOXPROFILE_HEADLESS=virtual` (needs `xvfb`) runs browsers on a virtual display, which is harder to detect than plain headless.

Full deployment guide (Ubuntu, systemd, nginx, HTTPS; in Vietnamese): [docs/DEPLOY.md](docs/DEPLOY.md).

## Protected multi-user mode

Protected mode is an optional fork addition and is disabled by default. It adds personal admin/user accounts, assigned-profile access, managed transfers and one installation-wide active-browser limit (default 10, including browser-backed helpers). Administrators create accounts, assign profiles and set capacity; ordinary users sign in with personal accounts and can use only their assigned profiles. The MCP/API service credential stays separate on the server; personal logins do not receive it.

In the personal Camoufox Viewer, a ring marks the target while a click is pending. The pointer follows Myuri across tabs in the same window. It updates with the frame and once a second during longer actions. The right scrollbar controls the main document. Drag it and release to jump. Enable **Reverse scroll** in the profile editor to invert vertical wheel and trackpad input in Viewer. Horizontal scrolling and scrollbar dragging stay unchanged. A check or cross marks the command result. When several tabs are open, use × beside a title to close that tab. The last tab stays open.

In the personal Camoufox Viewer, double-click within 450 ms to send a single double-click command. The first press is marked immediately. A middle click opens links according to browser settings. Right-click displays site menus in the page. For native browser menus, the panel opens the protected noVNC display automatically on hosts with xwininfo and xprop. After selecting an item or closing the menu, use **Return to Viewer** to leave noVNC. Wheel and trackpad gestures keep the remote pointer in place.

On supported Linux virtual Camoufox runs, **Open in noVNC** reuses the current Viewer and the already-running browser/display. One temporary manual session is allowed per installation. **Back** removes manual access, releases held input and restores the ordinary Viewer while leaving the browser running. Disconnect detection and cleanup share a maximum 60-second budget (20 seconds detection, 40 seconds cleanup). FoxProfile sends no agent messages, judges no CAPTCHA result and adds no Pause/Resume operation; tell your agent separately when ready. Chrome keeps its authorized management and capacity behavior; manual noVNC is unsupported.

Automatic reconnect is enabled by default. After an unexpected disconnect, the panel makes up to three attempts to open a fresh manual session, waiting 5 seconds before each attempt. Change the delay in noVNC settings. Return to Viewer cancels the retry.

Open **Clipboard** on the standard left noVNC control bar. Paste into its text area, then paste in the remote browser. Copying remote text updates the same field. Select it and use Ctrl+C or ⌘C to copy locally. Leaving noVNC removes the clipboard field. Install the [pinned Unicode helper](docs/EXTENSION_DEPLOY.md#unicode-clipboard) for UTF-8 text. Limit 256 KiB per item.

While a profile is running, its Viewer has a **Files** panel for the profile's `Downloads` folder. Upload a local file there, or download/delete listed files; use **Refresh** to check for browser downloads after they finish. Uploaded files remain available to the browser's ordinary file chooser, and supported Camoufox noVNC users can select one themselves. Files uses the signed-in personal account; the panel is available in protected mode and does not add Chrome noVNC support.

Set up protected mode in this order:

1. Install the optional Python dependencies in the dedicated environment:

   ```bash
   pip install -r requirements-extension.txt
   ```

2. Prepare the Linux host and private service configuration.

   - Install and verify browser builds and model data, bubblewrap with working user/PID namespaces, Xvfb, xauth, tzdata, and an x11vnc binary whose SHA-256 you verified independently. Configure same-origin HTTPS/WSS.
   - Copy `deploy/extension/runtime.env.example` and `deploy/extension/secrets.env.example` to a private service config directory (directory mode `0700`, files `0600`). These are templates, not ready-to-run deployment files: resolve every path and `LOCKED_COMMIT`, and replace the x11vnc digest placeholder with the verified hash.
   - Set the following in `runtime.env` before Python imports `src.core.config`:

   ```dotenv
   FOXPROFILE_EXT_ENABLED=true
   FOXPROFILE_EXT_DB=/srv/foxprofile-extension/state.sqlite3
   FOXPROFILE_DATA_DIR=/srv/foxprofile-extension/profiles
   FOXPROFILE_PROFILES_FILE=/srv/foxprofile-extension/catalog.json
   FOXPROFILE_HEADLESS=virtual
   ```

   The paths above come from the shipped template and must be resolved for your host. Set `FOXPROFILE_API_TOKEN` in the separate private `secrets.env` file.

3. Follow the [protected deployment guide](docs/EXTENSION_DEPLOY.md) for clean installation or existing-data migration. An existing dataset requires the guide's complete stopped, backup, staging, and production-migration sequence. Do not enable protected mode on live or unmigrated data, or disable it to operate on managed data. When the guide reaches first-admin bootstrap, set `FOXPROFILE_EXT_DB` in a local interactive terminal to the same resolved path from `runtime.env`:

   ```bash
   export FOXPROFILE_EXT_DB=/srv/foxprofile-extension/state.sqlite3
   python -m foxprofile_ext.bootstrap \
     --database "$FOXPROFILE_EXT_DB" \
     --username admin0
   ```

   The command prompts for the password and confirmation; it does not take a password argument.

4. Follow the [DNS setup and post-update check](docs/EXTENSION_DEPLOY.md#dns-isolation-on-systemd-resolved-hosts) before starting the Master. Start the resolved single-manager service using `deploy/extension/foxprofile-extension.service.example`; its command runs `python -m src.server`. Keep one lifecycle manager and one ASGI worker per installation. Open the configured HTTPS web panel, sign in as the administrator, then create accounts, assign profiles, and set capacity.

Current live acceptance is partial: selected authentication and noVNC checks passed on Linux x86-64 and ARM64; full isolation and failure-handling acceptance remains open. See the [implementation handoff](openspec/changes/add-multi-user-manual-browser-workflow/references/implementation-handoff.md) and [open work list](openspec/TODO.md) for current evidence and remaining work.

## Distributed workers

Protected mode can optionally place browsers on enrolled Ubuntu 24.04 Workers when the Master lacks safe memory headroom. The Master keeps accounts, permissions, profile metadata, canonical browser data and the installation-wide browser limit. Each Worker connects outbound over authenticated WSS/HTTPS, runs an isolated private profile copy and exposes no client API or public VNC port. Placement remains automatic; existing REST, MCP and Viewer operations use the Master.

Set `FOXPROFILE_WORKERS_ENABLED=true`, configure the HTTPS `FOXPROFILE_MASTER_URL` and pin `FOXPROFILE_RUNTIME_MANIFEST_SHA256`. The Master also verifies its local runtime using `FOXPROFILE_RUNTIME_MANIFEST` and `FOXPROFILE_NATIVE_EVIDENCE`. The [Master configuration template](deploy/extension/worker-master.env.example) lists the required paths and budgets. Browser memory, system reserve and staging reserve are explicit byte budgets; measure them on the intended hosts before rollout. The [Worker deployment guide](deploy/worker/README.md) describes enrollment, runtime preflight, the systemd service and operations. Administrators can inspect Workers and drain them from the existing administration dialog; profile rows show execution location and transfer/recovery state.

Clean stop returns complete browser data and commits one new canonical revision. Failed saving retains the profile reservation; retry **Stop** to save again. A disconnected or unverified run remains blocked until exact process-death evidence or an administrator's verified host fence. If an abnormal session cannot be saved, its row shows **Session not saved** and the next launch uses the last saved canonical profile. The existing single manual-session lease also covers remote Camoufox noVNC; **Back** closes manual access and leaves the browser running. Moving a profile does not preserve an unproxied host's public IP.

Two-host live acceptance, measured browser memory and native runtime equivalence remain required before production rollout. Offline tests do not establish those properties. See the [implementation evidence](openspec/changes/add-distributed-browser-workers/references/implementation-evidence.md) and [open work list](openspec/TODO.md); the previous manual-browser change's live acceptance remains independently open.

## PinProfit automation sessions

Protected mode provides contract-v1 automation sessions for Camoufox through the Master at `/api/v1/ext/automation-sessions`. A service Bearer credential creates an idempotent session, reads its state, renews its lease and stops its exact run. One client can attach over WSS to the existing persistent browser context, whether that run belongs to the Master or a Worker. Profile identity and browser data remain with that profile; automation uses client-side Myuri input and disables owner-side humanization for its run.

The session reserves the profile and shared browser capacity atomically. Competing starts, manual input, helpers and mutations stay blocked until exact process cleanup and saving are confirmed. Read-only status and an authorized explicit Stop remain available. The first attachment has a 60-second window; an attached client renews every 10 seconds with a 30-second lease. Disconnect or expiry stops the run; reconnect and handoff are not supported.

Automation stays unavailable until a separately accepted runtime manifest is installed. Supported automation hosts are Linux x86-64 and ARM64; package checks alone do not establish native browser compatibility. Follow the [runtime setup](docs/AUTOMATION_RUNTIME.md), [shared contract](openspec/contracts/foxprofile-pinprofit-v1.md) and [live acceptance handoff](docs/AUTOMATION_ACCEPTANCE.md). The PinProfit client adapter and live host acceptance are separate work.

## MCP: let AI agents drive the browser

FoxProfile ships an MCP server so Claude Code, Claude Desktop, Cursor, VS Code and others can manage profiles and act on pages: navigate, read, click, type, screenshot.

**Quickest:** click **Connect AI (MCP)** in the left sidebar of the desktop app or the web panel. It generates ready-to-paste configs for each AI app with your address and token.

![Connect AI (MCP)](docs/images/en/mcp-guide.png)

MCP is served over HTTP at `/mcp` on FoxProfile's own port, so it also works when FoxProfile runs on a VPS:

```bash
# Claude Code
claude mcp add --transport http foxprofile http://127.0.0.1:8000/mcp
# Server with a token:
claude mcp add --transport http foxprofile https://your-vps.example.com/mcp --header "Authorization: Bearer <token>"
```

```jsonc
// Cursor: ~/.cursor/mcp.json
{ "mcpServers": { "foxprofile": { "url": "http://127.0.0.1:8000/mcp" } } }
```

Claude Desktop only launches local MCP servers: use `foxprofile_mcp.py` on the same machine, or the `npx mcp-remote` bridge from another one. The Connect AI dialog generates both.

Then just ask, e.g. *"Open profile tiktok-us-02, go to tiktok.com and send me a screenshot"*.

| Group | Tools |
| --- | --- |
| Profiles | `list_profiles`, `get_profile`, `create_profile`, `update_profile`, `launch_profile`, `stop_profile`, `running_profiles` |
| Cookies & fingerprints | `export_cookies`, `import_cookies`, `get_fingerprint`, `reset_fingerprint`, `check_proxy`, `check_profile_ip` |
| Page | `browser_navigate`, `browser_back`, `browser_snapshot`, `browser_get_text`, `browser_click`, `browser_click_at`, `browser_type`, `browser_press`, `browser_wait_for`, `browser_screenshot`, `browser_evaluate` |
| Tabs | `browser_tabs`, `browser_tab_new`, `browser_tab_select`, `browser_tab_close` |

There is deliberately **no** delete tool, so an agent cannot wipe an account's cookies by mistake. Only `http`, `https` and `about:blank` can be opened; `file://` and `about:config` are blocked.

## Chrome engine

Besides Camoufox (Firefox), a profile can run on the **Chrome** engine: a Chromium build with fingerprint spoofing patched in C++ ([fingerprint-chromium](https://github.com/adryfish/fingerprint-chromium), BSD-3 license). Pick it in **Engine** when creating a profile; it cannot be changed afterwards. The browser build (~140-190 MB depending on the OS, fetched from fingerprint-chromium's GitHub releases and verified by SHA-256) is downloaded in the background as soon as the first Chrome profile is created, or on launch if it is still missing; progress shows in the log. To fetch it ahead of time: `python -m chrome_engine fetch`.

Pick the OS of the machine running FoxProfile: a persona of another OS leaks the machine's fonts, speech voices and GPU details, and a Linux persona on Windows/macOS is refused because WebGL reveals the real GPU. **On a Mac, use only macOS personas:** a Windows persona there is scored as a virtual machine / rare device by fingerprint.com. Supported: Windows x64, macOS Apple Silicon, Linux x64 (fewer tests on real hardware so far). Details and test results (in Vietnamese): [chrome_engine/README.md](chrome_engine/README.md).

Known limitations (the full list, with measurements, is in [chrome_engine/README.md](chrome_engine/README.md)):

- **Fonts, speech voices and GPU details come from the machine.** A persona of another OS shows them (the font list, 190 macOS voices, WebGPU `apple`/`metal-3`, WebGL limits), which is why it should use the machine's OS. A macOS host also gives a Windows persona 0px overlay scrollbars.
- **Profiles that share an IP can be linked.** About a dozen values come straight from the machine and are identical across profiles (WebGL limits, WebGPU, speech voices, audio hardware, battery, the monitor when a window is visible). In a test, fingerprint.com's demo gave two profiles with different seeds the same Visitor ID when they shared one IP. **Give each profile its own proxy.**
- **Canvas `measureText()` returns about 0 px** in the fingerprint-chromium build (a bug in the fork; CreepJS shows it, and pages that lay out canvas text render wrongly). `python -m chrome_engine probe` reports these limits as warnings.
- **A visible window reports the real monitor.** fingerprint-chromium 148 ignores its screen-size switches when a window is shown, so profiles on one machine share that screen size (a macOS persona still reports a pixel ratio of 2). Hidden (headless) macOS personas get their own MacBook-like screen; other personas report 1920x1080.
- **No Widevine.** The build is based on ungoogled-chromium, so DRM video (streaming services) does not play, and a page can check for it.
- **It trails the current Chrome by a few versions.** FoxProfile pins fingerprint-chromium 148 because 150 crashes when a page draws emoji on a canvas.
- **WebRTC behind a proxy sends no UDP at all**, the same policy as the WebRTC Leak Prevent extension: no address leaks, but WebRTC calls only work through a TURN server over TCP.
- **The proxy bridge is open to the browser only, not hardened.** Chromium cannot send a password to the loopback bridge, so it accepts only connections opened by FoxProfile's runner or its child processes (the browser). That keeps other programs from borrowing a running profile's proxy; it is not a security boundary against code running as the same user.

## Cookies and fingerprints

![Cookies & fingerprint](docs/images/en/cookies.png)

Click the cookie button on a profile row to open **Cookies & fingerprint**. **The profile's browser must be stopped**: FoxProfile opens the profile headless to read and write cookies.

- Imported session cookies are given a one-year lifetime; otherwise the browser would discard them when it closes.
- "New fingerprint" deletes the stored fingerprint so the next launch presents a different device. Changing a profile's OS also regenerates it.

## Configuration

Everything is optional. To override defaults, copy `.env.example` to `.env`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `FOXPROFILE_LANG` | `en` | UI language: `en` or `vi` |
| `FOXPROFILE_PROFILES_FILE` | `profiles.json` | Profile list file |
| `FOXPROFILE_DATA_DIR` | `camoufox_data` | Data directory, one subdirectory per profile |
| `FOXPROFILE_LOG_DIR` | `logs` | Log directory |
| `FOXPROFILE_LOG_LEVEL` | `INFO` | Log level |
| `FOXPROFILE_PROXY_TIMEOUT` | `10` | Proxy check timeout (seconds) |
| `FOXPROFILE_LAUNCH_TIMEOUT` | `90` | How long the API waits for a browser to finish launching (seconds) |
| `FOXPROFILE_HEADLESS` | `false` (`true` in server mode) | Hidden browsers: `true`, `false` or `virtual` (Linux + Xvfb) |
| `FOXPROFILE_RESTORE_TABS` | `true` | Reopen the tabs from the previous run |
| `FOXPROFILE_API_TOKEN` | *(empty)* | Token for the API, web panel and MCP. Required when the API listens beyond `127.0.0.1` |
| `FOXPROFILE_API_HOST` | `127.0.0.1` | API host |
| `FOXPROFILE_API_PORT` | `8000` | API port |

### Proxy format

`host:port`, `http://host:port`, `https://...`, `socks4://...`, `socks5://...`, optionally with `user:pass@`. The provider format `host:port:user:pass` works too. Blank means a direct connection.

### Data layout

```text
profiles.json                                  profile list (name, engine, proxy, OS, timezone, locale)
camoufox_data/<profile>/                       browser data: cookies, history, localStorage
camoufox_data/<profile>/fingerprint.json       device fingerprint (Camoufox engine)
camoufox_data/<profile>/chrome_persona.json    device fingerprint (Chrome engine)
camoufox_data/<profile>/tabs.json              tabs to reopen on next launch
logs/foxprofile_YYYYMMDD.log                   daily log
```

> [!WARNING]
> `camoufox_data/` holds the login cookies of every account. Never commit or share it.

## REST API

Prefix `/api/v1`. The full reference is at `/docs` while the app is running.

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `GET` / `POST` | `/profiles` | List / create profiles |
| `GET` / `PATCH` / `DELETE` | `/profiles/{name}` | Read / update / delete a profile (`engine` cannot change) |
| `GET` | `/profiles/{name}/data-dir` | Path of the profile's data directory |
| `POST` | `/profiles/{name}/export` | Export a profile to ZIP |
| `POST` | `/profiles/import` | Import a profile from ZIP |
| `GET` | `/profiles/{name}/cookies?format=json\|netscape` | Export cookies |
| `POST` | `/profiles/{name}/cookies` | Import cookies (`{"content": "<JSON or cookies.txt>"}`) |
| `GET` / `DELETE` | `/profiles/{name}/fingerprint` | Show / generate a new fingerprint |
| `GET` | `/profiles/{name}/ip-check` | Where Cloudflare/ipinfo/ip-api place the profile's exit IP, with mismatch warnings |
| `GET` | `/browser` | Running profiles |
| `GET` | `/browser/{name}/status` | Whether the profile is running |
| `POST` | `/browser/{name}/launch` | Launch and wait until ready or failed (409 if already running or busy) |
| `POST` | `/browser/{name}/stop` | Stop |
| `POST` | `/proxy/check` | Check a proxy |
| `POST` | `/proxy/geo-check` | Same as `ip-check` for an unsaved `{proxy, timezone, locale}` |
| `POST` | `/browser/{name}/page/navigate` · `back` | Open a URL in the active tab, go back |
| `GET` | `/browser/{name}/page/snapshot` · `text` | Accessibility tree of the page (for picking selectors), page text |
| `POST` | `/browser/{name}/page/click` · `type` · `press` · `wait` | Click, type, press a key, wait for an element (Playwright selectors) |
| `POST` | `/browser/{name}/page/click-at` · `keyboard` | Click at coordinates, type into the focused element |
| `GET` | `/browser/{name}/page/screenshot` | PNG of the tab (`?format=json` for base64) |
| `POST` | `/browser/{name}/page/evaluate` | Run JavaScript |
| `GET` / `POST` | `/browser/{name}/page/tabs` | List tabs / open a new tab |
| `POST` / `DELETE` | `/browser/{name}/page/tabs/{index}/select` · `/page/tabs/{index}` | Select / close a tab |
| `GET` | `/mcp/setup?base_url=...` | MCP configs for each AI app (used by the Connect AI dialog) |

When `FOXPROFILE_API_TOKEN` is configured, trusted service clients use `Authorization: Bearer <token>` for protected REST data routes; `/health` and `/info` remain public. In basic mode, this shared token also protects the web panel and MCP. In protected mode, people use personal panel accounts and sessions with CSRF protection; the service credential stays in `secrets.env` for trusted API/MCP clients and is not given to users.

Examples:

```bash
# Create a macOS profile with a proxy. Add "engine": "chrome" for the Chrome engine (default "camoufox").
curl -X POST http://127.0.0.1:8000/api/v1/profiles \
  -H "Content-Type: application/json" \
  -d '{"name": "tiktok-us-02", "os_type": "macos", "proxy": "socks5://user:pass@203.0.113.10:1080"}'

# Launch. Returns 200 once running, 502 with the reason on failure.
# Add ?wait=false to return immediately (202).
curl -X POST http://127.0.0.1:8000/api/v1/browser/tiktok-us-02/launch

# Export cookies as cookies.txt
curl "http://127.0.0.1:8000/api/v1/profiles/tiktok-us-02/cookies?format=netscape" -o cookies.txt
```

## Development

```bash
pip install -r requirements-dev.txt
ruff check src tests chrome_engine
ruff format --check src tests chrome_engine
pytest                  # real-browser tests skip unless the browsers are fetched
```

Project layout, code conventions and the PR process are in [CONTRIBUTING.md](CONTRIBUTING.md) (Vietnamese; issues and PRs in English are welcome). UI changes follow [DESIGN.md](DESIGN.md) and touch both the desktop app and the web panel. Release notes: [CHANGELOG.md](CHANGELOG.md).

## Contributing

Contributions of all kinds are welcome: bug reports, feature ideas, docs, translations and code.

- Upstream bugs and ideas: open an [issue](https://github.com/chienbm98/foxprofile/issues/new/choose) from a template.
- Code: read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.
- Security issues: **do not** open a public issue, see [SECURITY.md](SECURITY.md).
- Everyone taking part is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

If the upstream project is useful to you, consider giving it a ⭐ on GitHub.

## Responsible use

Anti-detect browsers are legitimate tools for privacy, web testing and agencies managing client accounts. Running multiple accounts on one platform may still violate the terms of Facebook, TikTok, Google, Shopee and others. You are responsible for how you use this software.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 chienbm98.

## Acknowledgements

- [FoxProfile](https://github.com/chienbm98/foxprofile) by chienbm98, the upstream project this fork builds on.
- The [Camoufox](https://github.com/daijro/camoufox) browser by daijro.
- [fingerprint-chromium](https://github.com/adryfish/fingerprint-chromium) by adryfish for the Chrome engine (BSD-3).
- The [Be Vietnam Pro](https://github.com/bettergui/BeVietnamPro) and [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) fonts, SIL Open Font License (`src/assets/fonts/`).

## Refresh the Linux media cache when upgrading Camoucat

Repeat this procedure for each new Linux build before switching production to it. The cache belongs to the browser installation. Updates inside individual profiles do not refresh it.

1. Stage the new build alongside the current build. Keep the current build and its cache available for rollback.
2. Start the new executable with a disposable empty profile, network access and the FoxProfile media preferences. Open only `about:blank`. Wait for the built-in updater to finish installing both modules, then close the browser so it flushes `prefs.js`.
3. Read the `.version` and `.abi` preferences for `media.gmp-widevinecdm` and `media.gmp-gmpopenh264`. Check that the ABI values match and the version directories contain the files below. If anything is missing or inconsistent, stop and keep the current installation.
4. In a temporary directory next to the new executable, write the shared ABI value as plain text to `abi`. Copy only the following files from the corresponding version directories. Use one version per component. Exclude profile preferences, cookies, site data and license storage.

   ~~~text
   abi
   gmp-widevinecdm/<version>/libwidevinecdm.so
   gmp-widevinecdm/<version>/manifest.json
   gmp-widevinecdm/<version>/LICENSE
   gmp-gmpopenh264/<version>/libgmpopenh264.so
   gmp-gmpopenh264/<version>/gmpopenh264.info
   ~~~

5. Make the directory administrator-owned and read-only to browser processes. Rename it to `foxprofile-gmp` beside the new executable. Keep binaries outside Git.
6. Start two fresh FoxProfile profiles on the staged build with external networking blocked. On a local secure test page, check that `RTCRtpReceiver.getCapabilities("video")` lists H.264 and Widevine access for `com.widevine.alpha` can create MediaKeys. Restart one profile and repeat. This checks module availability only. Licensed playback requires a separate test.
7. Switch to the new build after verification. On failure, keep the previous build active. Remove the disposable profiles and record the build, module versions and test result.

Existing profiles retain their private copies. Without a usable cache, fresh profiles fall back to the browser updater. See [the seeding code](foxprofile_ext/media.py) for the file list.
