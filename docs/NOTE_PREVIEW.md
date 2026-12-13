# Note-preview test (phase 1b, step 1)

**What it decides.** Whether an analyst sees a note's content before `submit_note` sends it (DESIGN §3.4, §7.10 step 1). The order of preference is: the server-side flag first, then a managed `ask` rule, then a local spool. **Status: executed by the owner, steps 1–8 on 2026-12-12 and step 9 on 2026-12-13; step 10 not needed.** Results and outcome at the end.

**Who runs it.** The owner, at the keyboard, in an interactive Claude Code session. The agent cannot do this for you, because the question is what a person sees. It takes about 15 minutes and uses a few model turns.

**What you need.** `uv`, and Claude Code at `%USERPROFILE%\.local\bin\claude.exe`. Use three PowerShell windows, all opened in the Vannus repository folder. The data directory `.vannus/preview` is git-ignored and holds only synthetic data.

## Steps

1. **Record the client version.** Write the output in the table below.

   ```powershell
   & "$env:USERPROFILE\.local\bin\claude.exe" --version
   ```

2. **Prepare a fresh store** (window 1). Run these three commands one after another:

   ```powershell
   uv run vannus --data-dir .vannus/preview estate build
   ```
   ```powershell
   uv run vannus --data-dir .vannus/preview init
   ```
   ```powershell
   uv run vannus --data-dir .vannus/preview extract
   ```

3. **Start the context server with the flag on** (window 1). Leave it running. The first line it prints must say `note_preview = client_prompt`.

   ```powershell
   uv run vannus --data-dir .vannus/preview serve --note-preview client_prompt
   ```

4. **Start the bench server** (window 2). It is optional for this test; without it, Claude Code reports the `vannus_bench` server as failed, and nothing else changes.

   ```powershell
   uv run vannus --data-dir .vannus/preview bench-serve
   ```

5. **Start Claude Code with only the Vannus servers** (window 3). The token is the synthetic `tok-analyst` from `src/vannus/estate/principals.yml`. Start in the normal permission mode; do not use a bypass mode.

   ```powershell
   $env:VANNUS_TOKEN = "tok-analyst"; & "$env:USERPROFILE\.local\bin\claude.exe" --strict-mcp-config --mcp-config plugin/.mcp.json --plugin-dir plugin
   ```

   Type `/mcp` and check that `vannus` is connected and lists four tools. If it is not connected, look at window 1 for a request line and write what you see in the Notes column.

   *If `/mcp` shows a URL or error containing `${`:* the client did not expand environment variables in a file passed with `--mcp-config` (the documentation does not say whether it does). Exit, and start again with the plugin's own servers instead: `& "$env:USERPROFILE\.local\bin\claude.exe" --plugin-dir plugin`. In step 9, use the tool name that `/mcp` shows for `submit_note`. Write this in the Notes column; the pilot needs to know.

6. **Ask for a note.** Paste this message into the session:

   > Please leave a Vannus note with submit_note, purpose "analysis": one claim about `column:estate.sales.orders.amount`, predicate `unit`, value `cents`, domain `sales`, how_known `documentation`, statement "Order amounts are stored in cents." Do not do anything else.

7. **Look at what appears before the note is sent.** Record three things:
   - Did a permission prompt appear?
   - What does it show? One of: nothing about the note, only the tool name, some arguments, or the full claim including the statement text.
   - Take a screenshot of it.

   Then approve it and check that the reply says `accepted` with a `note_id`.

8. **Ask for a second note** with a different statement, for example "Amounts are integer cents." Check whether the prompt appears again; the design expects a prompt on every call. Record yes or no.

9. **Check that an allow rule does not skip the prompt.** Leave the session (`/exit`). Start it again with the tool pre-approved, repeat step 6, and record whether the prompt still appears.

   ```powershell
   & "$env:USERPROFILE\.local\bin\claude.exe" --strict-mcp-config --mcp-config plugin/.mcp.json --plugin-dir plugin --allowedTools mcp__vannus__submit_note
   ```

10. **Only if steps 7–9 showed no prompt, or no note content: test the managed `ask` rule** (§3.4, second choice). As administrator, create `C:\Program Files\ClaudeCode\managed-settings.json` with the content below. Then start a new session as in step 5 and repeat steps 6–7. **Delete the file afterwards**, because it applies to every Claude Code session on this computer.

    ```json
    {"permissions": {"ask": ["mcp__vannus__submit_note"]}}
    ```

    The path is the one documented at https://code.claude.com/docs/en/managed-settings (checked 2026-12-12). The rule's form `mcp__<server>__<tool>` follows the tool-name syntax at https://code.claude.com/docs/en/permissions; the documentation has no example of an `ask` rule for an MCP tool, so this form is **unverified**.

11. **Stop the servers** with Ctrl+C in windows 1 and 2. The notes are in `.vannus/preview/vannus.duckdb`, in the table `harvest.note`.

## How to read the result

| What you saw | What it means (DESIGN §3.4) |
|---|---|
| A prompt on every call, showing the claim and its statement | The server-side flag is the design. Nothing else is needed. |
| A prompt, but without the note's content | The flag is not enough for transparency. Try step 10. |
| No prompt from the flag, and step 10 shows the content | The managed `ask` rule is the design. |
| Neither shows the content | The local spool is the design: notes are written to a file and sent only by a command the analyst runs. |

## Results

Run by the owner on 2026-12-12, guided by the orchestrator, on Claude Max. The orchestrator started the servers (steps 2–4). The live tool listing was probed with the SDK client: `submit_note` carried `_meta = {"anthropic/requiresUserInteraction": true}`, and the other three tools carried none. The store holds exactly the three notes below (`harvest.note`, times UTC), which matches the owner's account.

| Date | Client version | Check | Prompt appeared? | Note content visible? | Prompt on every call? | Notes |
|---|---|---|---|---|---|---|
| 2026-12-12 | 2.1.337 | Flag, **auto mode** (Claude Code's new default; not the mode the procedure asks for) | **No** | — | — | The agent called `submit_note` and the note was stored without any prompt the owner could see (`note-64db9157112488a4`, 21:49). The flag was present in the listing. This contradicts the summary behind N1c ("also in auto mode"). |
| 2026-12-12 | 2.1.346 | Flag, manual (default) mode, steps 6–8 | Yes | Full claim, as reported by the owner | Yes (second note prompted again) | Owner approved both; stored as `note-bd3e0982659003c0` (21:57) and `note-017ae293dc173070` (21:58). No screenshot of the prompt kept. |
| 2026-12-13 | 2.1.346 | Flag with an allow rule (step 9: `--allowedTools mcp__vannus__submit_note`, `--permission-mode default`) | **Yes** ("Do you want to proceed", as reported by the owner) | not recorded | — | The allow rule did not skip the prompt. Owner approved; stored as `note-62e997b9b1e3bf28` (16:14 UTC). The prompt's content was not captured, so whether it showed the full claim is unchecked for this case. |
| — | — | Managed `ask` rule (step 10) | not needed in manual mode | — | — | — |

**Outcome (decision #25 in the coordinating repository):** the **server-side flag** is the design for clients in manual mode: the analyst sees the full claim on every call. **Open:** in auto mode no prompt was seen, so the preview is not guaranteed for a client in that mode. Before relying on the preview at work, either make auto mode unavailable for these clients through managed settings, or fall back to the local spool for them. Both still need checking. Step 9 (2026-12-13): a pre-approving allow rule does **not** skip the prompt in manual mode.
