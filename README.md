# Remote Prompt

Windows-first launcher for an Android companion to local coding agents. **Current milestone: local launcher only.** No mobile app, network bridge, or APK yet.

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

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest -v
$env:REMOTE_PROMPT_TEST_PROXY = '1'
.\.venv\Scripts\python.exe -m unittest -v
Remove-Item Env:REMOTE_PROMPT_TEST_PROXY
```

The optional unittest runs `proxyllm claude -- --version` under the pseudoconsole without sending a prompt. For the separate structured-streaming check, `.\.venv\Scripts\python.exe probe_proxy.py` sends two short, tool-free requests using your existing ProxyLLM configuration. The probe checks text deltas and continuity between turns. It does not verify the upstream deployment; check that independently in Foundry metrics. ProxyLLM also exposes `proxyllm usage --days 1`; its CLI reports aggregate usage, not verified per-session usage. Don't paste keys, configuration, transcripts, or raw usage logs into issues.
