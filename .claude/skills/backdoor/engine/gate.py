#!/usr/bin/env python3
"""Hooks that live only while the skill is in use.

prompt: writes down what the user types, so an approval can be traced to their own words.
stop:   keeps what was really displayed, so nobody approves an email they only saw a summary of.
tool:   stops company connectors, and stops any email to a founder that is not an approved draft, word for word.
"""
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import bd
import store

# Text that reaches the same hook without the user typing it: agent reports, background notices, scheduled prompts.
NOT_TYPED = re.compile(r"<task-notification|<agent-message|<system-reminder|\[SYSTEM NOTIFICATION|NOT USER INPUT|\[Subagent|<command-name>|<teammate-message|<cross-session", re.I)
OWN_FILES = re.compile(r"backdoor\.db|gate\.py|BACKDOOR_NOW|mail\.json")


def decide(decision, why):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": "Backdoor: " + why}}))
    sys.exit(0)


def on_prompt(d):
    text = d.get("prompt") or ""
    if not text.strip() or NOT_TYPED.search(text) or d.get("agent_id"):
        return
    db = store.connect()
    db.execute("insert into utterances(at,source,text) values(?,?,?)", (store.iso(), "typed", text[:4000]))


def on_stop(d):
    """Keep what the user was actually shown. If drafts were pulled up this turn but only described, send the reply back once."""
    text = d.get("last_assistant_message") or ""
    db = store.connect()
    if text:
        db.execute("insert into displayed(at,text) values(?,?)", (store.iso(), text))
    last = db.execute("select max(at) t from utterances").fetchone()["t"] or ""
    pulled = {r["batch"] for r in db.execute("select distinct batch from messages where status='shown' and shown_at>?", (last,))}
    missing = sorted(b for b in pulled if not bd.seen_in_full(db, b))
    if missing and not d.get("stop_hook_active"):
        print(json.dumps({"decision": "block", "reason": "The user has not seen the full text of draft " + ", ".join(map(str, missing)) +
                          ". Reply again with the card from `bd show` pasted exactly, every email and follow-up in full. A summary cannot be approved."}))


def on_tool(d):
    tool, ti = d.get("tool_name") or "", d.get("tool_input") or {}
    if tool == "Bash":
        if OWN_FILES.search(ti.get("command") or ""):
            decide("deny", "the database, the approval log, the clock and the mail password are off limits. Use bd.py commands")
        return
    if not tool.startswith("mcp__claude_ai_"):
        return
    db = store.connect()
    c = store.cfg(db)
    if not c["connectors_allowed"]:
        decide("deny", "claude.ai connectors are off here, since they may be signed in to a work account. Nothing goes through them")
    if "Gmail" not in tool or not re.search(r"__(send_message|reply|forward|create_draft|update_draft)$", tool):
        return
    if c["dry_run"]:
        decide("deny", "dry run is on")
    to = [x.lower() for k in ("to", "cc", "bcc") for x in ti.get(k) or []]
    known = {r["email"] for r in db.execute("select email from contacts")}
    domains = {r["domain"] for r in db.execute("select domain from companies where domain is not null")}
    ours = any(x in known or bd.S.root_domain(x.split("@")[-1]) in domains for x in to)
    if not ours:
        decide("ask", "this email is not part of the job search. Send it?")
    if not tool.endswith("send_message") or ti.get("draftId"):
        decide("deny", "emails to founders go through send_message with to, subject and body from the outbox")
    if len(to) != 1 or ti.get("htmlBody") or ti.get("includeSignature"):
        decide("deny", "one recipient, plain text, no extra signature: send exactly what was approved")
    h = bd.digest(to[0], ti.get("subject"), ti.get("body"))
    m = db.execute("select * from messages where hash=? and status='approved'", (h,)).fetchone()
    if not m:
        decide("deny", "this is not an approved draft, word for word. Show it, wait for SEND, approve it, then send what outbox returns")
    why = bd.blocked(db, m)
    if why:
        decide("deny", why)
    if ti.get("attachments") and not m["attach"]:
        decide("deny", "this draft was approved without an attachment")


def main():
    try:
        d = json.load(sys.stdin)
    except ValueError:
        d = {}
    try:
        {"prompt": on_prompt, "stop": on_stop}.get((sys.argv[1:] or [""])[0], on_tool)(d)
    except SystemExit:
        raise
    except Exception as e:
        # A broken gate must not become an open gate.
        if sys.argv[1:] == ["tool"] and (d.get("tool_name") or "").startswith("mcp__"):
            decide("deny", f"the send check failed ({type(e).__name__}); nothing was sent")


if __name__ == "__main__":
    main()
