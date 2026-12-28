# Remote Prompt

Windows-first Android companion for observing and controlling coding-agent **sessions started by Remote Prompt**. The CLI launcher and structured Claude streaming were exercised against the local ProxyLLM installation. This first prototype provides a local HTTPS bridge and responsive mobile web companion; the Android project is also included but has not been built in this environment. No verified APK or GitHub Actions Android build yet.

## Setup (Windows)

Use Python 3.12 and an interactive Windows Terminal tab in the target workspace:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe generate_cert.py
```

Register a workspace root and start the local HTTPS bridge:

```powershell
.\.venv\Scripts\python.exe local_bridge.py --root D:\Projects --workspace D:\Projects\my-repo
```

The bridge generates a three-minute, six-digit pairing code and starts `proxyllm claude` as a managed session in the selected workspace. It serves the mobile web UI at `/`. It starts **only Claude through ProxyLLM**: `agy` and Codex still need dedicated adapters to be safely managed. Paths are constrained to explicit `--root` entries. Agent calls use Claude Code print-mode streaming with built-in tools disabled and do not persist transcripts. This is not a way to attach to an existing interactive CLI/IDE session.

**Security setup before phone access:** `generate_cert.py` creates a self-signed, localhost-only certificate. Keep its private key on the laptop. Serve this prototype behind a **private, authenticated Tailscale Serve HTTPS endpoint** whose certificate matches the phone's URL. Tailscale is not installed here, so this path has not been tested. Don't expose the raw bridge on a public IP or use Funnel. The pairing UI accepts a one-time code manually at `/`.

The UI stores its pairing credential in tab-scoped `sessionStorage` (not Android Keystore); use a private phone/browser profile and clear site data to forget it. The laptop owner can review/revoke credentials through the authenticated `/api/devices` and `/api/devices/<id>` DELETE endpoints. Sessions and reported usage are stored in `%USERPROFILE%\.remote-prompt\remote-prompt.sqlite3`; event history is capped at 2,000 rows per session. Back up or delete this file deliberately; it contains prompt/output content. Clear site storage to remove the phone credential. Bind is currently `0.0.0.0`; use firewall policy to allow only tailnet access while serving remotely.

## Prototype features

- Session list/status, streamed visible text, observable tool names, reconnect/polling, bounded persistent replay and explicit history gaps.
- Typed prompts, duplicate action-ID protection, one request per active turn, stop signal, and browser speech-to-text into an editable draft. No automatic send.
- Native share sheet or clipboard export of visible feed.
- Per-day calendar for reported input/output token counts, detail by agent/model. Unknown days aren't claimed to be zero. No estimated costs or gateway-wide billing history.
- Laptopside daily totals are derived from Claude's structured session usage events. Comparing those figures against ProxyLLM/Foundry is still required; don’t assume complete cost or cache-token accounting.

No hidden reasoning is intentionally emitted. Phone-originated prompts go only into a tool-free session (`--tools ""`). Before sending, the UI tells you this limitation. Test with a disposable repo; don’t enable untrusted MCP/plugins or put secrets in prompts.

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
$env:REMOTE_PROMPT_TEST_PROXY = '1'
.\.venv\Scripts\python.exe -m unittest discover -v
Remove-Item Env:REMOTE_PROMPT_TEST_PROXY
.\.venv\Scripts\python.exe probe_proxy.py
```

The opt-in test starts Claude with `--version`; the probe sends two tool-free requests to the configured upstream. Neither runs in CI. A passing probe verifies route behavior as far as ProxyLLM responds, not the target Azure deployment; reconcile a harmless test request against Foundry metrics yourself.

## Status

The first milestone branch includes the local bridge, calendar and mobile web UI. It also includes an Android Studio project (Compose client and launcher widget), but this environment has no Java, Android SDK or Gradle; Android compilation, device testing and APK delivery remain unverified. Supported Codex and Antigravity adapters, ConPTY output-feed integration, Windows Tailscale Serve automation, hostname certificate setup and release signing remain future work.
