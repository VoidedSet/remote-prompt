# Remote Prompt

Windows-first launcher for an Android companion to local coding agents. **Current milestone: local launcher and loopback-only Claude bridge.** No phone pairing, mobile app, or APK yet.

## Try the launcher

From PowerShell, set it up once in this repo (Python 3.12 for Windows):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Then open a separate Windows Terminal tab, `cd` to a workspace, and run this (add `claude`, `agy`, or `codex` to skip the picker):

```powershell
D:\Projects\claude-code-remote\remote-prompt.cmd
```

`claude` launches your installed `proxyllm claude`. `agy` and `codex` launch the corresponding installed Windows executables. The launcher inherits the current directory and environment, then hosts the agent in a new pseudoconsole. It does not attach to an already-running session, run a general shell, or publish the session on the network. Terminal resizing and full keyboard/mouse compatibility have not been verified.

## Try the local Claude bridge

This is a **separate, tool-free Claude session**, not a mirror of the terminal launcher. It binds only to `127.0.0.1`, keeps recent events in memory, and does not expose shell access. Do not forward this prototype to the internet or a tailnet. Stop it with Ctrl+C. Run from this repo in PowerShell:

```powershell
$env:REMOTE_PROMPT_TOKEN = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
.\.venv\Scripts\python.exe local_bridge.py
```

Use the same token in a separate local client as `Authorization: Bearer <token>`:

- `POST /prompt` with `Content-Type: application/json` and body `{"id":"<UUID>","text":"Hello"}`. One turn can run at a time. Retrying the same ID and text within this session does not send another prompt.
- `GET /events?after=0` returns visible text chunks and state. Pass the returned `cursor` as `after` on the next poll; start from the returned snapshot if `gap` is true. A bridge restart starts a new session and invalidates the old cursor and retry history.

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest -v
$env:REMOTE_PROMPT_TEST_PROXY = '1'
.\.venv\Scripts\python.exe -m unittest -v
Remove-Item Env:REMOTE_PROMPT_TEST_PROXY
```

The optional unittest runs `proxyllm claude -- --version` under the pseudoconsole without sending a prompt. For the separate structured-streaming check, `.\.venv\Scripts\python.exe probe_proxy.py` sends two short, tool-free requests using your existing ProxyLLM configuration. The probe checks text deltas and continuity between turns. It does not verify the upstream deployment; check that independently in Foundry metrics. ProxyLLM also exposes `proxyllm usage --days 1`; its CLI reports aggregate usage, not verified per-session usage. Don't paste keys, configuration, transcripts, or raw usage logs into issues.
