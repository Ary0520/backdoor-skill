# backdoor-skill

A startup job agent that runs inside Claude Code. It learns your background, finds startups that fit, finds the founder, writes the email and two follow-ups, and sends nothing until you type SEND.

## Use it on a computer

1. Clone this repo, or pick it in the Claude desktop app.
2. Open Claude Code in the folder. Say yes when it asks whether you trust it: the safety checks are hooks, and they need that.
3. Type `/backdoor`.

There is nothing to install. It needs Python 3.10 or newer, on Linux, macOS or WSL. Any Claude account works.

To have `/backdoor` in every folder, not only this one:

```bash
mkdir -p ~/.claude/skills ~/.claude/agents
cp -r .claude/skills/backdoor ~/.claude/skills/
cp .claude/agents/backdoor-*.md ~/.claude/agents/
```

That copy then wins over the one in this repo, so run it again after an update.

## Use it in the browser (claude.ai/code)

Not tested there yet. On each new Claude account, once:

1. Connect GitHub and install the Claude GitHub App on this repo. Private repos need it.
2. In the environment settings, change **Network access** from Limited to **Full**. Otherwise it cannot read startup sites.

Browser sessions start from a clean copy of the repo, so your profile and history do not carry over. Use a computer for a real search.

## Where your data is

In `~/backdoor` on your computer, never in this repo: your facts, drafts, who you wrote to, and the Gmail app password if you set one up. It does not depend on your Claude account. For a new computer, copy that folder across yourself. Keep it out of git.

## Sending

By default it opens a filled-in Gmail window and you press send. To let it send, follow up and check replies by itself, set up a personal Gmail app password: see `.claude/skills/backdoor/references/sending.md`. The claude.ai connectors are blocked while it runs, in case they belong to an employer.

## Check it

```bash
python3 -m unittest discover -s .claude/skills/backdoor/engine/tests
```
