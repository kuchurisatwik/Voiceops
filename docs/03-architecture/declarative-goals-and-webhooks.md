# Declarative goals and webhook tools

How a tenant gives an agent a new job without a code change (2026-09-06). A role is a persona
prompt, a knowledge base, one or more **goals declared as data**, and the **tools** those goals
call. The conversation engine runs every goal the same way: collect the slots one question at a
time, confirm, act through the Tool Gateway, close.

**In the console this is Agents → Jobs.** Pick the business type and the jobs that fit are
installed, working, with nothing to connect; or pick a single ready-made job and change anything.
The rest of this document is the shape underneath, for the API, for scripted setups, and for
writing new templates and packs.

**A job never needs an integration to start working.** Its action tool is either a ``record`` tool
(what the caller asked for is kept in VoiceOps and listed under Requests) or a ``webhook`` tool
(the tenant's own system). Both hand the agent a ``{reference}`` to read back, so switching from
one to the other changes nothing the caller hears.

## 1. Declaring a goal

Goals live in the agent version's `workflow` JSON (`PUT /v1/agents/{id}/config`, field
`workflow`). The built-in receptionist goals (book, reschedule, cancel, lead, FAQ, transfer) stay
available; declared goals are added next to them and `goal` may name one as the primary goal.

```json
{
  "goal": "take_order",
  "profile": "Biryani House, Kondapur. Open 11 AM to 11 PM. Delivery within 5 km.",
  "goals": [
    {
      "name": "take_order",
      "intents": ["order", "ऑर्डर", "ఆర్డర్"],
      "slots": [
        {"name": "items", "type": "text",
         "question": {"en-IN": "What would you like to order?",
                      "hi-IN": "आप क्या ऑर्डर करना चाहेंगे?",
                      "te-IN": "మీరు ఏమి ఆర్డర్ చేయాలనుకుంటున్నారు?"}},
        {"name": "quantity", "type": "number", "question": {"en-IN": "How many?"}},
        {"name": "payment", "type": "choice",
         "options": {"cash": ["cash", "नकद"], "UPI": ["upi", "gpay", "phonepe"]},
         "question": {"en-IN": "Cash or UPI?"}},
        {"name": "address", "type": "address", "question": {"en-IN": "Where should we deliver?"}},
        {"name": "phone", "type": "phone"},
        {"name": "notes", "type": "text", "required": false}
      ],
      "confirm": {"en-IN": "So that's {quantity} {items} to {address}, paying by {payment}. Shall I place it?"},
      "action": {
        "tool": "create_order",
        "args": {"items": "{items}", "qty": "{quantity}", "deliver_to": "{address}",
                 "pay": "{payment}", "phone": "{phone}"}
      },
      "success": {"en-IN": "Done. Order {order_id} is on its way in about 40 minutes."},
      "confirm_before_action": true,
      "close_after_goal": true,
      "escalation": {"max_failed_attempts": 3, "max_asks_per_slot": 3}
    }
  ]
}
```

| Key | Meaning |
|---|---|
| `name` | Goal id (letters, digits, underscores). Also the intent name in `intent.detected`. |
| `intents` | Lower-cased substrings that start the goal, in any language. A request for a person or "repeat" still wins. |
| `slots[].type` | `date`, `time`, `phone`, `name`, `service`, `booking_id` reuse the receptionist's extractors and default questions; `number`, `pincode`, `choice`, `text` / `address` are handled by `typed_slots.py`. Free text is captured only as the answer to its own question. |
| `slots[].question` | Per language; a bare string means English. Missing languages fall back to English, then to a generic "Could you tell me the {field}?" line. |
| `slots[].options` | For `choice`: `{"value": ["synonym", ...]}` or a plain list. The stored value is the key. |
| `confirm` | Template read before acting; `{slot}` placeholders are filled with the spoken form (dates, times and phone numbers are read naturally). Absent: a generic "Let me confirm: ..." line. A "no" asks which detail to change, merges the correction and confirms again. |
| `action.tool` | The tool definition name to call (any kind: calendar, webhook...). Absent: the goal completes once the slots are collected. |
| `action.args` | Tool argument -> template with raw slot values. Absent: every slot is passed by name. |
| `success` | Template spoken after a successful action; the tool's output fields are available too (`{order_id}`). |

