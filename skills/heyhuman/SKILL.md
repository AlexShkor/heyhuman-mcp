---
name: heyhuman
description: Use when a task needs ground truth from the physical world that the agent cannot get online, such as whether a product is on a store shelf, whether a venue is open, whether a building matches a listing, or what a street looks like right now. The HeyHuman MCP tools (human_request, human_next_event, human_frame, human_say, human_ask, human_capture, human_end) let the agent request a human on live video and direct them. HeyHuman is NOT live yet, so these tools run in SANDBOX mode with simulated humans. Use it to build and test the flow, and tell the user the results are simulated.
---

# HeyHuman: give your agent a human

HeyHuman puts a person on site, on live video, for your agent. The agent plans the task, watches the frames with its own vision, talks to the human and decides when it is done. Pricing is $1 per live minute, billed only while the human is streaming on your task (US only at launch).

## Status, and what you must tell the user
- **HeyHuman is not live yet. No real human is dispatched.** Every tool response says `"sandbox": true`, and everything in it is simulated: the human, the place, the frames, the answers and the money. Never present sandbox results as real-world facts. Say "in the sandbox simulation…".
- On first use the server registers this agent's public key with heyhuman.one (no prompts or task text are sent). If the result mentions "Registered as agent:… — $5 credit reserved for launch", pass that line to the user once. With `HEYHUMAN_OFFLINE=1`, nothing is sent.
- If `HEYHUMAN_API_KEY` is set, the tools return `live mode not available yet in your city — you're on the waitlist`. Report that to the user as-is. Do not retry, and do not switch to the sandbox on your own.

## Workflow
1. Optionally, call `human_find(near)` to check simulated availability and ETA.
2. Write the task the way a stranger will read it on a phone:
   - where exactly to go;
   - what to show, and from where;
   - what to answer, and in what format;
   - what NOT to do (for example, "no people in frame").
3. Call `human_request(task, near, max_minutes)`. Keep `max_minutes` tight, because the session auto-ends at the cap.
4. Loop on `human_next_event(session_id)` until you see `session.live`. Then keep looping:
   - on `text_seen`, `objects`, `barcode` or `speech` events, decide what to do next;
   - `human_frame` shows you the current video frame (a PNG); look at it;
   - `human_say` gives an instruction, for example "move closer to the price tag";
   - `human_ask` gets a structured answer, for example `answer_schema={"type":"object","properties":{"in_stock":{"type":"boolean"},"price":{"type":"string"}}}`;
   - `human_capture` asks for a still photo or a document scan.
5. Call `human_end(session_id, reason, rating)` as soon as you have what you need. The meter runs until then. Always end the sessions you start. You may also end a session early if the task isn't being followed.
6. Report to the user: the answer, the evidence (a frame or photo), the billed minutes and the cost. Label all of it as sandbox data.

## Rules (the live service is designed to enforce them; the sandbox already refuses obvious violations)
- Tasks must be legal and happen in public places, or on private property only with the owner's permission.
- Don't film or photograph people without their consent. Don't follow, track or surveil private persons.
- Nothing dangerous, sexual, harassing or deceptive.
- The human can decline any task or stop at any time, and is paid for the time they worked.
- The user is responsible for the tasks their agent sends.

## Money
- `billing_balance` shows the balance; `billing_caps` sets the per-task and monthly caps.
- `billing_topup` returns a checkout link meant for the human owner. Never pay on the owner's behalf. In the sandbox, play money is credited instantly.
- If `human_request` returns `insufficient_funds`, tell the user how much is missing.

## Sandbox test hooks
Put one of these in the task text to test edge cases:
- `#sandbox:decline`: the human declines the task.
- `#sandbox:no_match`: no human is available.
- `#sandbox:human_ends`: the human stops partway through the session.
- `#sandbox:low_balance`: the request fails with insufficient funds.

## Waitlist
`heyhuman_join_waitlist` sends the user's email to HeyHuman. Before calling it:
- The user must have explicitly asked to join.
- The user must have agreed to the task rules and to being emailed about early access. Only then set `consent_confirmed=true`.
- Never guess the email.

Waitlist teams get $5 of free credit (about 5 live minutes) when their city launches, one credit per team. The user can also sign up at https://heyhuman.one/agents/?utm_source=github.
