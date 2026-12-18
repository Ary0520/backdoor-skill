"""SQLite state. One file, owned by the user, under ~/backdoor (or $BACKDOOR_HOME)."""
import datetime as dt
import json
import os
import pathlib
import sqlite3

UTC = dt.timezone.utc
HOME = pathlib.Path(os.environ.get("BACKDOOR_HOME") or pathlib.Path.home() / "backdoor")

SCHEMA = """
create table if not exists config(key text primary key, value text);
create table if not exists facts(id integer primary key, kind text, text text not null, source text, status text default 'unconfirmed', created text);
create table if not exists rules(id integer primary key, slot text unique, kind text, text text not null, created text);
create table if not exists companies(id integer primary key, name text not null, domain text unique, one_liner text, stage text,
  team_size integer, location text, status text default 'candidate', origin text, created text, closed_reason text);
create table if not exists signals(id integer primary key, company text, domain text, kind text, title text, url text unique, date text,
  source text, payload text, pulled text);
create table if not exists seen(key text primary key, at text, verdict text);
create table if not exists matches(id integer primary key, company_id integer unique, score integer, parts text, why text, gap text, evidence text, run text, created text);
create table if not exists contacts(id integer primary key, company_id integer, name text, role text, email text, kind text, source_url text,
  given_by_user integer default 0, mx text, status text default 'active', created text, unique(company_id, email));
create table if not exists messages(id integer primary key, company_id integer, contact_id integer, batch integer, seq integer, subject text, body text,
  facts text, evidence text, attach integer default 0, status text default 'draft', hash text, shown_hash text, shown_at text, approved_by integer,
  due_at text, sent_at text, gmail_id text, thread_id text, created text);
create table if not exists utterances(id integer primary key, at text, source text, text text);
create table if not exists displayed(id integer primary key, at text, text text);
create table if not exists events(id integer primary key, at text, kind text, company_id integer, data text);
create table if not exists reach(domain text primary key, at text, best text, data text);
create table if not exists reminders(id integer primary key, due_at text, text text, company_id integer, done_at text);
"""

DEFAULTS = dict(daily_cap=10, followup_gaps=[4, 8], paused=False, sender="", transport="manual", connectors_allowed=False, blocked_sender_domains=[],
                general_inbox=False, attach_resume=False, resume_path="", sign_name="", sign_off="", region="both", stages=["pre-seed", "seed", "series a", "series b", "series c"],
                max_team=200, keywords=[], avoid=[], locations=[], remote="either", visa="", dry_run=False)


def now():
    fixed = os.environ.get("BACKDOOR_NOW")          # tests move the clock
    return dt.datetime.fromisoformat(fixed) if fixed else dt.datetime.now(UTC)


def iso(t=None):
    return (t or now()).astimezone(UTC).isoformat(timespec="microseconds")


def parse(s):
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def connect():
    HOME.mkdir(parents=True, exist_ok=True)
    os.chmod(HOME, 0o700)
    path = HOME / "backdoor.db"
    db = sqlite3.connect(path, timeout=20, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("pragma journal_mode=wal")
    db.executescript(SCHEMA)
    os.chmod(path, 0o600)
    return db


def cfg(db, key=None):
    c = dict(DEFAULTS)
    for r in db.execute("select key, value from config"):
        c[r["key"]] = json.loads(r["value"])
    return c if key is None else c.get(key)


def set_cfg(db, key, value):
    db.execute("insert into config values(?,?) on conflict(key) do update set value=excluded.value", (key, json.dumps(value)))


def log(db, kind, company_id=None, /, **data):
    db.execute("insert into events(at,kind,company_id,data) values(?,?,?,?)", (iso(), kind, company_id, json.dumps(data)))
