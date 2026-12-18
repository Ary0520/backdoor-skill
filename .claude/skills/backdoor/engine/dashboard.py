"""One local page: what needs you, what is moving, what came back."""
import html
import json

import store

CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#1d1c19;--dim:#6d6a62;--line:#e3e0d7;--go:#1f6f4a;--warn:#a35313}
@media(prefers-color-scheme:dark){:root{--bg:#171613;--card:#201f1b;--ink:#ece9e1;--dim:#9c978b;--line:#34322c;--go:#6fc79b;--warn:#e0a063}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 ui-sans-serif,system-ui,sans-serif}
main{max-width:980px;margin:0 auto;padding:40px 20px 80px}h1{font:500 30px/1.2 Georgia,serif;margin:0 0 4px}h2{font:500 20px/1.3 Georgia,serif;margin:44px 0 12px}
.dim{color:var(--dim)}.row{display:flex;flex-wrap:wrap;gap:28px;margin:24px 0}.row b{display:block;font:500 28px/1.1 Georgia,serif;font-variant-numeric:tabular-nums}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin:0 0 14px}.card h3{margin:0 0 4px;font-size:16px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.55 ui-sans-serif,system-ui,sans-serif;margin:10px 0;padding:12px 14px;background:var(--bg);border-radius:8px}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:9px 12px 9px 0;border-bottom:1px solid var(--line);vertical-align:top}th{font-weight:500;color:var(--dim);font-size:13px}
.scroll{overflow-x:auto}a{color:inherit}code{font:13px ui-monospace,monospace}.go{color:var(--go)}.warn{color:var(--warn)}details summary{cursor:pointer;color:var(--dim)}
"""
WORDS = dict(matched="found", drafted="draft waiting", contacted="waiting on them", replied="replied", interview="interview", offer="offer", closed="closed",
             needs_contact="address bounced", no_contact="no address found", candidate="found")


def render(db, st):
    import bd
    e = lambda s: html.escape(str(s if s is not None else ""))
    link = lambda u, t: f'<a href="{e(u)}" rel="noreferrer">{e(t)}</a>' if str(u or "").startswith("http") else e(t)
    day = lambda s: store.parse(s).astimezone().strftime("%-d %b") if s else ""
    c = store.cfg(db)
    p = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Job search</title><style>{CSS}</style><main>",
         "<h1>Your search</h1><div class=dim>" + ("Paused. Nothing goes out." if c["paused"] else f"Sending as {e(c['sender'] or 'nobody yet')}, up to {c['daily_cap']} new founders a day") + f". Updated {store.now().astimezone().strftime('%-d %b, %H:%M')}.</div>",
         "<div class=row>" + "".join(f"<div><b>{e(v)}</b><span class=dim>{k}</span></div>" for k, v in (
             ("founders emailed", st["first_emails"]), ("wrote back", st["founders_replied"]), ("reply rate", st["reply_rate"] or "-"), ("replies after a follow-up", st["replies_after_followup"]), ("interviews or offers", st["interviews"]))) + "</div>"]
    rep = db.execute("select c.name, e.at, e.data from events e join companies c on c.id=e.company_id where e.kind='inbound' and json_extract(e.data,'$.kind')='reply' order by e.at desc limit 10").fetchall()
    if rep:
        p.append("<h2>They wrote back</h2>" + "".join(f"<div class=card><h3 class=go>{e(r['name'])}</h3><span class=dim>{e(json.loads(r['data'])['sender'])}, {day(r['at'])}</span><pre>{e(json.loads(r['data'])['text'])}</pre></div>" for r in rep))
    p.append("<h2>Waiting for your SEND</h2>")
    drafts = db.execute("select distinct batch from messages where status in ('draft','shown') order by batch").fetchall()
    for d in drafts:
        rs = db.execute("select * from messages where batch=? order by seq", (d["batch"],)).fetchall()
        co = bd.company(db, rs[0]["company_id"])
        ct = db.execute("select * from contacts where id=?", (rs[0]["contact_id"],)).fetchone()
        m = db.execute("select * from matches where company_id=?", (co["id"],)).fetchone()
        rest = "".join(f"<pre>{e(bd.full(db, r)['body'])}</pre>" for r in rs[1:])
        p.append(f"<div class=card><h3>{e(co['name'])} <span class=dim>draft {d['batch']}{', ' + str(m['score']) + '/100' if m else ''}</span></h3>"
                 + (f"<div>{e(m['why'])}</div>" if m else "") + (f"<div class=dim>To {e(ct['name'] or ct['kind'])}, {e(ct['email'])}, {link(ct['source_url'], 'where the address is printed') if ct['source_url'] else 'address from you'}</div>" if ct else "<div class=warn>No address yet. Give one in chat, or send this yourself.</div>") +
                 f"<pre><b>{e(rs[0]['subject'])}</b>\n\n{e(bd.full(db, rs[0])['body'])}</pre>" + (f"<details><summary>{len(rs) - 1} follow-ups, sent only if they stay quiet</summary>{rest}</details>" if rest else "")
                 + "<div class=dim>In chat: " + (f"<code>SEND {d['batch']}</code>, " if ct else f"<code>sent {d['batch']} myself</code>, ") + f"<code>EDIT {d['batch']}</code> or <code>SKIP {d['batch']}</code></div></div>")
    if not drafts:
        p.append("<p class=dim>Nothing waiting.</p>")
    p.append("<h2>Every startup</h2><div class=scroll><table><tr><th>Startup<th>Fit<th>Why<th>Where it is<th>Next")
    for r in db.execute("select c.*, m.score, m.why, m.evidence, (select min(due_at) from messages x where x.company_id=c.id and x.status='approved' and x.due_at is not null and x.seq>0) nxt "
                        "from companies c left join matches m on m.company_id=c.id order by case c.status when 'offer' then 0 when 'interview' then 1 when 'replied' then 2 when 'needs_contact' then 3 when 'drafted' then 4 when 'contacted' then 5 when 'matched' then 6 else 9 end, m.score desc"):
        ev = (json.loads(r["evidence"]) if r["evidence"] else [{}])[0]
        cls = "go" if r["status"] in ("replied", "interview", "offer") else "warn" if r["status"] in ("needs_contact", "no_contact") else ""
        p.append(f"<tr><td>{link('https://' + (r['domain'] or ''), r['name'])}<br><span class=dim>{e(r['one_liner'])}</span><td>{e(r['score'] or '')}<td>{e(r['why'] or '')} {link(ev.get('url'), 'source') if ev.get('url') else ''}"
                 f"<td class={cls or 'dim'}>{e(WORDS.get(r['status'], r['status']))}<td>{'follow-up ' + day(r['nxt']) if r['nxt'] else ''}")
    p.append("</table></div></main></html>")
    return "\n".join(p)