Everything else behaves as for the built-in goals: one question per turn, progress-aware
re-asks, three unanswered asks then a hand-over, one automatic retry of a failed action then a
hand-over, `goal.result` at the end of the call, endpointing patience while digits are dictated.

## 2. Webhook tools

A tool definition of kind `webhook` (Console: Tools, kind Webhook) calls the tenant's own system.
`config_json`:

```json
{"url": "https://orders.example.com/voiceops", "secret": "shared-secret", "method": "POST",
 "headers": {"X-Tenant": "abc"}, "response_map": "data.id", "timeout_ms": 2000}
```

Request: `POST` with JSON `{"tool", "arguments", "call_id", "organization_id", "idempotency_key",
"timestamp"}` and headers `Content-Type: application/json`, `X-VoiceOps-Timestamp`,
`X-VoiceOps-Signature: sha256=<hex>` (HMAC-SHA256 of `"<timestamp>.<raw body>"` with `secret`,
the same scheme as the internal event channel), `Idempotency-Key`, plus any configured headers.

Response: a 2xx with a JSON object. The object is the tool's output (`ok` defaults to true);
`response_map` (`data.id`, `items.0.sku`) copies one field into `value`. A non-2xx status, a
non-JSON body, a response over 64 KB, plain `http` outside a local environment, or a private
host (loopback, RFC 1918, link-local, `.local`, `.internal`) fails the tool; a slow endpoint hits
the tool's `timeout_ms`. The gateway keeps validating the input schema, sanitising the output to
the declared schema, honouring idempotency keys (the engine's retry never hits the endpoint
twice) and writing the audit row and cost.

Verify on the receiving side: recompute the HMAC over `timestamp.body`, reject clock skew over
five minutes, and make the handler idempotent on `idempotency_key`.

## 3. Where the pieces are

- `apps/runtime/voiceops_runtime/conversation/goals.py`: `SlotSpec`, `GoalDefinition`,
  `goal_from_config`, `workflow_from_config`.
- `apps/runtime/voiceops_runtime/conversation/typed_slots.py`: number, PIN code, choice and text
  extraction.
- `apps/runtime/voiceops_runtime/conversation/engine.py`: `_custom_intent`, `_custom_hits`,
  `_question_for`, `_render`, the `fix_detail` step, the generic confirm and act paths.
- `apps/api/app/tools/handlers.py`: `RecordHandler`, `WebhookHandler`, `sign_webhook`, `read_path`.
- `apps/api/app/routers/requests.py` + `alembic/versions/0016_requests.py`: the tenant's inbox.
- `apps/api/app/roles/templates.json` + `app/role_templates.py` + `app/routers/roles.py`: the
  library and the endpoint the console reads.
- `apps/api/app/web/app.js`: the Jobs tab (`renderGoalsTab`, `jobEditor`, `saveWorkflow`).
- Tests: `apps/runtime/tests/test_declared_goals.py`, `apps/runtime/tests/test_role_templates.py`,
  `apps/api/tests/test_webhook_tool.py`, `apps/api/tests/test_record_tool.py`,
  `apps/api/tests/test_role_templates.py`, `apps/api/tests/test_demo_setup.py`.

Still to do for a full "role" experience: a model-assisted intent fallback for vocabularies
without trigger words, and outbound calling.

## 4. Fulfilment: keep it here, or send it to your system

| | `record` | `webhook` |
|---|---|---|
| Setup | none | URL + signing secret |
| Where it goes | the `requests` table, listed under Requests in the console | the tenant's endpoint |
| What the agent reads back | a generated reference, e.g. `ORD-K7MPQ` | the field named by `response_map` |
| Result the job sees | `{ok, recorded, reference, kind}` | the endpoint's JSON, plus `value` and `reference` |

