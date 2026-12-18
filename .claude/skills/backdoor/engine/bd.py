#!/usr/bin/env python3
"""The Backdoor workflow's engine: what is true, what was approved, what may go out now.

The model researches, judges and writes. This file decides. Every command prints JSON (cards print text).
"""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import lint as L
import sources as S
import store
from store import HOME, cfg, iso, log, now, parse, set_cfg


class Refuse(Exception):
    pass


def out(x):
    print(json.dumps(x, indent=1, ensure_ascii=False, default=str))


def payload(a):
    raw = sys.stdin.read() if a.json == "-" else a.json
    return json.loads(raw)


def company(db, ref):
    r = None
    if str(ref).isdigit():
        r = db.execute("select * from companies where id=?", (int(ref),)).fetchone()
    r = r or db.execute("select * from companies where lower(name)=lower(?) or domain=lower(?)", (str(ref), str(ref))).fetchone()
    if not r:
        raise Refuse(f"no company '{ref}'")
    return r


def digest(to, subject, body):
    norm = lambda s: re.sub(r"\s+", " ", (s or "").replace("\r", "")).strip()
    return hashlib.sha256("\x1f".join([norm(to).lower(), norm(subject), norm(body)]).encode()).hexdigest()


def signed(db, body):
    c = cfg(db)
    tail = c["sign_off"] or c["sign_name"]
    return body.strip() + ("\n\n" + tail if tail else "")


def full(db, m):
    """The exact message that goes out: address, subject, body with sign-off."""
    ct = db.execute("select * from contacts where id=?", (m["contact_id"],)).fetchone()
    subject = m["subject"] or ""
    return dict(to=ct["email"] if ct else "", subject=subject, body=signed(db, m["body"]))


# ---------------------------------------------------------------- profile and rules

def c_status(db, a):
    c = cfg(db)
    t = now()
    awaiting = db.execute("select count(*) n from messages where seq=0 and status in ('draft','shown')").fetchone()["n"]
    out(dict(
        onboarded=bool(c["sign_name"] and db.execute("select 1 from facts where status='confirmed' limit 1").fetchone()),
        missing=[k for k in ("sign_name", "sender", "keywords") if not c[k]] + ([] if db.execute("select 1 from facts where status='confirmed'").fetchone() else ["confirmed facts"]),
        paused=c["paused"], sender=c["sender"], transport=c["transport"], daily_cap=c["daily_cap"], sent_today=sent_today(db),
        drafts_waiting=awaiting,
        approved_due=len(due(db)),
        threads_open=db.execute("select count(distinct company_id) n from messages where status='sent'").fetchone()["n"],
        threads_to_check=[r["company"] for r in threads(db)],
        unconfirmed_facts=db.execute("select count(*) n from facts where status='unconfirmed'").fetchone()["n"],
        reminders_due=[dict(r) for r in db.execute("select id,text,due_at from reminders where done_at is null and due_at<=?", (iso(t),))],
        replies=[dict(r) for r in db.execute("select name,status from companies where status in ('replied','interview','offer')")],
        last_pull=(db.execute("select max(pulled) m from signals").fetchone()["m"]), now=iso(t)))


def c_config(db, a):
    if a.key:
        if a.key not in store.DEFAULTS:
            raise Refuse(f"unknown setting '{a.key}'. Known: {', '.join(store.DEFAULTS)}")
        v = a.value
        try:
            v = json.loads(a.value)
        except ValueError:
            pass
        d = store.DEFAULTS[a.key]
        if isinstance(d, list) and isinstance(v, str):
            v = [x.strip() for x in v.split(",") if x.strip()]
        if type(v) is not type(d):
            raise Refuse(f"{a.key} takes a {type(d).__name__}")
        if a.key == "daily_cap" and not 1 <= v <= 20:
            raise Refuse("daily_cap is 1 to 20. Past 20 a day, notes stop being specific and Gmail starts to distrust you.")
        if a.key == "followup_gaps" and (len(v) > 2 or any(int(x) < 2 for x in v)):
            raise Refuse("at most two follow-ups, at least 2 days apart")
        if a.key == "sender":
            v = v.lower()
            if v.split("@")[-1] in cfg(db, "blocked_sender_domains"):
                raise Refuse(f"{v} is a work address. Founders' emails go from a personal one")
        if a.key == "transport" and v not in ("manual", "gmail", "connector"):
            raise Refuse("transport is manual (you press send), gmail (your personal Gmail, by app password) or connector")
        if a.key == "transport" and v == "connector" and not cfg(db, "connectors_allowed"):
            raise Refuse("claude.ai connectors are off for this workflow, since they may be signed in to a work account")
        set_cfg(db, a.key, v)
        log(db, "config", key=a.key)
    out(cfg(db))


def c_fact(db, a):
    if a.do == "add":
        rows = payload(a)
        ids = []
        for f in rows if isinstance(rows, list) else [rows]:
            if not f.get("source"):
                raise Refuse("every fact needs a source: the page, file or 'user said'")
            st = "confirmed" if f["source"] == "user said" else "unconfirmed"
            ids.append(db.execute("insert into facts(kind,text,source,status,created) values(?,?,?,?,?)",
                                  (f.get("kind", "work"), f["text"], f["source"], st, iso())).lastrowid)
        return out(dict(added=ids))
    if a.do in ("confirm", "retire"):
        ids = [int(x) for x in a.ids.split(",")] if a.ids != "all" else [r["id"] for r in db.execute("select id from facts where status='unconfirmed'")]
        db.executemany("update facts set status=? where id=?", [("confirmed" if a.do == "confirm" else "retired", i) for i in ids])
    out([dict(r) for r in db.execute("select id,kind,text,source,status from facts where status!='retired' order by kind,id")])


def c_rule(db, a):
    """kind ban: a word that never appears. kind style: guidance the writer reads. Same slot replaces."""
    if a.do == "add":
        r = payload(a)
        if r["kind"] not in ("ban", "style"):
            raise Refuse("kind is ban or style")
        db.execute("insert into rules(slot,kind,text,created) values(?,?,?,?) on conflict(slot) do update set kind=excluded.kind,text=excluded.text",
                   (r.get("slot") or r["text"].lower()[:60], r["kind"], r["text"], iso()))
    if a.do == "remove":
        db.execute("delete from rules where id=?", (int(a.ids),))
    out([dict(r) for r in db.execute("select id,slot,kind,text from rules")])


