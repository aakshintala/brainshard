# Issue tracker

**We build in the open: all work on this repo can be followed in its GitHub issues.**

- **Work on the real core** is filed as a Yard ticket, and Yard opens a matching issue here. File it with `yard ticket new`, never with `--internal`, and don't open its issue by hand. The ticket's text is public, so write it for a reader outside. One ticket becomes one pull request. To change what it asks, edit the ticket.
- **Exploration** (the map and its questions) and reports from outside are plain GitHub issues. The rest of this page is about those.

Issues for this repo live on GitHub. Use the `gh` CLI for all operations. The repo is public, so every issue and comment is too: include no secret, email address, host name or home path. Say when a post was written by an AI agent.

## Conventions

- **Create an issue:** `gh issue create --title "..." --body-file <file>`.
- **Read an issue:** `gh issue view <number> --comments`.
- **Name code** by path and function or test name. Line numbers drift.
- **Change what an issue asks:** rewrite its body so that it says what is true now, then comment with what changed and why.
- **Close:** `gh issue close <number> --comment "..."`.

When a skill says "publish to the issue tracker", create a GitHub issue. When it says "fetch the relevant ticket", run `gh issue view <number> --comments`.

## Wayfinding operations

Used by the wayfinder skill. The **map** is one issue, and its tickets are **child** issues.

- **Map:** the issue labelled `wayfinder:map`.
- **Child ticket:** an issue linked to the map as a GitHub sub-issue, labelled `wayfinder:research`, `wayfinder:prototype`, `wayfinder:grilling` or `wayfinder:task`. Link it with `gh api --method POST repos/<owner>/<repo>/issues/<map>/sub_issues -F sub_issue_id=<id>`.
- **Blocking:** GitHub's own issue dependencies. Add one with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<id>`. A ticket is unblocked when everything blocking it is closed.
- **Ids:** both commands take the issue's database id, not its number. `gh api repos/<owner>/<repo>/issues/<number> --jq .id` prints it.
- **Claim:** add the label `wayfinder:claimed`, before any other work. GitHub does not let an app's token assign an issue to the app, so the label stands in for an assignee. Remove it if you stop without resolving the ticket.
- **Frontier:** the map's open children, in map order, without `wayfinder:claimed` and with no open blocker (`issue_dependencies_summary.blocked_by` is 0).
- **Resolve:** comment with the answer, close the ticket, then add one line with a link to "Decisions so far" on the map.

## Branches

- `experiment/<name>` holds throwaway code for a prototype ticket. It is never merged.
- `research/<name>` holds the findings file for a research ticket. It is never merged.
- What a ticket teaches us about the core goes into `docs/design.md` in its own pull request.
