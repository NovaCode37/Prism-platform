# Changelog

All notable changes to PRISM are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

---

## [Unreleased]

---

## [2.15.0] — 2027-01-01

### Added
- `python cli.py show <scan_id>` reads a saved dashboard or API scan without rerunning it. Find the ID with `python cli.py history` and add `--json` to `show` for scripts (#601).
- Crypto Lookup supports Nano (XNO), including legacy `xrb_` addresses. It reports balances and receivable amounts separately. Set `NANO_RPC_URL` to use your own node instead of the default public Rainstorm City endpoint (#574).
- DarkEye checks email and domain exposure through HaveIBeenRansom and Breach House. Each service requires its own key. Both are off by default, and a failure in one service preserves results from the other (#568).
- Opt in to [one direct HTTPS retry](docs/proxies.md#direct-retry) for IPinfo, MAC vendor lookups, CoinGecko prices and AI when the configured proxy connection fails. The default keeps the proxy route.

### Fixed
- If a completed scan cannot be saved to history, the dashboard warns you to download it while it is still in memory. The previous file stays intact (#597).
- Watchlist CSV exports keep all five columns when timestamps or values contain commas, double quotes or line breaks (#594).
- When the local server lacks Maigret, the dashboard marks it unavailable and excludes it from automatic selections. Censys stays available for IP addresses and is excluded from automatic domain checks.
- Phone results retain successful validation on refresh even if the optional reverse lookup fails. The failure shows a short reason without exposing the phone number or request URL.
- AI summary and chat use Nemotron 3.5 Lightning (free) on OpenRouter and GPT-OSS 20B on Groq by default. Explicit model settings still take precedence. Text parts are accepted, and empty replies now distinguish missing choices from an exhausted completion budget.
- HTTPS proxy failures now use the underlying connection error. Port 443 and numbers in the request URL could be mistaken for HTTP refusals, preventing the configured retry.

### Dependencies
- Updated the frontend development dependencies minimatch to 11.0.31, ws to 8.23.4 and js-yaml to 4.3.3 (#600, #602, #603).

### Upgrade notes
- The 2.14 release Compose volumes are unchanged. Back up the volumes, keep your Compose project name and set `PRISM_IMAGE_TAG=2.15.0` in your existing `.env`. See the [Docker upgrade and rollback guide](docs/DOCKER_UPGRADE.md).

[Full comparison with 2.14.0](https://github.com/NovaCode37/Prism-platform/compare/v2.14.0...v2.15.0)

---

## [2.14.0] — 2026-12-29

### Added
- `python cli.py history` lists the 50 newest dashboard and API scans on disk across all owners. Use `--json` to export the list (#581).
- [Release Compose](docker-compose.release.yml) runs the versioned GHCR image on AMD64 and ARM64 hosts without a local build. Separate volumes keep history, schedules, cache and reports across container replacements.
- The version badge in the dashboard opens the matching release notes. The page title, social previews, software metadata, API, CLI and HTML/PDF report footers now use the release version.

### Changed
- The source-build Compose file also persists scans, schedules and the module cache. It retains the existing host directory for reports.
- The server generates web reports on demand and cleans up temporary downloads. It also removes expired cache files without waiting for another lookup (#575).
- The frontend includes translation fixes and checks for untranslated strings (#577). Component tests now cover failed loads, interrupted connections and recovery from rendering errors (#571).
- Release checks run the two Python environments sequentially. The publication workflow starts the registry image with the release Compose file and compares the frontend and API versions.

### Fixed
- Pasted URLs and usernames are normalized consistently. The CLI recognizes IPv6 input and writes every requested export format (#578, #583).
- Progress survives a reconnect or a second viewer. If a socket stalls, the dashboard switches to HTTP polling. Switching views cancels stale reads.
- History now distinguishes failed requests from empty lists and shows interrupted or damaged scans as errors. Clearing history preserves running jobs and other users' entries.
- Comparisons require complete results. A failed module refresh keeps the previous data, and refresh polling stays within the normal per-viewer request limit.
- Provider errors are distinguished from empty results. This covers GitHub profiles, WHOIS labels, Telegram responses, partial Maigret results and unfinished URL analysis. Transient failures in more keyless providers are retried (#570, #576, #586, #587).
- Diagnostic messages omit sensitive transport details in new and previously stored results (#582). Malformed AI replies fall back to the next configured provider.
- Watchlist writes are atomic. Paused entries ignore late results and failed checks preserve the previous baseline. One malformed entry no longer stops the scheduler.
- Webhook tests report failed delivery and non-success HTTP responses. The configured cross-origin policy supports pausing and deleting entries and clearing history.

### Upgrade notes
- **Back up data before recreating an older container.** Files stored in a container's writable layer need to be copied into the new volumes. Keep your existing `.env` and Compose project name. Follow the [upgrade and rollback guide](docs/DOCKER_UPGRADE.md).
- The prebuilt Compose file binds to `127.0.0.1:8080` by default. Keep your existing routing if your reverse proxy runs in another container. Custom frontend base paths still require a source build.

[Full comparison with 2.13.2](https://github.com/NovaCode37/Prism-platform/compare/v2.13.2...v2.14.0)

---

## [2.13.2] — 2026-12-11

### Fixed
- **Failed stored-scan requests no longer open an empty completed result.** The frontend rejects unsuccessful HTTP responses and shows the fetch error instead (#564, #565).
- **MAC and metadata tool panels explain skipped and rate-limited results.** They show the backend status reason instead of empty metadata fields or an incorrect vendor-not-found result; successful lookups and genuine errors keep their existing behavior (#557, #566).

### Dependencies
- Updated Next.js to 16.4.5, cross-spawn to 7.1.2, postcss-selector-parser to 6.1.6, and the minimatch/typescript-eslint dependency group (#560–#563).

---

## [2.13.1] — 2026-12-05

### Fixed
- **Crypto and email lookups report provider failures.** A throttled source reports `rate_limited`, a failed request reports `error`, and partial data is kept. SMTP refusals and domains without mail servers remain normal answers. Email reputation checks do not require a Hunter API key (#470, #472).
- **Cache filenames use SHA-256.** Module and geocode cache keys keep the existing filename shape with a 32-character digest. Old cache entries are not reused; the next lookup rebuilds them. The HIBP password-range lookup keeps its required SHA-1, marked `usedforsecurity=False` (#388, #534).
- **Certificate transparency and Wayback share one HTTP failure helper**, with tests for 429, 503 and 500 responses (#485, #486).
- **The README version badge is checked against the code.** `npm run test:version` now catches a stale badge, and the documentation names the Next.js version the frontend uses (#558).

### Tests
- The six scan-result endpoints are covered for successful responses, malformed and unknown ids, and attempts to read another user's scan. Both graph export formats and unsupported formats are checked too (#446, #554).

---

## [2.13.0] — 2026-10-14

Again almost entirely contributor work from Hacktoberfest. Names are on the pull requests.

### Added
- **`prism modules`** lists every module `-m` accepts, which API keys each one needs and whether they are set (#433, #505). It also says whether maigret, which runs as a separate program, can actually be found (#514, #516).
- **`docs/CLI.md`**, a reference for every CLI command, flag and exit code (#512, #526).

### Changed
- **The dark-web mirror search finds results again.** Ahmia started requiring a token from its home page, so every search was redirected and came back empty, and DarkSearch no longer exists. The module now fetches the token first, DarkSearch is gone, and a failed search reports an error instead of a clean "nothing found" (#535, #536).
- **Email header analysis finds IPv6 origins** and judges addresses with `ipaddress.is_global`, so CGNAT, link-local and other non-public ranges no longer pass as the sender's IP (#456, #545).
- **The MAC lookup tells an unknown vendor from a failure.** A `404` from macvendors.com is reported as "vendor not registered", a `429` as rate limited, the lookup goes through `MODULE_PROXY`, and only successful answers are cached (#539, #556).
- **More modules report how a lookup ended:** AbuseIPDB (#524), the GitHub user lookup (#525), `qr_decoder` (#537) and `hlr_lookup` (#538).
- **Cards keep partial data from a rate-limited module** and show an error card with a retry button when a module fails, instead of rendering nothing (#453, #506).
- **Scan comparison ignores fields that change on every run** (timings, timestamps) and compares found accounts one by one, so two scans that found the same accounts show no differences (#521, #522).
- **Translations:** the field labels inside the result cards (#528), the email card warnings (#519, #523), the empty and loading states (#511, #515), and the scan comparison view and top bar buttons (#547, #551).
- Test tooling moved to `requirements-dev.txt`, and the unused `dataclasses-json` is gone from the runtime requirements (#533, #544).
- The release image is built only after the full CI pipeline passes on the tagged commit (#529).

### Fixed
- The Topbar clock no longer sets state inside an effect (part of #411, #507).

### Tests
- The HTML and PDF report templates are rendered in CI (#503), `darkweb_search` has tests for each source's failure (#504), `qr_decoder` has tests for its classification table and API fallback (#413, #555), and the OPSEC risk levels are checked to agree between backend and frontend (#508).

---

## [2.12.1] — 2026-10-06

### Fixed
- **The version shown in the interface was two releases behind.** The header badge, the boot screen and the `SoftwareApplication` structured data each spelled out `2.10.0`, so bumping `package.json` never reached the UI. All three now read the version that the build injects from `package.json`, and `npm run test:version` fails if the frontend, `package-lock.json` and `config.py` disagree or if any of those files spells a version out again.

---

## [2.12.0] — 2026-10-06

Most of this release is contributor work from Hacktoberfest. Names are on the pull requests.

### Added
- **An experimental OSINT agent** under `experiments/agent`. It plans which modules to run against one target, and it is deliberately fenced in: it cannot pivot to any other target, it has a step and module budget, and every claim in its final answer has to name the module result it came from or it is dropped. `--plan` prints the plan without running anything. It is a proof of concept, not part of a scan (#459, #466).
- **Graph export from the CLI** in GraphML and GEXF, so a scan can be opened in Gephi or yEd instead of only the built-in view (#440).

### Changed
- **The OPSEC score can now say it does not know.** It started at 100 and only subtracted, so a scan where every module failed still reported **100 / MINIMAL**, which reads as "nothing exposed". When no module returns usable data the result is now `score: null` with `risk_level: "NOT_ASSESSED"` and a reason. The dashboard, the HTML and PDF reports, the CLI summary and both webhook formats render that state (#434, #489).
  - **For API consumers:** `opsec_score.score` can be `null` where it was always a number, and `risk_level` has a sixth value. Code that formats the score needs to handle both.
- **Modules say how a lookup ended instead of leaving it to be guessed from an error string.** Each result carries `ok`, `skipped`, `rate_limited` or `error` with a reason, so a missing API key no longer looks like a failure and a throttled source no longer looks like an empty one. This release moves over certificate transparency and Wayback (#469, #473), WHOIS, GeoIP, DNS and the site analyser (#474, #478), Shodan and the breach providers (#475, #488), and the file metadata extractor (#492, #495). A Shodan `404` and a GitHub user that does not exist are answers now, not errors.
- **The subnet calculator is translated.** Its labels were hardcoded English in every language (#465, #467). Earlier passes covered the card tooltips (#437, #439) and the remaining aria-labels (#444).
- **One CoinGecko request instead of three.** The crypto panel asked for each coin separately and the result is cached, which is what kept it inside the free tier (#447, #450).
- **Censys documentation names the variables the code actually reads.** The docs and the UI hint still asked for `CENSYS_API_ID` and `CENSYS_API_SECRET`, which nothing has read since the move to the Platform API, so anyone following them got a silently skipped module. It is `CENSYS_PAT`, with `CENSYS_ORG_ID` only for organisation-scoped tokens (#490, #494).
- `prism --modules` rejects names that do not exist or do not apply to the target type, rather than warning and running nothing (#438).

### Fixed
- **Reading file metadata crashed on a missing path.** `os.path.getsize` sat in the result dict, outside the `try`, so the PDF and DOCX extractors raised `FileNotFoundError` before any error handling ran (#492, #495).
- **GPS coordinates came out mirrored.** The south and west reference flags were not applied, so a photo from the southern or western hemisphere was placed on the wrong side of the equator or the meridian (#412, #468).
- **A rate-limited GitHub lookup reported success** with empty repositories and events, which reads as "this user has nothing" (#452). The GitHub card now shows what was not checked (#462).
- **HLR lookups hid which source failed** and returned a blank result instead (#454, #455).
- **The crypto panel explained nothing when a USD value was missing** (#460).
- Watchlist ids are validated as UUIDs the way scan ids already were, and a malformed one answers `404` instead of reaching the path join (#391, #476).

### Security
- **The webhook could be pointed at an internal address after the check passed.** The destination was resolved and validated, then resolved again when the request went out, so a DNS answer that changed in between was never re-checked. Delivery now connects to the address that passed, with the original hostname kept for TLS, SNI and the `Host` header. Redirects stay disabled (#348, #471).
- **Next.js updated to 16.3.8**, which carries a fix for a remote code execution in `next/og`. PRISM does not use `next/og`, so it was not reachable here.
- **The upload size limit is enforced on the body** of `/api/metadata` rather than trusting the `Content-Length` header, and the header itself is parsed defensively (#449).
- **Numverify no longer falls back to plain HTTP on its own.** The free tier is HTTP-only, so the fallback existed, but it now needs `NUMVERIFY_ALLOW_HTTP` to be set explicitly (#463).
- CodeQL analysis is scoped to source files, so it stops scanning vendored and generated code (#443).
- Dependency bumps from Dependabot: fastapi, uvicorn, phonenumbers, python-dotenv, xhtml2pdf, postcss-selector-parser and `@types/node`.

---

## [2.11.0] — 2026-09-28

### Changed
- **Frontend upgraded to Next.js 16** (#399). No change to how PRISM is used or configured; the app is built on the current framework release and the trailing newline the upgrade dropped is back.

### Fixed
- **Two React Compiler findings that were real bugs**, not noise: a ref written during render and an effect that could run against a stale value.

### Security
- Dependency bumps carried in by Dependabot: maigret to 0.6.6, and the frontend's postcss, autoprefixer, @types/node, nanoid, brace-expansion and baseline-browser-mapping. CodeQL actions moved to 4.38.2.

---

## [2.10.0] — 2026-09-22

Mostly contributor work. Names are on the pull requests.

### Added
- **SOCKS proxies work out of the box.** `MODULE_PROXY` and `LLM_PROXY` always accepted a `socks5://` URL, but `requests` only speaks SOCKS when PySocks is present, and it was in neither requirements file the image installs. Both now ask for `requests[socks]`, so a SOCKS proxy needs nothing extra (#377, #380).
- **Certificate Transparency falls back to certspotter** when crt.sh fails, which it does often. crt.sh stays the primary source so the fallback's small keyless quota is not spent on a healthy day, and the result names whichever source answered (#379, #383).
- **crt.sh and the Wayback CDX API retry** on `502`, `503`, `504` and timeouts, with backoff. A single blip used to mark the whole module failed for that scan. An answer, including a `404`, is never retried (#378, #381).
- **`MODULE_PROXY` reaches maigret.** It runs as a subprocess, so it gets `--proxy` for the site checks, and `HTTP_PROXY` / `HTTPS_PROXY` in its environment for the database update, which uses plain `requests` and ignores the flag (#344, #372).
- **Error boundaries.** A component that throws no longer blanks the page: there is a page-level `error.tsx` (#342, #384), and the results view wraps each tab, so a module returning something a tab does not expect costs you that tab rather than the findings, the graph, the map and the export buttons (#389, #410).
- **`docs/proxies.md`**, covering what `MODULE_PROXY` reaches, the URL forms, and how to confirm traffic is really leaving through the proxy (#351, #385).

### Changed
- **Startup runs through a lifespan handler** instead of the deprecated `on_event`, and the watchlist scheduler is guarded across re-imports, so a fresh import no longer leaves a second thread looping next to the first (#361, #363).
- **maigret is no longer pip-installed in the middle of a scan.** The old fallback built a venv under the project root and reached PyPI while the user waited, which cannot work in the published image and ignores `MODULE_PROXY` besides. A missing binary is now reported as `skipped` with a reason (#394, #397).
- The API is called PRISM rather than OSINT Toolkit (#343, #375).
- `asyncio.get_event_loop()` replaced with `get_running_loop()` in the async handlers (#362).
- **The Russian interface, reports and extension strings were reviewed** by a native speaker, and the language switcher labels were missing entries in several locales (#346, #347, #370, #382).
- Configuration moved out of the readme into `docs/CONFIGURATION.md`, and the roadmap no longer carries eight releases of history. The readme is 605 lines instead of 846.

### Fixed
- **A source install could not export a PDF.** `xhtml2pdf` was in `requirements-web.txt`, which the image installs, but missing from `requirements.txt`, which everything else installs. A test now fails if the two files disagree on a shared package (#394, #397).
- **The webhook fallback followed redirects.** `_send_webhook` disables them deliberately, since a redirect is a way around the address check, but its `TypeError` fallback re-sent the request without the flag (#393, #396).
- **Two 5xx handlers returned the text of whatever exception they caught**, which for a `requests` error includes the URL and connection internals. The 2.9.0 pass had missed them (#390, #395).
- Every locale is compared against the full key set of `en.json` in CI, so a missing translation key fails the build instead of falling back silently (#346, #376).

### Security
- **Every GitHub Action is pinned to a commit SHA** rather than a moving tag (#373).
- The CI workflow declares `permissions: contents: read`, which it had never set at all (#386, #398).

---

## [2.9.2] — 2026-09-13

### Changed
- The demo's AI panel used to say analysis did not work at all, because the hosting region is blocked by every LLM provider. The demo now routes those calls through a proxy, so they go through, just slowly. The on-page notice and the FAQ say that instead of calling it broken.

---

## [2.9.1] — 2026-09-13

### Fixed
- The AI request timeout was hardcoded at 30 seconds, which is too short for slower models or when the call goes through a proxy, so a working provider would fail with a read timeout. It is now `LLM_TIMEOUT` (default 90 seconds), with a separate short connect timeout.

---

## [2.9.0] — 2026-09-10

Most of this release came from contributors. Names are on the pull requests.

### Security
- **`MODULE_PROXY` reached two modules out of twenty-two.** Everything else connected directly. Anyone who set a proxy so a target would not see where the request came from was getting that for Hudson Rock and Lunar, and their own address for the other twenty, while the readme said the setting covered outbound module requests. A shared helper now routes every module that makes an HTTP call, and a walk over the syntax tree of `modules/` confirms nothing is left out (#324, #331).
- The dark-web lookups went through the same fix afterwards. They had been left out on the grounds that Tor needs a SOCKS proxy, but `onion_checker` never touches Tor: both of its requests go to ahmia.fi and darksearch.io over ordinary HTTPS, which is precisely the traffic someone sets a proxy to hide.
- **Six handlers returned the text of whatever exception they caught.** Depending on what broke that could be a filesystem path, a library internal, or a third-party URL with a key in the query string. They log the detail and answer with a fixed message now. The 4xx responses are unchanged, since those messages are written for the caller and are safe (#323, #334).
- Only `maigret` is still outside `MODULE_PROXY`, because it runs as a subprocess. That is written down in `SECURITY.md` rather than left for someone to discover.

### Added
- **Report translations for Spanish, French, Italian, Polish, Portuguese and Chinese.** Reports in those interfaces used to fall back to English. All nine locales now carry the same 57 keys (#295, #337).
- **The HTML report follows the reader's dark mode**, with light as the base so it degrades correctly. The PDF, which is built from the same HTML by a converter that ignores media queries, now comes out light instead of dark (#303, #336).
- **Scan the current page from the browser extension.** No extra permission was needed for it: the existing host permissions already cover reading the active tab's URL (#243, #332).
- **A "copy all findings" button** on the OPSEC findings list (#236, #329).
- **A `/` hint in the target field**, shown only while the field is empty (#234, #327).
- RDAP registration lookups alongside WHOIS, and tests for `graph_builder`, `detect_type`, scan-target normalization and the Slack and Discord webhook formatters.

### Fixed
- **Discord webhooks were silently dropped when a scan found enough.** Discord rejects a field value over 1024 characters, and `_send_webhook` swallows the error, so a busy scan produced no notification and no complaint. Long values are truncated now (#321, #335).
- **`<html lang>` was always `en`** whatever interface language was selected, so screen readers and translation tools were told the wrong language (#235, #328).
- **RDAP reported `292` as the registrar for github.com.** jCard properties are `[name, params, type, value]`, so reading index 2 gave the type and every contact came back as `"text"`; the registrar was read from the entity handle, which is the IANA id rather than a name.
- **Every `.ru` domain looked unregistered.** A `404` from rdap.org was read as "not registered", but plenty of zones serve no RDAP at all. The zone is checked against the bootstrap map first and the module reports `skipped`.
- **A rate-limited request reached the browser as a CORS error** rather than a `429`, because `add_middleware` wraps from the inside out and CORS had ended up innermost.
- **File work blocked the event loop in two routes**, stalling every other request including websocket scan progress while an upload was copied or the scan directory was read.
- The four `react-hooks/exhaustive-deps` warnings are gone, each by a different fix, so the loading animation does not restart on a parent re-render (#322, #338).

### Changed
- **One User-Agent everywhere**, built from `PRISM_VERSION`, replacing ten strings whose versions had drifted between 2.0 and 2.4. The browser strings that certain sites require are deliberately kept. A test fails the build if a new module inlines one (#320, #333).
- The container runs as uid 1000 rather than root, and CI checks it stays that way. Bind-mounted directories may need `chown -R 1000:1000`.
- Leaflet is pinned with subresource integrity, using the hashes published on leafletjs.com.
- The readme lost nine badges and the comparison table. Keeping accurate claims about four other projects is not a commitment worth making, and a table where one column is all green reads as advertising.

### Tests
- 326 to 387.

---

## [2.8.1] — 2026-09-07

### Security
- **A webhook could still be sent to a host that refused to resolve** — the guard checks every address a hostname resolves to and blocks private ones, but an unresolvable hostname fell through and the request went out anyway. That branch existed only so two delivery tests aiming at `hooks.example.com` would pass, which made the production behaviour a side effect of the tests. It leaves a rebinding window: answer `NXDOMAIN` while the check runs, resolve to an internal address by the time `requests` looks it up again. Any refusal from the resolver now stops the send, and the tests stub the resolver instead.
- **The container ran everything as root** — it now creates uid 1000 and drops to it. If you bind-mount `./results` from a directory owned by someone else, `chown -R 1000:1000` on the host. CI checks the image is unprivileged and can still write to all four data directories.
- **Leaflet was pulled from unpkg with no integrity attribute** — the map page trusted whatever the CDN served. Both the script and the stylesheet now carry the `sha256` hashes published on leafletjs.com, plus `crossorigin`.
- **numverify was called over plain HTTP** — the phone number and the API key travelled in the query string. It goes over HTTPS now, falling back to HTTP only when the free plan answers with error 105, which is the one case where the API itself refuses TLS.
- Secret scanning, push protection and Dependabot security updates are on for the repository. That surfaced nine advisories nobody had seen; five are closed by the dependency updates in this release.

### Added
- **RDAP module** (#306, by [@sOuL2000s](https://github.com/sOuL2000s)) — registration data over RDAP alongside WHOIS, discovering the server per TLD from the IANA bootstrap file and falling back to rdap.org. Returns registration dates, registrar, nameservers and contacts.
- **Keyboard shortcuts panel.**
- Tooltips on the standalone tool cards (#305).
- Multi-arch images on GHCR, built for `linux/amd64` and `linux/arm64` on every release tag.
- CodeQL on pushes, pull requests and weekly; a labeler; a greeting for first-time contributors; and stale handling for pull requests only, leaving issues alone.

### Fixed
- **RDAP reported `292` as the registrar** — jCard properties are `[name, params, type, value]`, so reading index 2 returned the type and every contact came back as `"text"`. The registrar was taken from the entity handle instead, which is the IANA registrar id rather than a name. The test fixture used a three-element vCard, which real RDAP never sends, so nothing caught it.
- **Every `.ru` domain looked unregistered** — a `404` from rdap.org was read as "not registered", but plenty of TLDs serve no RDAP at all. The zone is checked against the bootstrap map first and the module reports `skipped`.
- **A rate-limited request came back as a CORS error** — `add_middleware` wraps from the inside out, so CORS ended up innermost and anything short-circuited above it answered without the headers. The browser hid the `429` behind an opaque network failure. CORS is outermost now; proxy headers still run before the limiter, so the client IP behind a proxy is unchanged.
- **File work blocked the event loop in two routes** — the metadata endpoint copied the whole upload to a temp file inline, and clearing scans read every file in `scan_data` inline. Both stalled every other request while they ran, websocket scan progress included.
- The demo says plainly that AI analysis will not work there, on the page rather than only in the docs.

### Tests
- 326 → 343, covering the middleware order, the CORS headers on a rate-limited response, and each way the webhook resolver can refuse.

---

## [2.8.0] — 2026-09-02

### Fixed
- **Username search invented accounts** — most of the 50 sites were judged by HTTP status alone, so any site answering `200` for a name nobody registered was reported as a hit. Probing all of them with a nonexistent username caught ten doing exactly that: Pinterest, Spotify, Medium, 500px, Imgur, HackerRank, Kaggle, Trello, Duolingo and OnlyFans. Five of them returned a body byte-identical to a real profile's. A `200` now triggers one control request per site with a username that cannot exist, and the hit only stands if the target's page names the target while the control's page does not name the control. Sites that echo whatever name is in the URL can no longer produce a hit. Measured against 21 live sites, false positives went from ten to zero.
- **Twitch reported every username as found** — its text marker stopped appearing on the page. Markers are now cross-checked against the control response, and a marker missing from both is treated as stale, falling back to the name test.
- **A blocked site looked like an absent account** — `401`, `403`, `429` and `5xx` become `unknown` instead of `not_found`. A site that refused us tells us nothing about the account, and reporting that as absence was producing quiet false negatives.
- **The AI panel only ever tried one provider** — it picked one at import, so a configured Groq key sat unused while OpenRouter answered "Access denied by security policy". Every configured key is now a provider, tried in order until one returns a completion, each with its own model. When all fail, the response names each provider and its reason.
- **Shodan showed nothing without a paid key** — a free key gets `403` on the host endpoint and no key skipped the module outright. It now falls back to InternetDB, Shodan's keyless dataset, for ports, hostnames, tags, CPEs and CVEs. A paid key still goes to Shodan for organisation, location and banners. An invalid key is still an error rather than a silent downgrade.
- `host_info` requires an IP. It was interpolating whatever it was handed into the request path, and `validate_target` allows a slash through.

### Added
- **Ollama service in the compose file**, behind a profile so it stays out of the way. `docker compose --profile ollama up -d`, point `LLM_BASE_URL` at `http://ollama:11434/v1/chat/completions`, and the AI panel runs with nothing leaving the machine — which is the only fix when every hosted provider refuses the instance's region.
- A custom endpoint no longer needs a key: `LLM_BASE_URL` alone is enough, since Ollama has nothing to authenticate.
- `GROQ_MODEL`, and the `LLM_*` variables, documented in `.env.example` — it had none of them despite the README describing them since 2.6.0.

### Tests
- 285 → 326, covering the control-request detection, stale text markers, blocked-response handling, provider fallback, the Shodan fallback and its IP guard.

---

## [2.7.0] — 2026-09-01

### Added
- **Domain Exposure module (Lunar)** — how often a domain turns up in infostealer logs and breach data over a rolling year, split between staff and customers, with a monthly timeline and breakdowns by malware family, affected service and country. Needs no API key and returns aggregates only, but it is still a third party, so it is off unless `LUNAR_ENABLED` is set. Domain targets only; outbound requests honour `MODULE_PROXY`. Lunar builds a report on first request and caches it for a month, so a domain nobody has queried yet is reported as skipped rather than failed (#286).

### Security
- **Rate limits could be bypassed with a header** — `client_ip` read `X-Forwarded-For` and `X-Real-IP` whatever `TRUST_PROXY_HEADERS` was set to, and the limiter keys on its result. With no proxy in front, which is the default, a different header value per request landed in a fresh bucket every time, so `10/minute` on `/api/scan` and the `200/day` and `60/hour` ceilings meant nothing, and each scan bought fans out to dozens of third-party lookups. The headers are now read only when `TRUST_PROXY_HEADERS` is on. The daily scan quota was never affected: it keys on the API-key principal.
- **A username could redirect a lookup to another host** — Blackbird interpolated the username into its URL templates unescaped, and the Tumblr template carries the placeholder in the host position, so scanning `evil.com/#` sent the request to `evil.com`. `validate_target` rejects only ``[;|`$<>{}]``, so a slash or a hash reached the module untouched. Usernames are now percent-encoded before substitution.
- **A username could write outside `results/`** — Blackbird built its export filenames straight from the username, so `../../pwned` escaped the output directory. Names are now sanitised the way `maigret_wrapper` and `report_generator` already did.

### Fixed
- **JSON export failed on some usernames** — `user?name` raised `OSError` before writing anything and a name past the path limit raised `FileNotFoundError`, same root cause as the export path issue above.
- **A hanging maigret froze the scan** — the wrapper read output to EOF and then called `process.wait()`, neither with a timeout, so a maigret that stopped producing output blocked its worker for good and the scan neither finished nor reported an error. A watchdog now stops it after `MAIGRET_MAX_RUNTIME` seconds, 600 by default.
- **A failed Blackbird search looked like a clean one** — the API and CLI threw away what the module returned and read `bb.results`, storing `[]` for a search that raised, which reads the same as checking every site and finding nothing.

### Tests
- 249 → 285, covering the Lunar module, the maigret watchdog, the rate-limit key, hostile usernames in export paths, and host escapes in the username URL templates.

---

## [2.6.0] — 2026-07-27

### Added
- **Browser extension (Manifest V3)** — highlight or right-click any domain, IP, email, phone, or username and a full scan runs inside the extension popup, with live progress and result cards, no tab-switching. Points at your own PRISM instance or the public demo, optional API key, localized into all 9 languages. [Live on Firefox Add-ons](https://addons.mozilla.org/en-US/firefox/addon/prism-osint/).
- **Configurable LLM provider** — `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, and `LLM_PROXY` env vars let the AI summary/chat target any OpenAI-compatible endpoint (OpenRouter, Groq, Gemini, local Ollama, …) or route through a proxy, without touching code.
- **Watchlists** — pause/resume for individual watchlists, a "Send test webhook" button, JSON/CSV export of watchlist alerts, and human-readable alert labels (with the raw fingerprint kept as a fallback).
- **Results quality-of-life** — a Copy button on the raw JSON tab (#195), `/` keyboard shortcut to focus the target input (#196), a clear button on the target field (#197), a legend on the entity graph (#205), and a "Report an issue" link in the topbar (#202).
- **Donations** — DonationAlerts and crypto (USDT/TON/BTC/ETH) options with QR codes.

### Accessibility
- `aria-label` + `aria-pressed` on the scan-type toggle buttons (#198).
- `aria-live` region so screen readers announce scan progress as modules finish (#182).
- Respect `prefers-reduced-motion` — animations and transitions are neutralized when the OS/browser requests reduced motion (#136).

### Fixed
- **Rate limiting behind a proxy** — the limiter now keys on the real client IP (`X-Forwarded-For`) instead of collapsing every visitor to the proxy address, which was tripping shared 429s on the demo.
- **LLM error handling** — provider errors returned as a plain string no longer crash with `'str' object has no attribute 'get'`; non-JSON provider responses now surface a readable message. The AI panel also raises its per-user limit to 10/minute.
- A clearer message when a PRISM instance requires an API key, a spinner on the Run Scan button while the request is in flight, and the Watchlists screen fully localized into all languages.

### Changed
- The public demo now explains, in the UI, why some third-party modules (crt.sh, Wayback) can return 5xx and why AI analysis may be blocked from certain hosting regions.
- Documented the 2.5.0 and new `LLM_*` environment variables in the README (#194).

### Tests
- Unit tests for the OPSEC score calculator.

---

## [2.5.0] — 2026-07-04

### Added
- **Watchlists & scheduled scans** — save a target to re-scan on a schedule and get alerted only when results actually change (new open ports, subdomains, breaches, DNS records). Diff alerting ignores volatile fields (timestamps, response times) so you see real changes, not noise. Optional webhook notifications. New `POST/GET/DELETE /api/watchlist` + `GET /api/watchlist/{id}/alerts` endpoints, a background scheduler, and a Watchlists UI in the topbar.
- **Entity graph export to GraphML / GEXF** — export the entity graph of any scan for Gephi or Maltego, via the Graph tab or `GET /api/scan/{id}/graph/export?fmt=graphml|gexf`.
- **Per-API-key quotas + usage endpoint** — optional daily scan quota per API key (`SCAN_QUOTA_PER_DAY`), enforced with a 429, plus a `GET /api/usage` endpoint reporting used / limit / remaining / reset time.
- **Chinese (Simplified) locale** — full `zh` translation; PRISM now ships in 9 languages with browser-language auto-detection.
- **CLI `--quiet` and `--version` flags** — `--quiet` suppresses banners/progress for clean piping; `--version` prints the version (#127).
- **Copy as cURL** button on scan results (#124), **Gravatar recon module** for email scans (#125), and per-value **empty-state placeholders** in results (#144).
- Additional **good-first-issue** contributions: `--output` CLI flag, custom 404 page (#112), aria-labels on icon buttons (#135), Italian / Portuguese / Polish locales, `/api/health` endpoint (#128), and expanded Base64/URL-encoder and module-status test coverage.

### Security
- **SSRF hardening** — scan targets (and watchlist targets) that resolve to private, loopback, link-local, or cloud-metadata addresses are blocked by default; self-hosters can allow them with `ALLOW_PRIVATE_TARGETS=true`.
- **Maigret path-traversal fix** — usernames are sanitized before being used in output filenames, and passed after a `--` separator so a `-`-prefixed username can't be parsed as a flag.

### Changed
- **Readability** — the UI now uses the Inter sans-serif font instead of the Silkscreen pixel font (kept only for the PRISM logo wordmark), and the low-contrast dark-theme secondary text color was raised to meet readable contrast for field labels, inactive tabs, and placeholders (#130).
- **Scan targets are normalized** before type detection — leading `http(s)://`, trailing slashes, and case are stripped so `HTTPS://Example.COM/` scans cleanly (#142).
- The frontend now runs in CI (typecheck, lint, tests, build).

### Fixed
- **Mobile: the target field couldn't be used** — the landing screen's `target://` box was a decorative element, not a real input, so tapping it never brought up the keyboard (especially on iOS). It is now a real input that auto-detects the target type and starts a scan directly from the home screen.

---

## [2.4.0] — 2026-06-17

### Added
- **GitHub user/organization recon module** — given a username it returns the public profile, top languages, repo/star counts, and emails leaked in commit metadata; works without a token and degrades to `rate_limited` when the API throttles (#95).
- **Base64 & URL encoder/decoder** standalone tool.
- More rotating sidebar tips, localized across all five languages (#74).
- **Graceful degradation for key-dependent modules** — a standard status enum (`ok` / `skipped` / `rate_limited` / `error`) in `modules/module_status.py`; Shodan, VirusTotal, AbuseIPDB, Censys, Leak-Lookup/HIBP and Telegram now report `skipped` when an API key is absent and `rate_limited` on HTTP 429 instead of failing, with per-module status badges in the dashboard (#61).
- **`HIBP_API_KEY` config option** — the HIBP breach lookup reads a real key and skips up-front when it is absent, instead of always hitting an unauthenticated 401 (#61).
- **One-command demo** — `docker compose -f docker-compose.demo.yml up` boots PRISM with preloaded sample scans, no API keys required (#63).
- **IP / Subnet calculator** standalone tool (#45).
- **Hash Identifier** standalone tool — detects MD5 / SHA-1 / SHA-256 / SHA-512 from length and charset (#76).
- **Per-module refresh** — a refresh button on each result card re-runs just that module and updates its result (#104).
- **Approximate region-level GeoIP map for phone scans** — geocodes the operator region and highlights the area (clearly labelled "approximate") instead of leaving the map blank.
- **Bundled Unicode fonts (DejaVu Sans/Mono)** for PDF reports.
- **Project polish** — README API reference + environment-variables table, FAQ, Table of Contents, `LICENSE` (MIT), `CITATION.cff`, `SUPPORT.md`, `CODEOWNERS`, `.editorconfig`, `.gitattributes`, `.dockerignore`, Sponsor/funding config, and Bug/Feature issue forms.

### Changed
- **Scan history** is now sorted by date (newest first), auto-refreshes after a scan completes, and its labels are localized in all five languages.
- The scan engine caches only genuinely successful (`ok`) results, so a missing key is not frozen in cache once configured (#61).
- The Censys tab is hidden when the module is skipped (no API key) instead of showing an empty card.
- Removed the default Leaflet attribution flag from all maps.
- The Graph tab shows a clear, localized empty state instead of a blank area (#77).
- The Dockerfile retries `apt-get` downloads (`Acquire::Retries`), making builds more robust on flaky networks (#121).

### Fixed
- **PDF reports rendered non-Latin text (e.g. Cyrillic) as empty grey boxes** — bundled DejaVu fonts now render Unicode correctly.
- **GeoIP map sometimes rendered blank** — the map recalculates its size after the layout settles.
- **New scans could be missing from history** — the list was capped before sorting; it now sorts by date, then caps.
- **Sidebar "Modules" label showed the raw i18n key** (duplicate `sidebar.modules`) — fixed and localized.
- **Empty numeric env vars crashed startup** — `CACHE_TTL_HOURS`, `MAX_STORED_SCANS` and `MAX_UPLOAD_MB` fall back to their defaults when set to an empty value (#122).

---

## [2.3.0] — 2026-06-03

### Added
- **Scan history** — collapsible History panel in sidebar fetches past scans from `/api/scans` and loads results on click (#38).
- **Scan comparison mode** — select two scans from history and view a side-by-side diff table with added/removed/changed fields (#58).
- **CSV export** — flattened Module/Key/Value CSV download with BOM for Excel compatibility (#43).
- **Markdown export** — structured `.md` report with OPSEC score, WHOIS, DNS, subdomains, and accounts (#55).
- **French (FR) locale** — full UI translation including new toolPanels, tips, scanTypes, and module labels (#14).
- **Spanish (ES) locale** — full UI translation with the same coverage (#28).
- **Standalone CLI** — `python cli.py scan <target>` with `--json`, `--html`, `--pdf` output, module selection, and auto-type detection (#39).
- **Slack/Discord webhook formatters** — `WEBHOOK_FORMAT=slack|discord` env var transforms payloads to Block Kit or embed format (#35).
- **Rate-limit response headers** — `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` via slowapi built-in handler (#37).
- **Keyboard shortcuts** — ArrowLeft/ArrowRight cycles result tabs, skips inputs (#33).
- **Copy all emails** — aggregates emails from WHOIS, emailrep, breaches, and scan target into one-click copy (#34).
- **Scan duration** — displays elapsed time in results header (#29).
- **Username filter** — search input in accounts tab to filter platforms (#44).
- **Loading skeleton** — pulse-animated placeholder shown during scan progress (#54).
- **ESLint config** — `next/core-web-vitals` ruleset for frontend (#36).
- **GitHub PR template** — standardized pull request description format (#48).
- **Minor fixes**.

### Changed
- Sidebar refactored to use i18n module labels (`sidebar.modules.<id>`) and localized scan type buttons.
- `_rate_limit_exceeded_handler` replaces inline lambda for proper 429 response headers.

---

## [2.2.0] — 2026-05-26

### Added
- Multilingual report translation layer via `modules/report_i18n.py` for ENG/RUS/DET report rendering.
- New map i18n keys for precision metadata (`precision`, `approximate`) across ENG/RUS/DET locales.

### Changed
- Frontend map rendering switched from single-marker OSM iframe to Leaflet multi-marker rendering in `ScanResults`.
- Frontend version labels updated to `v2.2.0` in topbar and loading screen.
- Backend and frontend application versions bumped to `2.2.0`.

### Fixed
- `#27` map view now renders all discovered locations instead of only the first marker.
- `#26` Wayback sensitive URL findings are included in dashboard flow (`wayback.interesting`) and displayed in results.
- `#25` phone map no longer fabricates coordinates from region/country guesses; marker is shown only for explicit coordinates.
- `#21` API key is no longer accepted via query string and permissive wildcard CORS default is removed.
- `#20` auth bypass with missing API keys is removed by default; anonymous mode requires explicit `ALLOW_ANON_API=true`.
- Comment/docstring cleanup completed across source files with build-safe manual TSX repairs.

---

## [2.1.1] — 2026-05-18

### Added
- **Webhook callback support** — pass an optional `webhook_url` in
  `POST /api/scan`; a `POST` is delivered to that URL when the scan
  reaches a terminal state. Signed with `X-Prism-Secret` when
  `WEBHOOK_SECRET` is set. Private/loopback hosts are rejected.
  Docs: `docs/ARCHITECTURE.md` (issue #18).
- **OPSEC category tooltips** — hover over a category in the score bar
  to see a one-line explanation of what it measures (issue #17).
- **Alt+T keyboard shortcut** to toggle dark/light theme. Topbar
  tooltip updated with the hint (issue #15).
- **German (DE) locale** — full UI translation; language switcher now
  cycles EN → RU → DE and auto-detects from `navigator.language`
  (issue #12).
- AI summary copy button refactored to share the global
  `copyValue` + toast mechanism (PR #19 follow-up).

### Changed
- **PDF export** switched from WeasyPrint (52.5, broken on Windows
  without GTK) to **xhtml2pdf** (pure-Python). A dedicated
  PDF-friendly template is used so output is stable across OSes.

### Fixed
- PDF export endpoint no longer returns `501` / install errors on
  Windows. Generated PDFs render OPSEC score, findings, WHOIS, DNS,
  GeoIP, subdomains, threat intel and phone data correctly.

---

## [2.1.0] — 2026-04-26

### Added
- **Module-level scan progress bar** — real-time `5/8 modules · 62%`
  visual indicator with per-module status chips (issue #9).
- **PDF report export** — `GET /api/scan/{id}/report/pdf` renders the
  HTML report with WeasyPrint. Frontend "PDF Report" button (issue #8).
- **Censys integration** — host services + certificate-based subdomain
  discovery via Censys Search API v2 (issue #3).
- **Dark-web `.onion` mirror checker** — aggregates Ahmia + DarkSearch
  for any domain or organization name (issue #2).
- **i18n / multi-language UI** — English & Russian out of the box,
  language switcher in the topbar, auto-detection from
  `navigator.language` (issue #1).
- **One-click copy buttons** across scan results
  (target, IP, emails, DNS records, subdomains, account URLs, ports).
- **Architecture documentation** — `docs/ARCHITECTURE.md`.
- **Roadmap & Star History** sections in README.

### Changed
- README rewritten for v2.1: refreshed badges, module table, key list,
  features list, roadmap section.
- "Print PDF" button now downloads a server-rendered PDF instead of
  invoking the browser print dialog.
- 22+ modules, 14 of which work with **zero API keys**.

### Fixed
- Merge conflict in `ScanResults.tsx` header that broke the build on
  certain mirror checkouts.
- Module progress in `ScanProgress` no longer relies on log parsing.

---

## [2.0.0] — 2026-04-08

### Added
- Initial public release.
- 20+ OSINT modules across 5 scan types (domain, ip, email, phone, username).
- Real-time WebSocket dashboard.
- AI summary + chat via OpenRouter (Nvidia Nemotron).
- HTML scan reports.
- OPSEC scoring (0–100) with categorical breakdown.
- Entity relationship graph and GeoIP map.
- Docker / docker-compose deploy.