def brief(db):
    """What a scout or writer may know about the person. No inbox data, no contact addresses."""
    c = cfg(db)
    return dict(facts=[dict(r) for r in db.execute("select id,kind,text from facts where status='confirmed' order by kind,id")],
                rules=[r["text"] for r in db.execute("select text from rules where kind='style'")],
                never_mention=[r["text"] for r in db.execute("select text from rules where kind='ban'")],
                wants={k: c[k] for k in ("keywords", "stages", "max_team", "locations", "remote", "visa", "avoid", "region")}, name=c["sign_name"])


# ---------------------------------------------------------------- finding startups

def key_of(name, domain):
    return S.root_domain(domain) if domain else "name:" + re.sub(r"[^a-z0-9]", "", name.lower())


def c_pull(db, a):
    rows, report = S.collect(cfg(db, "region"))
    new = 0
    for r in rows:
        cur = db.execute("insert into signals(company,domain,kind,title,url,date,source,payload,pulled) values(?,?,?,?,?,?,?,?,?) "
                         "on conflict(url) do update set pulled=excluded.pulled, payload=excluded.payload",
                         (r["company"], r["domain"], r["kind"], r["title"], r["url"], r["date"], r["source"], json.dumps(r), iso()))
        new += cur.rowcount
    log(db, "pull", counts={k: v for k, v in report.items() if isinstance(v, int)})
    out(dict(sources=report, signals=db.execute("select count(*) n from signals").fetchone()["n"]))


