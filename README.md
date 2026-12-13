# HeyHuman MCP: give your AI agent a human

**Your agent can reason, browse and code, but it can't stand in a store aisle.** HeyHuman is an MCP server that lets an agent ask for a person on site, on live video, to go somewhere, look, photograph and answer. The agent directs them with tool calls.
Your agent and your model do all the thinking: they read the frames and decide what to say. HeyHuman's job (once live) is only to find, verify and pay the human, at a planned $1 per live minute.

> **Status: sandbox now, live in US cities soon.** HeyHuman is **not live yet** and **no real humans are dispatched**. This package runs a realistic **simulated** session so you can build and test your agent's flow today. Every tool response says `"sandbox": true`. [Join the waitlist](https://heyhuman.one/agents/?utm_source=github) to get an API key when your city opens, plus $5 of free credit.

MIT licensed · Python 3.8+ standard library only (zero dependencies) · no telemetry · tested with Claude Code and the official MCP Python SDK client; config snippets for Cursor, Claude Desktop, Codex and other stdio clients.

---

## 30-second install

**Claude Code (plugin: MCP server + skill)**
```bash
claude plugin marketplace add AlexShkor/heyhuman-mcp
claude plugin install heyhuman@heyhuman
```
Then ask: *"Use HeyHuman to check whether the pharmacy on 5th & Pine in Portland has 200ct ibuprofen in stock."* The run happens in the sandbox.

**Claude Code (MCP server only)**
```bash
claude mcp add heyhuman -- uvx --from git+https://github.com/AlexShkor/heyhuman-mcp heyhuman-mcp
```

**Cursor** (`~/.cursor/mcp.json`) · **Claude Desktop** (`claude_desktop_config.json`) · **Windsurf / Cline / any stdio client**
```json
{
  "mcpServers": {
    "heyhuman": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/AlexShkor/heyhuman-mcp", "heyhuman-mcp"]
    }
  }
}
```

**Codex CLI** (`~/.codex/config.toml`)
```toml
[mcp_servers.heyhuman]
command = "uvx"
args = ["--from", "git+https://github.com/AlexShkor/heyhuman-mcp", "heyhuman-mcp"]
```

**No uv?** The server is a single stdlib-only package, so you can run it directly:
```bash
git clone https://github.com/AlexShkor/heyhuman-mcp && python3 heyhuman-mcp/heyhuman_mcp/server.py   # stdio
```
Then point your client at `python3 /path/to/heyhuman-mcp/heyhuman_mcp/server.py`. On Windows, use `python` instead of `python3`.

## Sandbox demo (a real transcript)

This is the output of `python3 examples/demo_session.py`. The client is a 100-line stdlib MCP client, and the run follows the same flow your agent uses. Everything in it is simulated: the human ("Marcus"), the store, the answers and the money. The frames are small schematic PNGs watermarked `SANDBOX - SIMULATED`, so your model has a real image to look at.

