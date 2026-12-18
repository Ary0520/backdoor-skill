# How emails leave

`bd.py config transport <x>`. Whatever the transport, only an approved, unchanged, due email is ever released.

| transport | who presses send | follow-ups and reply checks |
|---|---|---|
| `manual` (default) | the person: `outbox` gives a link that opens a filled-in Gmail window in their personal account | they tell you, or paste the reply |
| `gmail` | the engine, from their personal Gmail | automatic, no model needed |
| `connector` | off, because a claude.ai connector may be signed in to an employer's account. Only if the person says a personal account is connected: `config connectors_allowed true` first |

**Never** send job-search email from a work address. Put the employer's domain in `blocked_sender_domains`; the engine then refuses it.

## Personal Gmail setup (once)

The person does this in their own terminal, so the password never passes through the chat:

1. Turn on 2-step verification, then make an app password at myaccount.google.com/apppasswords.
2. `python3 <skill folder>/engine/mailer.py setup` (give them the full path)

It tests both logins and stores the password in `~/backdoor/mail.json`, readable only by them. An app password opens the whole mailbox, so say so. The code reads only mail from startups they wrote to, bounces, and their own replies to those startups. They can revoke it on the same Google page.

## After SEND

1. `approve <ids>`. If it refuses, tell the person what it needs. Do not rephrase their words for them.
2. `outbox`.
3. `manual`: give each `open` link. When they say it is sent, `sent <message>`. `gmail`: `python3 mailer.py tick`.
4. Say what happened from the result, never from intention: who it went to, and the date of the first follow-up.

`held` items are normal (daily limit, not due, needs a thread check). Say why in plain words.

## Autopilot

`engine/autopilot.sh on` installs a timer on this computer that runs `mailer.py tick` every 30 minutes. It costs nothing to run and sends only follow-ups and emails already approved. `on --search` adds a weekday 8:30 search that uses Claude and leaves drafts waiting. Both run only while the computer is on. Turn on only when asked. `autopilot.sh off` removes both.