The `record` tool's config is `{"kind": "order"}` (order, ticket, lead, callback...), which labels
the request and prefixes the reference. References avoid look-alike characters because they are
read out loud. The gateway's idempotency applies to both, so the engine's automatic retry never
records or posts anything twice.

`GET /v1/requests?status=new&kind=order&call_id=…` lists them newest first, tenant-scoped;
`PATCH /v1/requests/{id}` marks one done or reopens it. Each row keeps every field the job
collected, the caller's number and a link to the call.

## 5. Business types (packs)

`GET /v1/role-packs` serves `apps/api/app/roles/packs.json`: restaurant, service centre, sales
line and clinic. A pack names the templates it installs and the words that suggest it
(`match`). Rules a pack must obey, enforced by the runtime contract test:

- every job it names is a real template;
- none of them need an integration the tenant has not built (`needs_integration`);
- each one has a `record_kind`, so it can be fulfilled the moment it is installed.

Two places use them. The console's **Set it up for me** row recommends the pack whose words match
the agent's name and profile, and one click creates the `record` tools and writes the jobs. Demo
provisioning does the same automatically (`pack_jobs` in `demo_service`), so a restaurant demo can
take an order on its very first call while a clinic demo is left with the built-in jobs it already
has.

## 6. In the console

**Agents → Jobs** lists what the agent does: a built-in card (appointments, questions, messages,
transfer, always on) and one card per declared job, each showing its trigger words, what it
collects, which tool it calls and its completion rate. "Add a job" offers the template library and
a blank job.

The editor writes exactly the JSON above: the job name, trigger words, a row per slot (name, type,
required, and the question in English, Hindi and Telugu), the confirmation, the tool and its
argument mapping, and the closing line. The tool dropdown lists the tenant's tools and offers
**Connect a new webhook**, which creates the webhook tool (URL, signing secret, field to read
back) as part of saving the job. Saving writes the agent version's ``workflow`` through
``PUT /v1/agents/{id}/config`` and adds the tool to ``tool_names``; the worker picks it up within
its 30 s config cache.

The editor refuses configurations that cannot work: a job with no trigger words or no slots, a
slot with no question, a ``choice`` with no options, and an optional free-text slot (never asked
for, so never filled).

### The template library

``GET /v1/role-templates`` serves ``apps/api/app/roles/templates.json``: today **take an order**,
**check order status**, **capture a lead** and **raise a support ticket**. Each carries a label, a
summary, who it suits, the goal JSON in three languages, and the tool block (name, kind, the
sample response it should return) that drives the inline webhook form.

Adding a template is a JSON edit. ``apps/runtime/tests/test_role_templates.py`` reads that file
from the runtime side and fails the build unless every template parses into a runnable goal, uses
slot types this engine knows, asks its questions in all three languages, only uses placeholders
that can be filled, and reaches its tool when a caller answers every question.

## 7. Testing a role by hand

1. Run a receiver for the webhook, or point the tool at your real system:
   `apps/api/.venv/Scripts/python.exe scripts/webhook_echo.py --secret my-secret --port 8099`
   It verifies the signature, prints every request and answers with the fields the templates read
   back (`order_id`, `ticket_id`, `lead_id`, `status`, `eta_min`).
2. In the console, open the agent, go to **Jobs**, and either press the business type (installs
   working jobs immediately, kept in VoiceOps) or pick a single template and set the webhook URL
   and secret in the editor.
3. Press **Start call** on the demo page (a kept demo stays callable) or ring the agent's number,
   and say one of its trigger words. The agent asks for the rest, confirms, calls your endpoint,
   reads the answer back and says goodbye.
4. The call page shows the transcript, `intent.detected` and `goal.result`, and the tool execution
   with its latency; the receiver shows the signed request.

Scripted instead of clicking: `apps/api/scripts/apply_role.py --email … --password … --agent "Name"
--template order_taking --webhook-url … --secret … --test` attaches a template from the same
library and runs the tool once through the gateway. Without a microphone,
`apps/runtime/scripts/latency_probe.py --wav order.wav --demo-session <id>` plays a synthesised
caller into a demo (build the WAV with `make_probe_wav.py`).