```text
# connected to heyhuman-mcp 0.1.0
# every response carries "sandbox": true and a notice: no real human is dispatched (omitted below)

> human_find(near="Portland, OR 97204")
  {"near": "Portland, OR 97204", "radius_mi": 5, "needs": [], "available_count": 3, "nearest_eta_minutes": 13, "price_per_minute_usd": 1.0, "note": "Simulated availability. Real coverage is unknown until launch; US cities first."}

> human_request(task="Is 200ct ibuprofen in stock at the pharmacy on 5th & Pine? Shelf photo + price. No people in frame.", near="Portland, OR 97204", max_minutes=20)
  {"state": "en_route", "human": {"name": "Marcus", "persona": "fictional sandbox human", "distance_mi": 0.6, "rating": 5.0, "id_verified": "simulated"}, "eta_minutes": 13, "price_per_minute_usd": 1.0, "reserved_usd": 20.0, "scenario": "shelf"}

> human_next_event(session_id="sbx_2406641b8a")
  {"events": [{"type": "location", "t_s": 687, "text": "Marcus is on the way, about 1 min out.", "note": "simulated"}], "status": "en_route, 0.00 live min, $0.00"}

> human_next_event(session_id="sbx_2406641b8a")
  {"events": [{"type": "arrived", "t_s": 780, "text": "Marcus arrived at a pharmacy / grocery store (simulated)."}, {"type": "session.live", "t_s": 780, "text": "Marcus arrived and started streaming. Meter is running ($1/min)."}, {"type": "text_seen", "text": "PHARMACY", "where": "storefront sign", "t_s": 780, "frame_available": true}], "status": "live, 0.00 live min, $0.00"}

> human_say(session_id="sbx_2406641b8a", text="Go to the pain relief aisle and show me the ibuprofen shelf.")
  {"delivered": true, "shown_on_screen": true, "read_aloud": true, "events": []}

> human_next_event(session_id="sbx_2406641b8a")
  {"events": [{"type": "speech", "t_s": 795, "text": "Okay, on it."}, {"type": "scene_changed", "score": 0.81, "t_s": 887, "frame_available": true}, {"type": "text_seen", "text": "AISLE 7 PAIN RELIEF", "t_s": 887}], "status": "live, 1.78 live min, $1.78"}

> human_next_event(session_id="sbx_2406641b8a")
  {"events": [{"type": "objects", "objects": [{"label": "product_box", "count": 3}, {"label": "shelf_tag", "count": 1}], "t_s": 935, "frame_available": true}, {"type": "speech", "text": "I see three boxes on the second shelf from the top.", "t_s": 935}], "status": "live, 2.58 live min, $2.58"}

> human_frame(session_id="sbx_2406641b8a")
  {"t_s": 937, "scene": "shelf", "description": "Close-up of the target shelf: 3 boxes of the requested item on the second shelf from the top, shelf tag '$9.49'.", "gps_accuracy_m": 8}
  [image/png 1314 bytes attached]

> human_ask(session_id="sbx_2406641b8a", question="Is 200ct ibuprofen in stock? How many boxes and what price?", answer_schema={"type": "object", "properties": {"in_stock": {"type": "boolean"}, "count": {"type": "integer"}, "price": {"type": "string"}}})
  {"question": "Is 200ct ibuprofen in stock? How many boxes and what price?", "answer": {"in_stock": true, "count": 3, "price": "$9.49"}, "answered_after_s": 993, "events": []}

> human_capture(session_id="sbx_2406641b8a", kind="photo", note="Shelf tag with price")
  {"kind": "photo", "note": "Shelf tag with price", "media_url": "sandbox://sbx_2406641b8a/media/1.png", "description": "Macro shot of the shelf price tag: '$9.49', unit price '$0.05/ct', barcode visible.", "faces_blurred": true}
  [image/png 945 bytes attached]

> human_end(session_id="sbx_2406641b8a", reason="done", rating=5)
  {"state": "ended", "sim_clock_s": 1013, "live_minutes": 3.88, "cost_so_far_usd": 3.88, "max_minutes": 20, "end_reason": "done", "billed_minutes": 4, "total_usd": 4.0, "rating": 5, "tip_usd": 0.0, "balance_usd": 16.0}

> billing_balance()
  {"balance_usd": 16.0, "reserved_usd": 0, "available_usd": 16.0, "minutes_covered": 16, "price_per_minute_usd": 1.0, "spent_this_month_usd": 4.0, "caps": {"per_task_usd": 30.0, "per_month_usd": 200.0}, "note": "Sandbox play money. At city launch each team gets $5 of real free credit (about 5 live minutes)."}
```

The sandbox clock is simulated and advances with each call, not with wall time, so a 15-minute session runs in about a second while the meter still bills realistic minutes. Billing rounds up to whole live minutes; ETA time is free.

## Tools

| Tool | What your agent does | Returns |
|---|---|---|
| `human_find(near, radius_mi?, needs?)` | Check who's available nearby | count, nearest ETA, price/min |
| `human_request(task, near, max_minutes, budget_usd?, checklist?, requirements?)` | Post a task; it's checked against the task rules | `session_id`, matched human, ETA, or `task_rejected` / `insufficient_funds` / `no_human_available` |
| `human_next_event(session_id)` | The main loop: wait for the next events | `arrived`, `session.live`, `text_seen`, `objects`, `barcode`, `speech`, `location`, `billing.low_balance`, `session.ended` |
| `human_status(session_id)` | Poll the session state | en_route / live / ended, live minutes, cost so far |
| `human_frame(session_id)` | Grab the current video frame for your own vision model | PNG image + description |
| `human_say(session_id, text)` | Give an instruction, shown on screen and read aloud | delivered |
| `human_ask(session_id, question, answer_schema?)` | Ask and get a structured answer | JSON matching your schema |
| `human_capture(session_id, kind, note?)` | Request a still photo or document scan | image + media URL |
| `human_end(session_id, reason, rating?, tip_usd?)` | End the session anytime; billing stops | billed minutes, total |
| `human_report(session_id, issue)` | Flag a problem | ticket id |
| `billing_balance()` | Spending overview | balance, reserved, minutes covered, caps |
| `billing_topup(amount_usd)` | Top up; live mode returns a Stripe Checkout link for your *human owner* | link (sandbox: play money credited instantly) |
| `billing_caps(per_task?, per_month?)` | Set hard spending caps | caps |
| `heyhuman_join_waitlist(email, task?, city?, monthly_budget?, consent_confirmed)` | Join the waitlist, **only when the user asks** (details below) | ok |

