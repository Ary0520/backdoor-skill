#!/usr/bin/env python3
"""A personal Gmail, by app password. No model involved, so follow-ups and reply checks can run on a timer.

  setup   asks for the address and app password in a terminal, tests both, stores them in ~/backdoor/mail.json (0600)
  check   reads only the threads we started, plus mail from those startups' domains and bounces
  tick    check, then send whatever is approved and due
"""
import email
import email.policy
import email.utils
import getpass
import imaplib
import json
import os
import pathlib
import re
import smtplib
import subprocess
import sys
from email.message import EmailMessage

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import bd
import store

CRED = store.HOME / "mail.json"


def creds():
    if not CRED.exists():
        raise bd.Refuse("personal Gmail is not set up: run `python3 mailer.py setup` in a terminal")
    c = json.loads(CRED.read_text())
    return c["address"], c["app_password"]


def setup(db):
    addr = input("Personal Gmail address: ").strip().lower()
    if addr.split("@")[-1] in store.cfg(db, "blocked_sender_domains"):
        raise bd.Refuse("that is a work address")
    pw = getpass.getpass("App password (myaccount.google.com/apppasswords): ").replace(" ", "")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(addr, pw)
    m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
    m.login(addr, pw)
    m.logout()
    fd = os.open(CRED, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(dict(address=addr, app_password=pw), f)
    store.set_cfg(db, "sender", addr)
    store.set_cfg(db, "transport", "gmail")
    print("Both logins work. Emails will go from", addr)


def build(db, m, sender):
    f = bd.full(db, m)
    msg = EmailMessage(policy=email.policy.SMTP)
    msg["From"] = email.utils.formataddr((store.cfg(db, "sign_name"), sender))
    msg["To"] = f["to"]
    msg["Subject"] = f["subject"]
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=sender.split("@")[1])
    body = f["body"]
    if m["seq"] > 0:
        past = db.execute("select * from messages where company_id=? and status='sent' order by id", (m["company_id"],)).fetchall()
        heard = [json.loads(r["data"])["id"] for r in db.execute("select data from events where company_id=? and kind='inbound' order by id", (m["company_id"],))]
        chain = [p["gmail_id"] for p in past] + [h for h in heard if h.startswith("<")]
        if not chain:
            raise bd.Refuse("no earlier email to reply to")
        msg["In-Reply-To"] = chain[-1]
        msg["References"] = " ".join(chain)
        if m["seq"] < 9:
            first = bd.full(db, past[0])["body"]
            body += f"\n\nOn {store.parse(past[0]['sent_at']).strftime('%a, %d %b %Y')}, {store.cfg(db, 'sign_name')} wrote:\n" + "\n".join("> " + x for x in first.splitlines())
    msg.set_content(body)
    if m["attach"]:
        p = pathlib.Path(store.cfg(db, "resume_path")).expanduser()
        if not p.is_file():
            raise bd.Refuse("the resume to attach is missing")
        kind = {"pdf": ("application", "pdf")}.get(p.suffix[1:].lower(), ("application", "octet-stream"))
        msg.add_attachment(p.read_bytes(), maintype=kind[0], subtype=kind[1], filename=p.name)
    return msg


def send_due(db, smtp=smtplib.SMTP_SSL):
    if store.cfg(db, "transport") != "gmail":
        raise bd.Refuse("transport is not gmail")
    addr, pw = creds()
    if addr != store.cfg(db, "sender"):
        raise bd.Refuse("the saved Gmail is not the sender in settings")
    sent, held = [], []
    for m in bd.due(db):
        why = "dry run" if store.cfg(db, "dry_run") else bd.blocked(db, m)     # re-checked per email: the daily count moves
        name = bd.company(db, m["company_id"])["name"]
        if why:
            held.append(dict(company=name, why=why))
            continue
        msg = build(db, m, addr)
        with smtp("smtp.gmail.com", 465, timeout=30) as s:
            s.login(addr, pw)
            s.send_message(msg)
        thread = m["thread_id"] or msg["Message-ID"]
        nxt = bd.mark_sent(db, m["id"], msg["Message-ID"], thread)
        sent.append(dict(company=name, seq=m["seq"], next_followup=nxt))
    return dict(sent=sent, held=held)


