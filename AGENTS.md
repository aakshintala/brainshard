This is a Blood workspace; `workspace.blood` lists its packages.

- Run `blood check` and `blood test` after every edit.
- `blood guide` covers the language, `blood guide std` the standard library, `blood guide list` every topic.
- Read `docs/design.md` before changing how anything behaves, and change it in the same pull request.
- `core/` is the loop. It keeps `caps: []`. Never call `std.perf.now_ns()` or `dbg()` there: the compiler allows both, but one reads a real clock and the other prints.
- Test through the one harness: add a case as data, never a copied test function. Tests use only the core's inputs, requests and events. See "Tests" in `docs/design.md`.
- If the code's shape or interface fights you, add a line to `docs/what-got-in-the-way.md` in the same pull request.
- Everything here is public. Put no secret, email address, host name or home path in code, commits or docs.
- Read `docs/agents/issue-tracker.md` before creating, claiming or closing an issue or ticket. It also says which branches are never merged.
