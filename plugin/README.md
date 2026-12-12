# Plugin (phase 1b)

A Claude Code plugin that points the client at the two local Vannus servers and tells the agent how to use them. **Prototype**: local servers on `127.0.0.1` only, synthetic principals.

| File | What |
|---|---|
| `.claude-plugin/plugin.json` | Manifest (name, version, description). |
| `.mcp.json` | Two HTTP MCP servers: `vannus` (the context server, `vannus serve`, default port 8765) and `vannus_bench` (the emulated SQL tools, `vannus bench-serve`, default port 8766). The bearer token comes from the environment variable `VANNUS_TOKEN`; the file holds no token. `VANNUS_URL` and `VANNUS_BENCH_URL` override the addresses. |
| `skills/vannus/SKILL.md` | Look things up in Vannus before writing SQL; leave a note or a gap when you learn something. Written for any analyst. |

## Use it interactively

```powershell
$env:VANNUS_TOKEN = "tok-analyst"   # synthetic token from src/vannus/estate/principals.yml
claude --plugin-dir plugin
```

Start the servers first (see `docs/NOTE_PREVIEW.md`). The `vannus_bench` server is optional for the note-preview test.

## In the pilot

`vannus pilot` does not load the plugin through `--plugin-dir`. It passes the same two servers with `--mcp-config` and `--strict-mcp-config`, and the skill's body with `--append-system-prompt`, because it turns off all skills and commands (`--disable-slash-commands`) and all built-in tools (`--tools ""`) to isolate each session. See `src/vannus/pilot.py`.
