# Vannus in one page

*Written 2026-12-13, at the end of phase 1. Every figure is from the run reports linked below. All data is synthetic, and no real company, workspace or person is involved.*

## The problem

AI coding assistants now write SQL against company data, and each new session starts from nothing. Some of what they need to know is not in the data at all: an amount is stored in cents, a table was replaced by a newer one, the fiscal year starts in August. So assistants make the same mistakes again and again, and every team rediscovers the same facts.

## The idea

Give the assistants a shared, governed memory, like the questions a new colleague asks and the team wiki that grows from the answers.

1. **Collect.** While they work, assistants leave short notes ("this key is not unique") and questions ("which table is the official one?"). A person's identity is never stored with them, only a role.
2. **Check.** Each candidate fact is tested automatically. Is it well formed? Does a check query confirm it? Does it fix a practice task without breaking others?
3. **Approve.** A person approves the exact content. If anything changes after approval, the approval no longer counts.
4. **Serve.** Approved facts go into a versioned release that every assistant reads through one MCP server. Any release can be rolled back, and any single fact can be stopped at once.

## What was built

A working prototype on a laptop. It has a tiny fictional company's data with planted traps, the memory and its checks, an MCP server that Claude Code connects to, and a measurement harness. The measurement runs real Claude Sonnet 5.5 sessions on tasks the system never trained on (held-out tasks), with and without the memory. 269 automated tests pass. Agents built it under one orchestrator, and every result was checked against the run records.

## What we found

| Run | What it tested | Result |
|---|---|---|
| [Run 1b](RUN-1B.md), 41 sessions | Can the memory learn from what assistants claim? | It learned 3 correct facts and no false ones, but **no gain**: 15 of 18 held-out sessions passed both with and without the memory. Those 3 facts were things the assistant could already work out from the data. What it missed (a unit, a replaced table) showed up only as questions nobody answered. |
| [Headroom check](HEADROOM-1C.md), 10 sessions | On harder data, whose rules the data cannot reveal, how does the assistant do alone? | **1 of 10** tasks right. It asked about 5 of the 6 hidden rules. |
| [Run 1c](RUN-1C.md), 97 sessions | When someone answers the assistants' questions, do they do better? | Alone: **1 of 30** sessions right. With the answers: **24 of 30**. 8 of 10 tasks went from wrong to right, and none got worse (threshold set beforehand: 4). |

**The main finding:** the valuable knowledge is in people's heads, and assistants rarely state it. In run 1c, not one practice session wrote a note. But they reliably *ask* for it. Collecting their questions, having a person answer them and serving the answers to every assistant turned a 1-in-10 assistant into an 8-in-10 one on this data.

**Limits, stated plainly:**
- **A best case.** The answers came from the orchestrator, which already knew the right answers, so 24 of 30 is what correct answers *can* do, not what a busy expert will do.
- **Unasked questions stay unfixed.** The two tasks that stayed wrong depend on a rule no assistant asked about.
- **Narrow conditions.** One small fictional dataset, one model and one client version.
- **No Databricks platform involved yet.** That is phase 2.

The four test runs (pilot, run 1b, headroom check, run 1c) cost about $8 at list price for 153 sessions, on a subscription.

## What to take into a real system

1. **Treat assistants' questions as the main signal.** Log every "I could not find …" with its subject, and route recurring ones to the data's owners. Notes and claims from assistants are a bonus, not the engine.
2. **Keep a person in the loop, bound to content.** An answer is a proposal: it is checked, approved as exact content, published as a versioned release, and can be rolled back. Never write straight into what agents read.
3. **Measure before building more.** Run held-out tasks with no help first. If the assistant already passes them, the memory cannot show value there. Fix the success threshold before the run.
4. **Plan for unasked questions.** Some rules never come up as questions. Seed the memory with known pitfalls from the data owners, and track which planted or known issues were never asked about.
5. **Privacy first.** Store usage at team level, not per person. Record roles, not names. Go through the steps in `design/R1-privacy-rules.md` (coordinating repository) with the data protection officer before switching anything on.
6. **Check the client's preview.** In Claude Code's manual mode, the analyst saw each note before it was sent, even with the tool pre-approved. In auto mode no prompt was seen, so managed settings must decide that mode.

The design, including the step-by-step blueprint for a real workspace, is `design/DESIGN.md` in the coordinating repository (§8, "The work blueprint").