def plain(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    if not part:
        return ""
    t = part.get_content()
    t = bd.S.text_of(t) if part.get_content_type() == "text/html" else t
    return re.split(r"\n\s*(?:On .{5,120} wrote:|-{3,} ?Original Message)", t)[0].strip()


def check(db, imap=imaplib.IMAP4_SSL):
    addr, pw = creds()
    im = imap("imap.gmail.com", timeout=60)
    im.login(addr, pw)
    boxes = {}
    for line in im.list()[1]:
        s = line.decode()
        for flag in ("\\All", "\\Junk"):
            if flag in s:
                boxes[flag] = re.search(r'"([^"]+)"\s*$|(\S+)$', s).group(0).strip()
    found = []

    def fetch(box, query):
        im.select(box, readonly=True)
        ok, data = im.search(None, "X-GM-RAW", '"' + query.replace("\\", "\\\\").replace('"', '\\"') + '"')
        got = []
        for n in (data[0] or b"").split()[-20:]:
            ok, d = im.fetch(n, "(BODY.PEEK[])")
            raw = next((x[1] for x in d if isinstance(x, tuple)), None)
            if raw:
                msg = email.message_from_bytes(raw, policy=email.policy.default)
                got.append(dict(id=str(msg["Message-ID"] or "").strip(), **{"from": str(msg["From"] or "")}, date=str(msg["Date"] or ""), subject=str(msg["Subject"] or ""),
                                refs=f"{msg['In-Reply-To'] or ''} {msg['References'] or ''}", raw_text=raw.decode("utf-8", "replace"), body=plain(msg)))
        return got
    for t in bd.threads(db):
        ids = [r["gmail_id"] for r in db.execute("select gmail_id from messages where company_id=? and status='sent'", (t["company_id"],))]
        since = store.parse(t["last_sent"]).strftime("%Y/%m/%d")
        q = f"from:{t['domain']} newer_than:60d"
        msgs = fetch(boxes["\\All"], q) + (fetch(boxes["\\Junk"], q) if "\\Junk" in boxes else [])
        msgs += [m for m in fetch(boxes["\\All"], f"from:(mailer-daemon OR postmaster) after:{since}") if t["email"] in m["raw_text"].lower()]
        msgs += [m for m in fetch(boxes["\\All"], f"from:me to:{t['domain']} after:{since}") if any(i in m["refs"] for i in ids)]
        uniq = {m["id"]: m for m in msgs if m["id"]}
        found.append(bd.sync(db, dict(thread_id=t["thread_id"], company_id=t["company_id"], domain=t["domain"], messages=list(uniq.values()))))
    im.logout()
    return [f for f in found if f["news"]]


def alert(news):
    """A line in alerts.log, and a desktop notice when there is one. The reply itself is already in the user's inbox."""
    lines = [f"{n['company']}: {x['kind']}" for n in news for x in n["news"] if x["kind"] in ("reply", "bounce")]
    if not lines:
        return
    with open(store.HOME / "alerts.log", "a") as f:
        f.writelines(f"{store.iso()} {x}\n" for x in lines)
    for cmd in (["notify-send", "Backdoor", "\n".join(lines)],):
        try:
            subprocess.run(cmd, timeout=10, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            pass


def main():
    db = store.connect()
    try:
        what = (sys.argv[1:] or ["tick"])[0]
        if what == "setup":
            return setup(db)
        news = check(db)
        alert(news)
        bd.out(dict(news=news, **(send_due(db) if what == "tick" else {})))
    except bd.Refuse as e:
        bd.out(dict(refused=str(e)))
        sys.exit(2)


if __name__ == "__main__":
    main()
