# When something comes back

`sync` has already stopped the follow-ups. Lead with the news, in one line, then quote their words.

## Read it, then offer one next step

- **Yes, or a question.** Draft a reply now; speed matters. Answer exactly what they asked, offer two or three real time slots in their time zone (ask the person, do not assume), stop. Then offer the call brief.
- **"Not now", "later", "March".** Thank them in one or two lines. `remind` for the date they gave. No more follow-ups.
- **No.** Reply within a day: thanks, no argument, and one question: do they know one founder working on the same problem? Add two lines they could forward. Then `stage <company> closed`.
- **Wrong person.** Ask for nothing more than the right name. A new address they give you counts as printed by them: save it with the thread as the reason, after the person types it.
- **Out of office.** Nothing to do. Pass `back_on` (YYYY-MM-DD) to `sync` when the message gives a date.
- **Bounce.** The address is dead. Look for another founder at the same startup with `contact find`, write a fresh draft with `"new_contact": true`, and ask again. Never retry by pattern.
- **Annoyed, or asks you to stop.** Closed for good. No reply, no second founder at that company.

Replies use `bd.py reply` (`{"company": "", "body": "", "attach": false}`), then show and SEND like anything else. A reply to a founder is never sent on the strength of an earlier SEND.

## The call brief

When a call is booked, `stage <company> interview`, offer a reminder for the evening before, and write one page to `~/backdoor/files/<company>-brief.md`:

1. What they do, who pays, who they compete with, in five lines.
2. The founder: what they have built, what they have said lately.
3. The three questions they will most likely ask this person, with answers built from confirmed facts only. Include the weakest point in the fit and an honest answer to it.
4. A 30-day plan: what the person would measure, fix and ship first. Specific to this product.
5. Four questions to ask: runway, what good looks like in three months, who they would work with, how the decision gets made.
6. If a trial comes up: agree pay, hours, the deliverable and the decision date before starting.

Offer a mock interview: you play the founder, one question at a time, and say honestly which answers were weak.

## The small thing

Before an email to a startup they really want, offer to make the dossier's `could_make` with them. It raises the odds more than any rewording. The person must understand it well enough to defend it on a call; if you built most of it, the email must not claim otherwise.
