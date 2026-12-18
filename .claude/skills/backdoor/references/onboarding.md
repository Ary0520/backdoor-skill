# Getting to know the person

Five minutes, one question at a time. Take whatever they have: a LinkedIn link, a resume file, a personal site, GitHub, a dictated paragraph, a screenshot.

## 1. Read their material

- **Resume or LinkedIn PDF**: read the file. On LinkedIn, their profile > More > Save to PDF gives the full thing.
- **LinkedIn link**: fetch it once. It usually returns little or nothing. Do not work around that; ask for the PDF or a paste.
- **Site, GitHub, writing**: fetch what they linked, and pages those link to. Their own links only. A search result with the same name is not them until something on the page ties it to their own links.

Say what you see in two lines straight away ("3 years of backend at a payments startup, led the ledger rewrite, right?"), then keep reading.

## 2. Save facts

`bd.py fact add` with a list. One claim per fact, in their words where possible, numbers exact, dates included, each with its source. Kinds: `win` (did a thing, with a result), `work` (role, dates), `skill`, `study`, `link`, `status` (location, visa, notice period).

Then show the list and ask what is wrong. Only confirmed facts can appear in an email. After they reply: `fact confirm --ids ...`, retire the wrong ones, add corrections with source `user said`. Ended jobs are written in the past tense.

If there are no numbers, ask once: "what changed because of your work: users, time, money, errors?" Good wins decide everything after this.

## 3. What they want

Ask only what the material did not answer, one at a time:

- Role, and the kind of problem. Up to ten search words go in `keywords` (role words, main skills, spaces).
- Stage and size: `stages`, `max_team`. Default is pre-seed to Series C, up to 200 people.
- Where: `locations`, `remote` (remote, office, either), `region` (us, in, both).
- Work status if they may need it: `visa`.
- What they will not do: `avoid` (words that rule a startup out). Their current employer always goes here, and its investors or close partners if they want the search quiet.
- A salary floor, if they have one: save it as a style rule for judging, never for emails.

## 4. How emails go out

Read `sending.md`. Ask whether general inboxes (hello@, team@) are acceptable when no founder address is printed: roughly half of startups print only those or nothing. If yes, `config general_inbox true`. Set `sign_name` and `sign_off` (name, then links, as plain text). Ask for two or three real messages they have written, for voice; save to `~/backdoor/files/voice.txt`.

## 5. Show something now

Run a first search and show matches before asking for anything else. End by showing one full draft, so they can judge the writing.