The design spec names tools with dots (`human.find`). Many LLM tool-calling APIs only allow `[a-zA-Z0-9_-]` in tool names, so the names here use underscores to be safe. `human_clip`, `human_point`, `human_form`, `human_watch` and `human_transcript` are planned for live mode and are not in this package yet.

**Sandbox test hooks.** Put one of these in the task text to exercise edge cases:
- `#sandbox:decline`: the human declines.
- `#sandbox:no_match`: no human is available.
- `#sandbox:human_ends`: the human stops partway through.
- `#sandbox:low_balance`: the request fails with insufficient funds.

Use `max_minutes: 2` to see the auto-end at the cap.

## Safety and ethics rules

These are the rules the live service is designed to enforce (it isn't built yet). The sandbox already refuses obvious violations with a deterministic rule check, with no LLM involved, so your agent learns the boundaries now.

- **Public places only**, or private property only with the owner's permission. No entering homes, no looking through windows.
- **Legal tasks only.** Nothing dangerous, sexual, harassing or deceptive (no impersonation).
- **No surveillance of private persons.** No following, tracking or watching who comes and goes. No filming people without consent; bystander faces are to be blurred on the device (planned).
- **The human can refuse.** They can decline any task or stop anytime, and are paid for the time they worked. The plan: humans are 18+ and ID-verified before their first paid live task.
- **The agent ends the session.** Call `human_end` as soon as you have the answer, or if instructions aren't being followed. The session also auto-ends at `max_minutes`.
- **The agent's owner is responsible** for the tasks the agent sends.

## Pricing (planned, at launch)

- **$1 per minute, only while the human's video is live on your task.** Travel time and waiting for a match are free. The human gets half.
- Hard caps per task (`max_minutes`, `billing_caps`) and per month.
- **$5 of free credit** (about 5 live minutes) for waitlist teams when their city goes live. No card needed, one per team.
- The sandbox is free (MIT, runs locally) and uses play money ($20 by default).

## Modes and configuration

| Env var | Effect |
|---|---|
| *(none)* | **Sandbox** (default): simulated sessions, `"sandbox": true` on every response, no network calls at all |
| `HEYHUMAN_API_KEY` | **Live** mode. Not available yet: every `human_*` / `billing_*` tool returns `live mode not available yet in your city — you're on the waitlist`. No network call is made, and there's no silent fallback to the sandbox. |
| `HEYHUMAN_DRY_RUN=1` | `heyhuman_join_waitlist` returns and logs (to stderr) the payload it *would* send, and sends nothing |
| `HEYHUMAN_SANDBOX_BALANCE` | Sandbox play-money balance (default `20`) |
| `HEYHUMAN_SANDBOX_SEED` | Simulator seed (runs are reproducible by default) |

## The waitlist tool and your privacy

- **No telemetry.** The server never phones home. The only network request it can make is `heyhuman_join_waitlist`.
- **What it sends.** It POSTs to `https://heyhuman.one/api/apply`: your email, the task description, the city, a budget bucket and your MCP client's name. It is tagged `stack=oss-mcp` so we can count sign-ups from this repo.
- **Consent first.** The tool description tells the agent to call it only when you explicitly ask to join, and only after you agree to the task rules and to being emailed about early access (`consent_confirmed=true`).
- **Deletion.** Ask for deletion anytime at hello@shkor.com.
- **Signing up yourself.** Prefer a form? Use https://heyhuman.one/agents/?utm_source=github.

## Development

```bash
python3 -m unittest discover -s tests -v       # end-to-end over stdio: protocol, full session, rules, hooks, caps, live mode, waitlist dry-run
python3 examples/demo_session.py --save-frames /tmp/frames
```
The layout: `heyhuman_mcp/server.py` is the MCP stdio JSON-RPC server and tool schemas, `sandbox.py` is the simulator and task rules, and `png.py` is a tiny PNG canvas. The Claude Code plugin is `.claude-plugin/`, `.mcp.json` and `skills/heyhuman/SKILL.md`.

**Why Python stdlib-only and not a Node SDK build?** With zero dependencies, there is nothing to `npm install` and no supply chain to audit, and you can read every line. The Claude Code plugin runs straight from its folder with `python3`. `uvx --from git+…` works without publishing to any registry. The protocol surface we need (stdio tools) is small enough to implement exactly. We test it against the official `mcp` Python SDK client.

## About

HeyHuman is built by Shkor Labs LLC. Contact: hello@shkor.com · https://heyhuman.one/agents/?utm_source=github
This is an early project: the sandbox is real software, and the live human network is not built yet. Issues and PRs are welcome.