def term_hits(text, terms):
    return [t for t in terms if re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", text)]


US = re.compile(r"\b(us|usa|u\.s\.|united states|san francisco|new york|nyc|california|texas|boston|seattle|austin)\b", re.I)
US_ONLY = re.compile(r"\b(us|usa|u\.s\.)[ -]?(only|based|citizens?|persons?|residents?)\b|remote\s*[\(\[,-]*\s*(in )?(the )?(us|usa|u\.s\.|united states)\b|us work authorization|no visa sponsorship", re.I)


def elsewhere(text, locations):
    """Says US only, and the person is not in the US."""
    return bool(locations) and not any(US.search(x) for x in locations) and bool(US_ONLY.search(text))


def prerank(db):
    c = cfg(db)
    if not c["keywords"]:
        raise Refuse("no keywords yet: finish onboarding, then set keywords (role words, skills, spaces)")
    today = now().date()
    lapse = iso(now() - dt.timedelta(days=60))             # things change: a pass is worth another look after two months
    taken = {r["key"] for r in db.execute("select key from seen where verdict!='pass' or at>?", (lapse,))} | {key_of(r["name"], r["domain"] or "") for r in db.execute("select name,domain from companies")}
    groups = {}
    for r in db.execute("select * from signals"):
        groups.setdefault(key_of(r["company"], r["domain"]), []).append(r)
    ranked = []
    for k, rs in groups.items():
        if k in taken:
            continue
        ps = [json.loads(r["payload"]) for r in rs]
        text = " ".join(f"{p['company']} {p['title']} {p['one_liner']} {p['text']} {p['location']}" for p in ps).lower()
        if term_hits(text, c["avoid"]):
            continue
        size = next((p["team_size"] for p in ps if p.get("team_size")), None)
        if size and size > c["max_team"]:
            continue
        stage = next((p["stage"].lower() for p in ps if p.get("stage")), "")
        if re.match(r"series [a-h]", stage) and stage not in c["stages"]:
            continue
        hits = term_hits(text, c["keywords"])
        score = min(40, 8 * len(hits))
        why = {"hiring": 8, "launch": 14, "funding": 18}
        kinds = {r["kind"] for r in rs}
        score += sum(why[x] for x in kinds)
        dates = [dt.date.fromisoformat(r["date"]) for r in rs if r["date"]]
        if dates:
            score += max(0, 16 - (today - max(dates)).days // 2)
        if size and size <= 30:
            score += 8
        loc = [x for x in c["locations"] if x.lower() in text]
        remote = "remote" in text
        batch = re.search(r"\(YC \w+ (20\d\d)\)", " ".join(p["title"] for p in ps))
        if batch and not dates:                        # the directory has no date; a young batch is the next best sign
            score += max(0, 12 - 5 * (today.year - int(batch.group(1))))
        if not hits:
            score -= 14
        if elsewhere(text, c["locations"]):
            score -= 25
        elif c["locations"] and not loc and not remote and any(p["location"] for p in ps):
            score -= 14                                 # an office somewhere else, and no word about remote
        score += 10 if loc else 0
        score += 8 if remote and c["remote"] in ("remote", "either") else 0
        if c["remote"] == "remote" and not remote and kinds == {"hiring"}:
            score -= 12
        if any(p.get("emails") for p in ps):
            score += 6
        dom = next((r["domain"] for r in rs if r["domain"]), "")
        rc = db.execute("select best,at from reach where domain=?", (S.root_domain(dom),)).fetchone() if dom else None
        if rc and now() - parse(rc["at"]) < dt.timedelta(days=14):
            score += REACH[rc["best"]] + (10 if rc["best"] == "general" and c["general_inbox"] else 0)
        ranked.append(dict({"reach": rc["best"]} if rc else {}, key=k, company=ps[0]["company"], domain=next((r["domain"] for r in rs if r["domain"]), ""), prescore=score, hits=hits,
                           team_size=size, stage=stage, location=ps[0]["location"][:120],
                           signals=[dict(kind=r["kind"], title=r["title"][:200], url=r["url"], date=r["date"], source=r["source"]) for r in rs],
                           about=(ps[0]["one_liner"] + " " + ps[0]["text"])[:600].strip()))
    ranked.sort(key=lambda x: (-x["prescore"], x["company"]))
    return ranked


REACH = {"personal": 10, "founders": 10, "hiring": 5, "general": 0, "none": -8}


def c_reach(db, a):
    """Look for printed addresses at the best-looking startups before spending agents on them."""
    import concurrent.futures as cf
    general = cfg(db, "general_inbox")
    todo = [r for r in prerank(db) if r["domain"] and "reach" not in r][:a.limit]
    posted = {}
    for s in db.execute("select domain,url,payload from signals where source in ('hn_hiring','launch_hn','show_hn')"):
        for e in json.loads(s["payload"]).get("emails") or []:
            if s["domain"] and S.same_org(e, s["domain"]) and not S.not_hiring(e):
                posted.setdefault(s["domain"], []).append(dict(email=e, kind=S.classify(e), source_url=s["url"]))

    def one(r):
        try:
            return r, S.find_contacts(r["domain"])["found"]
        except Exception:
            return r, []
    count = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for r, found in ex.map(one, todo):
            found = posted.get(r["domain"], []) + found
            best = next((k for k in ("personal", "founders", "hiring", "general") if any(f["kind"] == k for f in found)), "none")
            count[best] = count.get(best, 0) + 1
            db.execute("insert or replace into reach values(?,?,?,?)", (S.root_domain(r["domain"]), iso(), best, json.dumps(found)))
    out(dict(checked=len(todo), best_address=count, note=None if general else "general inboxes are off, so startups with only those will need a hand-sent message"))


def spread(ranked, n):
    """No more than half the list from one source, so a big directory cannot crowd out fresh news."""
    picked, count = [], {}
    for r in ranked:
        s = r["signals"][0]["source"] if len(r["signals"]) == 1 else "several"
        if count.get(s, 0) >= max(2, n // 2):
            continue
        count[s] = count.get(s, 0) + 1
        picked.append(r)
        if len(picked) == n:
            break
    return picked


def c_candidates(db, a):
    out(dict(person=brief(db), candidates=spread(prerank(db), a.limit)))


PARTS = {"proof": 35, "need": 25, "prefs": 15, "can_hire": 15, "reach": 10}


def c_match(db, a):
    """Scout verdicts. Keeps 65+, records the rest as seen so they never come back."""
    if a.do == "add":
        kept, passed, unread = [], [], []
        for m in payload(a):
            if set(m["parts"]) != set(PARTS) or any(not 0 <= m["parts"][k] <= v for k, v in PARTS.items()):
                raise Refuse(f"{m.get('company')}: parts must be {PARTS}")
            dom = S.root_domain(S.domain_of(m["domain"]))
            score = sum(m["parts"].values())
            ok = score >= 65 and m["parts"]["can_hire"] >= 8 and m["parts"]["proof"] >= 18
            if ok and not any(re.match(r"https?://", e.get("url", "")) and e.get("text") for e in m.get("evidence", [])):
                raise Refuse(f"{m['company']}: a match needs evidence with a url and what it says")
            read = any(re.match(r"https?://", e.get("url", "")) for e in m.get("evidence", []))
            if not ok and not read:
                unread.append(m["company"])
                continue
            for k in {key_of(m["company"], dom), m.get("key") or key_of(m["company"], dom)}:
                db.execute("insert or replace into seen values(?,?,?)", (k, iso(), "match" if ok else "pass"))
            if not ok:
                passed.append(dict(company=m["company"], score=score, gap=m.get("gap")))
                continue
            row = db.execute("select id from companies where domain=?", (dom,)).fetchone()
            cid = row["id"] if row else db.execute(
                "insert into companies(name,domain,one_liner,stage,team_size,location,status,origin,created) values(?,?,?,?,?,?,?,?,?)",
                (m["company"], dom, m.get("one_liner"), m.get("stage"), m.get("team_size"), m.get("location"), "matched", m.get("origin", "scout"), iso())).lastrowid
            db.execute("insert or replace into matches(company_id,score,parts,why,gap,evidence,run,created) values(?,?,?,?,?,?,?,?)",
                       (cid, score, json.dumps(m["parts"]), m["why"], m.get("gap"), json.dumps(m["evidence"]), now().date().isoformat(), iso()))
            kept.append(dict(id=cid, company=m["company"], score=score))
        log(db, "match", kept=len(kept), passed=len(passed))
        return out(dict(kept=kept, passed=passed, unread=unread, note="unread ones were judged without opening a page, so they stay in the pool" if unread else None))
    out([dict(r) | dict(evidence=json.loads(r["evidence"])) for r in db.execute(
        "select c.id,c.name,c.domain,c.one_liner,c.stage,c.team_size,c.location,c.status,m.score,m.why,m.gap,m.evidence from companies c join matches m on m.company_id=c.id "
        "where c.status not in ('closed') order by m.score desc")])


def c_roles(db, a):
    out(S.open_roles(a.slugs))


# ---------------------------------------------------------------- who to write to

def c_contact(db, a):
    co = company(db, a.company)
    if a.do == "find":
        extra = [r["url"] for r in db.execute("select url from signals where domain=?", (co["domain"],))] + (a.url or [])
        r = S.find_contacts(co["domain"], [u for u in extra if "news.ycombinator" not in u])
        for s in db.execute("select url,payload from signals where domain=? and source in ('hn_hiring','launch_hn','show_hn')", (co["domain"],)):
            for e in json.loads(s["payload"]).get("emails") or []:
                if S.same_org(e, co["domain"]) and not S.not_hiring(e) and e not in {x["email"] for x in r["found"]}:
                    r["found"].insert(0, dict(email=e, kind=S.classify(e), source_url=s["url"], near="printed in their own Hacker News post"))
        return out(r)
    if a.do == "add":
        c = payload(a)
        addr = c["email"].strip().lower()
        if not re.fullmatch(S.EMAIL.pattern, addr, re.I):
            raise Refuse(f"not an address: {addr}")
        by_user = False
        if c.get("said"):
            by_user = any(addr in u["text"].lower() for u in db.execute("select text from utterances"))
            if not by_user:
                raise Refuse("the user never typed that address")
        if not by_user:
            if not S.same_org(addr, co["domain"]):
                raise Refuse(f"{addr} is not on {co['domain']}; company addresses only")
            if not c.get("source_url"):
                raise Refuse("no source page. Never guess an address from a name pattern: leave it and say none was found")
            try:
                ok = S.printed_at(addr, c["source_url"])
            except Exception as e:
                raise Refuse(f"could not read {c['source_url']} to check it: {e}")
            if not ok:
                raise Refuse(f"{c['source_url']} does not print {addr}. Not saved")
        kind = S.classify(addr)
        if kind == "general" and not by_user and not cfg(db, "general_inbox"):
            raise Refuse(f"{addr} is a general inbox. Look for the founder; or the user can allow it: config general_inbox true")
        if S.not_hiring(addr) and not by_user:
            raise Refuse(f"{addr} is not a hiring contact")
        mx = S.mail_host(addr.split("@")[1])
        if not mx:
            raise Refuse(f"{addr.split('@')[1]} does not accept mail")
        if db.execute("select 1 from contacts where email=? and status!='active'", (addr,)).fetchone():
            raise Refuse(f"{addr} bounced or asked not to be emailed")
        cid = db.execute("insert into contacts(company_id,name,role,email,kind,source_url,given_by_user,mx,created) values(?,?,?,?,?,?,?,?,?) "
                         "on conflict(company_id,email) do update set name=excluded.name, role=excluded.role returning id",
                         (co["id"], c.get("name"), c.get("role"), addr, kind, c.get("source_url"), int(by_user), mx[0], iso())).fetchone()["id"]
        return out(dict(contact_id=cid, email=addr, kind=kind, printed_at=c.get("source_url"), mail_host=mx[0]))
    if a.do == "none":
        db.execute("update companies set status='no_contact' where id=?", (co["id"],))
        log(db, "no_contact", co["id"])
    out([dict(r) for r in db.execute("select * from contacts where company_id=?", (co["id"],))])


# ---------------------------------------------------------------- drafts

def check(db, co, seq, subject, body, fact_ids, evidence, first_body=""):
    facts = [r["text"] for r in db.execute(f"select text from facts where status='confirmed' and id in ({','.join('?' * len(fact_ids)) or 'null'})", fact_ids)]
    if len(facts) != len(set(fact_ids)):
        raise Refuse("a draft may cite confirmed facts only")
    prev = [r["body"] for r in db.execute("select body from messages where seq=0 and company_id!=? and status not in ('superseded','skipped') order by id desc limit 60", (co["id"],))]
    return L.lint(dict(seq=seq, subject=subject, body=body), company=f"{co['name']} {co['one_liner'] or ''}", facts=facts,
                  evidence=[e["text"] for e in evidence], ban_terms=[r["text"] for r in db.execute("select text from rules where kind='ban'")],
                  sign_name=cfg(db, "sign_name"), previous=prev if seq == 0 else (), first_body=first_body)


def c_draft(db, a):
    """A draft is the first email and its follow-ups together, so one SEND covers text the user has read."""
    d = payload(a)
    co = company(db, d["company"])
    if co["status"] in ("replied", "interview", "offer", "closed"):
        raise Refuse(f"{co['name']} is {co['status']}")
    if db.execute("select 1 from messages where company_id=? and status in ('sent','approved')", (co["id"],)).fetchone() and not d.get("new_contact"):
        raise Refuse(f"{co['name']} already has an approved or sent email")
    ct = None
    if d.get("contact_id"):
        ct = db.execute("select * from contacts where id=? and company_id=? and status='active'", (d["contact_id"], co["id"])).fetchone()
        if not ct:
            raise Refuse("no active contact with that id at this company")
    gaps = cfg(db, "followup_gaps")
    if len(d["followups"]) != len(gaps):
        raise Refuse(f"write {len(gaps)} follow-ups with the first email")
    problems, warnings, rows = {}, {}, []
    evid = d["evidence"]
    if not any(re.match(r"https?://", e.get("url", "")) for e in evid):
        raise Refuse("evidence needs the page it came from")
    first = L.clean(d["body"])
    subject = L.clean(d["subject"])
    for seq, body in enumerate([first] + [L.clean(f) for f in d["followups"]]):
        e, w = check(db, co, seq, subject if seq == 0 else "", body, d["fact_ids"], evid, first if seq else "")
        if e:
            problems[f"email {seq}"] = e
        if w:
            warnings[f"email {seq}"] = w
        rows.append((seq, subject if seq == 0 else f"Re: {subject}", body))
    if problems:
        return out(dict(saved=False, fix=problems, warnings=warnings))
    db.execute("update messages set status='superseded' where company_id=? and status in ('draft','shown','approved')", (co["id"],))
    batch = db.execute("select coalesce(max(batch),0)+1 b from messages").fetchone()["b"]
    for seq, subj, body in rows:
        db.execute("insert into messages(company_id,contact_id,batch,seq,subject,body,facts,evidence,attach,status,created) values(?,?,?,?,?,?,?,?,?,?,?)",
                   (co["id"], ct["id"] if ct else None, batch, seq, subj, body, json.dumps(d["fact_ids"]), json.dumps(evid),
                    int(seq == 0 and (d.get("attach") or cfg(db, "attach_resume"))), "draft", iso()))
    db.execute("update companies set status='drafted' where id=?", (co["id"],))
    out(dict(saved=True, draft=batch, warnings=warnings))


def batch_rows(db, b):
    rs = db.execute("select * from messages where batch=? and status in ('draft','shown','approved') order by seq", (b,)).fetchall()
    if not rs:
        raise Refuse(f"no open draft {b}")
    return rs


def c_show(db, a):
    """Print the card exactly as it will be sent, and remember that this text is what was shown."""
    ids = [int(x) for x in a.ids.split(",")] if a.ids else [r["batch"] for r in db.execute(
        "select distinct batch from messages where status in ('draft','shown') order by batch")]
    if not ids:
        print("No drafts waiting.")
        return
    gaps = cfg(db, "followup_gaps")
    for b in ids:
        rs = batch_rows(db, b)
        co = company(db, rs[0]["company_id"])
        ct = db.execute("select * from contacts where id=?", (rs[0]["contact_id"],)).fetchone()
        mt = db.execute("select * from matches where company_id=?", (co["id"],)).fetchone()
        print(f"### Draft {b}: {co['name']}" + (f"  ({mt['score']}/100)" if mt else ""))
        if mt:
            print(f"Why you fit: {mt['why']}")
            if mt["gap"]:
                print(f"Watch out: {mt['gap']}")
        if ct:
            src = "you gave this address" if ct["given_by_user"] else f"printed at {ct['source_url']}"
            who = ", ".join(x for x in (ct["name"], ct["role"]) if x) or {"personal": "their own address", "general": "general inbox"}.get(ct["kind"], ct["kind"] + " inbox")
            print(f"To: {who} <{ct['email']}>  ({src})")
        else:
            print("To: no address. They print none I may use, so this cannot go by email yet")
        day = 0
        for r in rs:
            f = full(db, r)
            if r["seq"] == 0:
                print(f"Subject: {f['subject']}" + ("  [resume attached]" if r["attach"] else "") + f"\n\n```\n{f['body']}\n```")
            elif r["seq"] < 9:
                day += gaps[r["seq"] - 1]
                print(f"If no reply, day {day}, same thread:\n```\n{f['body']}\n```")
            else:
                print(f"Reply in the thread:\n```\n{f['body']}\n```")
            db.execute("update messages set status='shown', shown_hash=?, shown_at=?, approved_by=null where id=?",
                       (digest(**f), iso(), r["id"]))
        print(f"SEND {b}, EDIT {b} or SKIP {b}\n" if ct else f"Give me an address, or send it yourself (LinkedIn) and say \"sent {b} myself\". EDIT {b} or SKIP {b}\n")


def c_edit(db, a):
    d = payload(a)
    rs = batch_rows(db, int(a.ids))
    co = company(db, rs[0]["company_id"])
    first = next((r for r in rs if r["seq"] == 0), None)
    problems, todo = {}, []
    for seq, ch in d.items():
        r = next((x for x in rs if x["seq"] == int(seq)), None)
        if not r:
            raise Refuse(f"draft {a.ids} has no email {seq}")
        subject, body = L.clean(ch.get("subject", r["subject"])), L.clean(ch.get("body", r["body"]))
        fb = L.clean(d.get("0", {}).get("body", first["body"])) if first and int(seq) not in (0, 9) else ""
        if int(seq) != 9:
            e, _ = check(db, co, int(seq), subject if seq == "0" else "", body, json.loads(r["facts"]), json.loads(r["evidence"]), fb)
            # the user's own wording wins over taste; it does not win over invented numbers or their own rules
            if a.user_words:
                e = [x for x in e if x.startswith(("numbers", "your rule", "unfilled", "visa"))]
            if e:
                problems[f"email {seq}"] = e
        todo.append((subject, body, r["id"]))
    if problems:
        return out(dict(saved=False, fix=problems))
    for subject, body, i in todo:
        db.execute("update messages set subject=?, body=? where id=?", (subject, body, i))
    if "0" in d and "subject" in d["0"]:
        db.execute("update messages set subject=? where batch=? and seq between 1 and 8", ("Re: " + L.clean(d["0"]["subject"]), int(a.ids)))
    db.execute("update messages set status='draft', approved_by=null, shown_hash=null where batch=? and status in ('shown','approved','draft')", (int(a.ids),))
    out(dict(saved=True, next=f"show {a.ids} again: a changed draft needs a new SEND"))


def c_address(db, a):
    """Give a waiting draft an address. It goes back to draft: the card changed, so it needs a new SEND."""
    rs = batch_rows(db, a.draft)
    if not db.execute("select 1 from contacts where id=? and company_id=? and status='active'", (a.contact_id, rs[0]["company_id"])).fetchone():
        raise Refuse("no active contact with that id at this company")
    db.execute("update messages set contact_id=?, status='draft', shown_hash=null, approved_by=null where batch=? and status in ('draft','shown','approved')", (a.contact_id, a.draft))
    out(dict(saved=True, next=f"show {a.draft}"))


def c_elsewhere(db, a):
    """The person sent it themselves outside email. Follow-ups become reminders, since the engine cannot see that thread."""
    rs = batch_rows(db, a.draft)
    co = company(db, rs[0]["company_id"])
    db.execute("update messages set status='sent', sent_at=?, gmail_id='elsewhere' where batch=? and seq=0", (iso(), a.draft))
    db.execute("update messages set status='by_hand' where batch=? and seq>0", (a.draft,))
    db.execute("update companies set status='contacted' where id=?", (co["id"],))
    day, dates = 0, []
    for r, gap in zip(rs[1:], cfg(db, "followup_gaps")):
        day += gap
        dates.append(iso(now() + dt.timedelta(days=day)))
        db.execute("insert into reminders(due_at,text,company_id) values(?,?,?)", (dates[-1], f"{co['name']}: no reply yet? Send this yourself:\n{r['body']}", co["id"]))
    log(db, "sent", co["id"], draft=a.draft, where="elsewhere")
    out(dict(company=co["name"], reminders=dates))


def c_skip(db, a):
    for b in a.ids.split(","):
        rs = batch_rows(db, int(b))
        db.execute("update messages set status='skipped' where batch=? and status in ('draft','shown','approved')", (int(b),))
        db.execute("update companies set status='closed', closed_reason=? where id=? and status in ('drafted','matched')", (a.reason or "skipped", rs[0]["company_id"]))
        log(db, "skip", rs[0]["company_id"], reason=a.reason)
    out(dict(skipped=a.ids))


YES = re.compile(r"\b(send|yes|yep|yeah|ok|okay|approved?|go ahead|go for it|do it|proceed|ship it|post it|bhej(?:o| do| de)?)\b", re.I)
NO = re.compile(r"\b(don'?t|do not|dont|not|except|wait|hold|stop|skip|never|cancel|no|mat)\b", re.I)


def approval_covers(text, b, name, only_one):
    """Does the user's own sentence approve this draft? Judged clause by clause, so 'send 1, skip 2' reads right."""
    text = re.sub(r"\bno (changes?|edits?|worries|problem)\b", "", text, flags=re.I)
    hit = False
    yes_before = False
    for clause in re.split(r"[,;.\n!]|\bbut\b|\band (?=skip|don|hold|not)", text):
        if not clause.strip():
            continue
        nums = {int(x) for x in re.findall(r"(?<![\w@$.])\d{1,5}(?![\w%])", clause)}
        named = b in nums or re.search(rf"\b{re.escape(name.lower())}\b", clause.lower())
        everything = re.search(r"\b(all|both|everything|every one|them)\b", clause, re.I)
        if NO.search(clause):
            if named or everything or (only_one and not nums):
                return False
            yes_before = False
            continue
        if YES.search(clause):
            yes_before = True
        if yes_before and (named or everything or (only_one and not nums and YES.search(clause))):
            hit = True
    return hit


def flat(s):
    return re.sub(r"\s+", " ", re.sub(r"(?m)^\s*>\s?", "", s)).strip()


def seen_in_full(db, batch):
    """Every email in this draft, word for word, in a reply the user received after the draft was pulled up."""
    rs = db.execute("select * from messages where batch=? and status in ('shown','approved')", (batch,)).fetchall()
    if not rs or not rs[0]["shown_at"]:
        return False
    page = " ".join(flat(r["text"]) for r in db.execute("select text from displayed where at>=?", (min(r["shown_at"] for r in rs),)))
    return all(flat(m["body"]) in page and flat(m["subject"] or "") in page for m in rs if m["seq"] == 0) and all(flat(m["body"]) in page for m in rs)


def c_approve(db, a):
    """Approval is something the user typed after seeing this exact text. The log is written by a hook, not by the model."""
    done, refused = [], {}
    waiting = {r["batch"] for r in db.execute("select distinct batch from messages where status='shown'")}
    for b in [int(x) for x in a.ids.split(",")]:
        rs = batch_rows(db, b)
        name = company(db, rs[0]["company_id"])["name"]
        if not rs[0]["contact_id"]:
            refused[b] = "it has no address, so there is nothing to send it to"
            continue
        if any(r["status"] != "shown" for r in rs):
            refused[b] = "not shown since it last changed: run show first"
            continue
        if any(digest(**full(db, r)) != r["shown_hash"] for r in rs):
            refused[b] = "the text or sign-off changed after it was shown: show it again"
            continue
        if not seen_in_full(db, b):
            refused[b] = "the user has only seen a summary: paste the card from show in full, then wait for SEND"
            continue
        shown = max(r["shown_at"] for r in rs)
        said = db.execute("select * from utterances where at>=? order by id desc limit 5", (shown,)).fetchall()
        u = next((x for x in said if approval_covers(x["text"], b, name, len(waiting) == 1)), None)
        veto = next((x for x in said if NO.search(x["text"]) and not approval_covers(x["text"], b, name, len(waiting) == 1)
                     and (u is None or x["id"] > u["id"])), None)
        if not u or veto:
            refused[b] = f"nothing the user typed since {shown} clearly approves draft {b} ({name}). Ask for SEND {b}"
            continue
        db.execute("update messages set status='approved', hash=shown_hash, approved_by=? where batch=? and status='shown'", (u["id"], b))
        db.execute("update messages set due_at=? where batch=? and seq in (0,9) and status='approved'", (iso(), b))
        log(db, "approved", rs[0]["company_id"], draft=b, utterance=u["id"])
        done.append(b)
    out(dict(approved=done, refused=refused))


# ---------------------------------------------------------------- what may go out now

def sent_today(db):
    start = now().astimezone().replace(hour=0, minute=0, second=0)
    return db.execute("select count(*) n from messages where seq=0 and sent_at>=?", (iso(start),)).fetchone()["n"]


def blocked(db, m):
    """The one list of reasons an approved email may not leave. Used by the outbox and by the send gate."""
    c = cfg(db)
    if c["paused"]:
        return "paused"
    if c["dry_run"]:
        return "dry run is on: nothing leaves"
    if not c["sender"]:
        return "no sender address set"
    if c["sender"].split("@")[-1] in c["blocked_sender_domains"]:
        return f"{c['sender']} is a blocked sender (work address)"
    if m["status"] != "approved" or not m["hash"]:
        return "not approved"
    if digest(**full(db, m)) != m["hash"]:
        return "changed since it was approved"
    if not m["due_at"] or parse(m["due_at"]) > now():
        return f"not due until {m['due_at']}"
    ct = db.execute("select * from contacts where id=?", (m["contact_id"],)).fetchone()
    if not ct:
        return "no address"
    if ct["status"] != "active":
        return f"contact is {ct['status']}"
    if m["seq"] == 0 and sent_today(db) >= c["daily_cap"]:
        return f"daily limit of {c['daily_cap']} reached"
    if 0 < m["seq"] < 9:
        co = company(db, m["company_id"])
        if co["status"] != "contacted":
            return f"company is {co['status']}"
        chk = db.execute("select max(at) t from events where kind='thread_checked' and company_id=?", (m["company_id"],)).fetchone()["t"]
        if not chk or now() - parse(chk) > dt.timedelta(hours=3):
            return "check the thread for a reply first"
    return None


def due(db):
    return [m for m in db.execute("select * from messages where status='approved' order by seq desc, id") if m["due_at"] and parse(m["due_at"]) <= now()]


def compose_link(db, f):
    """Opens a filled-in Gmail window in the personal account. The user presses send."""
    from urllib.parse import urlencode, quote
    return "https://mail.google.com/mail/?" + urlencode(dict(authuser=cfg(db, "sender"), view="cm", fs=1, to=f["to"], su=f["subject"], body=f["body"]), quote_via=quote)


def c_outbox(db, a):
    ready, held = [], []
    room = cfg(db, "daily_cap") - sent_today(db)
    for m in due(db):
        why = blocked(db, m)
        if not why and m["seq"] == 0:
            if room <= 0:
                why = "daily limit reached; it goes tomorrow"
            room -= 1
        name = company(db, m["company_id"])["name"]
        if why:
            held.append(dict(message=m["id"], company=name, why=why))
            continue
        f = full(db, m)
        link = dict(open=compose_link(db, f)) if cfg(db, "transport") == "manual" and m["seq"] == 0 else {}
        ready.append(dict(link, message=m["id"], company=name, seq=m["seq"], **f, attach=cfg(db, "resume_path") if m["attach"] else None,
                          reply_in_thread=m["thread_id"] or (db.execute("select thread_id from messages where company_id=? and status='sent' order by id desc", (m["company_id"],)).fetchone() or {"thread_id": None})["thread_id"]))
    out(dict(transport=cfg(db, "transport"), dry_run=cfg(db, "dry_run"), ready=ready, held=held))


def mark_sent(db, mid, gmail_id, thread_id):
    m = db.execute("select * from messages where id=?", (mid,)).fetchone()
    if m and m["status"] == "sent":
        return None
    if not m or m["status"] != "approved":
        raise Refuse(f"message {mid} is not approved")
    if not gmail_id or not thread_id:
        raise Refuse("record a send only with the id and thread id Gmail returned")
    db.execute("update messages set status='sent', sent_at=?, gmail_id=?, thread_id=? where id=?", (iso(), gmail_id, thread_id, mid))
    gaps = cfg(db, "followup_gaps")
    nxt = db.execute("select * from messages where batch=? and seq=? and status='approved'", (m["batch"], m["seq"] + 1)).fetchone()
    when = None
    if nxt and m["seq"] < len(gaps):
        when = iso(now() + dt.timedelta(days=gaps[m["seq"]]))
        db.execute("update messages set due_at=?, thread_id=? where id=?", (when, thread_id, nxt["id"]))
    if m["seq"] < 9:
        db.execute("update companies set status='contacted' where id=?", (m["company_id"],))
    log(db, "sent", m["company_id"], message=mid, seq=m["seq"])
    return when


def c_sent(db, a):
    """Manual sends: only after the user says they pressed send. Other transports record themselves."""
    if cfg(db, "transport") == "manual":
        m = db.execute("select * from messages where id=?", (a.message,)).fetchone()
        why = blocked(db, m) if m and m["status"] == "approved" else None
        if why:
            raise Refuse(why)
        a.gmail_id, a.thread_id = f"manual:{a.message}", (m["thread_id"] if m else None) or f"manual-thread:{a.message}"
    out(dict(recorded=a.message, next_followup=mark_sent(db, a.message, a.gmail_id, a.thread_id)))


# ---------------------------------------------------------------- replies, bounces, follow-ups

def threads(db):
    return [dict(r) for r in db.execute(
        "select c.id company_id, c.name company, c.domain, ct.email, m.thread_id, max(m.sent_at) last_sent, "
        "(select max(at) from events e where e.kind='thread_checked' and e.company_id=c.id) checked "
        "from messages m join companies c on c.id=m.company_id join contacts ct on ct.id=m.contact_id "
        "where m.status='sent' and c.status in ('contacted','replied','interview') group by m.thread_id order by last_sent desc")]


BOUNCE = re.compile(r"mailer-daemon|postmaster|mail delivery (subsystem|failed)|delivery status notification|undeliverable|address not found", re.I)
AWAY = re.compile(r"out of (the )?office|on (annual |parental |maternity |paternity )?leave|automatic reply|auto-?reply|away from (my )?(email|desk)|currently (away|travel)|on vacation", re.I)
STOP = re.compile(r"unsubscribe|do(n'?t| not) (email|contact|write)|stop (email|contact)|remove me|spam", re.I)


def classify(msg, me, domain):
    frm = msg["from"].lower()
    text = f"{msg.get('subject', '')} {msg.get('body', '')}"
    if BOUNCE.search(frm) or (BOUNCE.search(msg.get("subject", "")) and me not in frm):
        return "bounce"
    if me and me in frm:
        return "mine"
    if AWAY.search(text[:600]):
        return "away"
    return "stop" if STOP.search(text[:800]) else "reply"


def cancel_followups(db, cid, why):
    n = db.execute("update messages set status='cancelled' where company_id=? and seq between 1 and 8 and status in ('approved','shown','draft')", (cid,)).rowcount
    if n:
        log(db, "followups_cancelled", cid, why=why, count=n)
    return n


def sync(db, t):
    """t: {thread_id, messages:[{id, from, date, subject, body, back_on?}]}. Decides what happened since we last looked."""
    row = db.execute("select * from messages where thread_id=? and status='sent' order by id limit 1", (t["thread_id"],)).fetchone()
    if not row:
        row = db.execute("select m.* from messages m join companies c on c.id=m.company_id where m.status='sent' and (c.id=? or c.domain=?) order by m.id limit 1",
                         (t.get("company_id"), t.get("domain"))).fetchone()
    if not row:
        raise Refuse(f"thread {t['thread_id']} is not one of ours")
    co = company(db, row["company_id"])
    me = cfg(db, "sender")
    ours = {r["gmail_id"] for r in db.execute("select gmail_id from messages where company_id=? and gmail_id is not null", (co["id"],))}
    known = {json.loads(r["data"])["id"] for r in db.execute("select data from events where company_id=? and kind='inbound'", (co["id"],))}
    news = []
    for m in t["messages"]:
        if m["id"] in ours or m["id"] in known:
            continue
        k = classify(m, me, co["domain"])
        log(db, "inbound", co["id"], id=m["id"], kind=k, sender=m["from"], date=m.get("date"), text=(m.get("body") or "")[:4000])
        news.append(dict(kind=k, sender=m["from"], text=(m.get("body") or "")[:4000]))
        if k == "bounce":
            db.execute("update contacts set status='bounced' where id=?", (row["contact_id"],))
            cancel_followups(db, co["id"], "bounced")
            db.execute("update companies set status='needs_contact' where id=?", (co["id"],))
        elif k in ("reply", "stop"):
            cancel_followups(db, co["id"], "they replied")
            db.execute("update companies set status=? where id=? and status not in ('interview','offer')", ("closed" if k == "stop" else "replied", co["id"]))
            if k == "stop":
                db.execute("update contacts set status='do_not_contact' where company_id=?", (co["id"],))
        elif k == "mine":
            cancel_followups(db, co["id"], "you wrote in the thread yourself")
        elif k == "away":
            back = parse(m["back_on"]) if m.get("back_on") else now() + dt.timedelta(days=7)
            for f in db.execute("select id,due_at from messages where company_id=? and seq between 1 and 8 and status='approved' and due_at is not null", (co["id"],)).fetchall():
                db.execute("update messages set due_at=? where id=?", (iso(max(parse(f["due_at"]), back + dt.timedelta(days=1))), f["id"]))
    log(db, "thread_checked", co["id"], thread=t["thread_id"])
    return dict(company=co["name"], news=news, status=company(db, co["id"])["status"])


def c_threads(db, a):
    out(threads(db))


def c_sync(db, a):
    d = payload(a)
    out([sync(db, t) for t in (d if isinstance(d, list) else [d])])


def c_reply(db, a):
    """A reply to a founder, in their thread. Shown and approved like any other email."""
    d = payload(a)
    co = company(db, d["company"])
    last = db.execute("select * from messages where company_id=? and status='sent' order by id desc", (co["id"],)).fetchone()
    if not last:
        raise Refuse("no thread with them yet")
    db.execute("update messages set status='superseded' where company_id=? and seq=9 and status in ('draft','shown','approved')", (co["id"],))
    b = db.execute("select max(batch)+1 b from messages").fetchone()["b"]
    subj = last["subject"] if last["subject"].lower().startswith("re:") else "Re: " + last["subject"]
    db.execute("insert into messages(company_id,contact_id,batch,seq,subject,body,facts,evidence,attach,status,thread_id,created) values(?,?,?,?,?,?,?,?,?,?,?,?)",
               (co["id"], last["contact_id"], b, 9, subj, L.clean(d["body"]), "[]", "[]", int(bool(d.get("attach"))), "draft", last["thread_id"], iso()))
    out(dict(saved=True, draft=b))


def c_followup(db, a):
    co = company(db, a.company)
    m = db.execute("select * from messages where company_id=? and seq between 1 and 8 and status='approved' and due_at is not null order by seq", (co["id"],)).fetchone()
    if a.do == "cancel":
        return out(dict(cancelled=cancel_followups(db, co["id"], "you asked")))
    if not m:
        raise Refuse(f"no follow-up scheduled for {co['name']}")
    when = iso() if a.do == "now" else iso(parse(a.when))
    db.execute("update messages set due_at=? where id=?", (when, m["id"]))
    out(dict(company=co["name"], due=when))


def c_stage(db, a):
    co = company(db, a.company)
    db.execute("update companies set status=?, closed_reason=? where id=?", (a.status, a.note, co["id"]))
    if a.status in ("replied", "interview", "offer", "closed"):
        cancel_followups(db, co["id"], a.status)
    log(db, "stage", co["id"], status=a.status, note=a.note)
    out(dict(company=co["name"], status=a.status))


def c_own(db, a):
    """Startups the user names themselves: no scoring bar, they chose them."""
    ids = []
    for m in payload(a):
        dom = S.root_domain(S.domain_of(m["domain"]))
        db.execute("insert into companies(name,domain,one_liner,location,status,origin,created) values(?,?,?,?,?,?,?) on conflict(domain) do nothing",
                   (m["company"], dom, m.get("one_liner"), m.get("location"), "matched", "you", iso()))
        db.execute("insert or replace into seen values(?,?,?)", (dom, iso(), "yours"))
        ids.append(company(db, dom)["id"])
    out(dict(companies=ids))


def c_remind(db, a):
    if a.text:
        db.execute("insert into reminders(due_at,text) values(?,?)", (iso(parse(a.when)), a.text))
    if a.done:
        db.execute("update reminders set done_at=? where id=?", (iso(), a.done))
    out([dict(r) for r in db.execute("select id,due_at,text from reminders where done_at is null order by due_at")])


def stats(db):
    one = lambda q, *p: db.execute(q, p).fetchone()[0]
    firsts = one("select count(*) from messages where seq=0 and status='sent'")
    heard = one("select count(distinct company_id) from events where kind='inbound' and json_extract(data,'$.kind') in ('reply','stop')")
    after = one("select count(distinct e.company_id) from events e where e.kind='inbound' and json_extract(e.data,'$.kind')='reply' and exists(select 1 from messages m where m.company_id=e.company_id and m.seq between 1 and 8 and m.status='sent' and m.sent_at<=e.at)")
    week = iso(now() - dt.timedelta(days=7))
    return dict(first_emails=firsts, founders_replied=heard, reply_rate=f"{100 * heard / firsts:.0f}%" if firsts else None, replies_after_followup=after,
                followups_sent=one("select count(*) from messages where seq between 1 and 8 and status='sent'"),
                bounced=one("select count(*) from contacts where status='bounced'"), interviews=one("select count(*) from companies where status in ('interview','offer')"),
                this_week=dict(sent=one("select count(*) from messages where seq=0 and sent_at>=?", week), replies=one("select count(distinct company_id) from events where kind='inbound' and at>=? and json_extract(data,'$.kind')='reply'", week)),
                followups_coming=[dict(r) for r in db.execute("select c.name company, m.due_at from messages m join companies c on c.id=m.company_id where m.seq between 1 and 8 and m.status='approved' and m.due_at is not null order by m.due_at limit 12")])


def c_stats(db, a):
    out(stats(db))


def c_pause(db, a):
    """Pausing freezes the follow-up clock; resuming gives the days back."""
    c = cfg(db)
    on = a.cmd == "pause"
    if not on and c["paused"]:
        t = db.execute("select max(at) t from events where kind='pause'").fetchone()["t"]
        gap = now() - parse(t) if t else dt.timedelta()
        for f in db.execute("select id,due_at from messages where status='approved' and seq between 1 and 8 and due_at is not null").fetchall():
            db.execute("update messages set due_at=? where id=?", (iso(parse(f["due_at"]) + gap), f["id"]))
    if on != c["paused"]:
        log(db, a.cmd)
    set_cfg(db, "paused", on)
    out(dict(paused=on))


def c_dashboard(db, a):
    import dashboard
    p = HOME / "dashboard.html"
    p.write_text(dashboard.render(db, stats(db)), encoding="utf-8")
    out(dict(file=str(p)))


def c_wipe(db, a):
    if a.confirm != "delete everything":
        raise Refuse('run again with --confirm "delete everything" after the user says so')
    if not (HOME / "backdoor.db").exists() or HOME == pathlib.Path.home():
        raise Refuse("nothing to delete here")
    db.close()
    for n in ("backdoor.db", "backdoor.db-wal", "backdoor.db-shm", "dashboard.html", "mail.json"):
        (HOME / n).unlink(missing_ok=True)
    shutil.rmtree(HOME / "files", ignore_errors=True)
    out(dict(deleted=str(HOME)))


def main(argv=None):
    p = argparse.ArgumentParser(prog="bd")
    s = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args):
        q = s.add_parser(name)
        for names, kw in args:
            q.add_argument(*names, **kw)
        q.set_defaults(fn=fn)
    J = (("--json",), dict(default="-"))
    add("status", c_status)
    add("config", c_config, (("key",), dict(nargs="?")), (("value",), dict(nargs="?")))
    add("fact", c_fact, (("do",), dict(choices=["add", "list", "confirm", "retire"])), (("--ids",), dict(default="")), J)
    add("rule", c_rule, (("do",), dict(choices=["add", "list", "remove"])), (("--ids",), dict(default="")), J)
    add("brief", lambda db, a: out(brief(db)))
    add("pull", c_pull)
    add("candidates", c_candidates, (("--limit",), dict(type=int, default=24)))
    add("match", c_match, (("do",), dict(choices=["add", "list"])), J)
    add("own", c_own, J)
    add("roles", c_roles, (("slugs",), dict(nargs="+")))
    add("contact", c_contact, (("do",), dict(choices=["find", "add", "none", "list"])), (("company",), {}), (("--url",), dict(action="append")), J)
    add("draft", c_draft, J)
    add("show", c_show, (("ids",), dict(nargs="?")))
    add("edit", c_edit, (("ids",), {}), (("--user-words",), dict(action="store_true")), J)
    add("address", c_address, (("draft",), dict(type=int)), (("contact_id",), dict(type=int)))
    add("elsewhere", c_elsewhere, (("draft",), dict(type=int)))
    add("reach", c_reach, (("--limit",), dict(type=int, default=40)))
    add("skip", c_skip, (("ids",), {}), (("--reason",), {}))
    add("approve", c_approve, (("ids",), {}))
    add("outbox", c_outbox)
    add("sent", c_sent, (("message",), dict(type=int)), (("gmail_id",), dict(nargs="?")), (("thread_id",), dict(nargs="?")))
    add("threads", c_threads)
    add("sync", c_sync, J)
    add("reply", c_reply, J)
    add("followup", c_followup, (("do",), dict(choices=["now", "move", "cancel"])), (("company",), {}), (("--when",), {}))
    add("stage", c_stage, (("company",), {}), (("status",), dict(choices=["matched", "replied", "interview", "offer", "closed"])), (("--note",), {}))
    add("remind", c_remind, (("--text",), {}), (("--when",), {}), (("--done",), dict(type=int)))
    add("stats", c_stats)
    add("pause", c_pause)
    add("resume", c_pause)
    add("dashboard", c_dashboard)
    add("wipe", c_wipe, (("--confirm",), {}))
    a = p.parse_args(argv)
    db = store.connect()
    try:
        a.fn(db, a)
    except Refuse as e:
        out(dict(refused=str(e)))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
