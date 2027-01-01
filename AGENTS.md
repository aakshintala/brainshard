This is a Blood workspace; `workspace.blood` lists its packages.

- Run `blood check` and `blood test` after every edit.
- `blood guide` covers the language, `blood guide std` the standard library, `blood guide list` every topic.
- Read `docs/design.md` before changing how anything behaves, and change it in the same pull request.
- `core/` is the loop. It keeps `caps: []`. Never call `std.perf.now_ns()` or `dbg()` there: the compiler allows both, but one reads a real clock and the other prints.
- Everything here is public. Put no secret, email address, host name or home path in code, commits or docs.
- Read `docs/agents/issue-tracker.md` before creating, claiming or closing an issue. It also says which branches are never merged.
