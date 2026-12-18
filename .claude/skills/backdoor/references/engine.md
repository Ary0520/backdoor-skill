# Engine commands and JSON shapes

`bd` = `python3 <skill folder>/engine/bd.py`, as defined in SKILL.md. JSON on stdin: `bd match add <<'J'` ... `J`. You should not need to read the source.

```
fact add      [{"kind":"win|work|skill|study|link|status","text":"","source":"url, file or 'user said'"}]
fact confirm|retire --ids 1,2 (confirm also takes all)      fact list
rule add      {"kind":"ban|style","text":"","slot":"sign-off"}        rule list | remove --ids 3
config        [key] [value]   lists are comma separated
match add     the scout's array, as it is. Returns kept, passed, unread
own           [{"company":"","domain":"acme.com","one_liner":"","location":""}]
roles         acme acme-inc          open jobs from public boards; try likely board names
contact find  <company> [--url page ...]
contact add   <company>  {"name":"","role":"","email":"","source_url":"page that prints it"}   or {"email":"","said":true} if the person typed it
contact none  <company>
draft         {"company":1,"contact_id":4,"subject":"","body":"","followups":["",""],"fact_ids":[2],"evidence":[{"url":"","text":""}],"attach":false}
              contact_id null saves it without an address: shown, never sent by email
              "new_contact":true after a bounce
show [ids]    prints cards and marks that exact text as seen
edit 4        {"0":{"subject":"","body":""},"1":{"body":""}}    0 first email, 1 and 2 follow-ups    --user-words when the wording is theirs
address 4 <contact_id>      give a waiting draft an address, then show again
elsewhere 4                 they sent it themselves (LinkedIn); follow-ups become reminders
approve 4,5 · outbox · sent <message> · skip 4 --reason ""
threads       what to check
sync          {"thread_id":"","company_id":1,"messages":[{"id":"","from":"","date":"","subject":"","body":"","back_on":"2026-12-29"}]}
              pasted by the person? Use id "pasted-1" and the sender's address. Include a date to come back on only if the message states one
reply         {"company":1,"body":"","attach":false}
followup now|move|cancel <company> [--when ISO]      stage <company> matched|replied|interview|offer|closed [--note ""]
remind --text "" --when ISO | --done 2               stats · dashboard · pause · resume · wipe
```

`{"refused": ...}` means no, with the reason and usually the way forward. `{"saved": false, "fix": ...}` means the text needs work.
