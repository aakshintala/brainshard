This is a Blood workspace; `workspace.blood` lists its packages.

- Run `blood check` and `blood test` after every edit.
- `blood guide` covers the language, `blood guide std` the standard library, `blood guide list` every topic.
- Read `docs/design.md` before changing how anything behaves, and change it in the same pull request.
- Try the core by hand with `blood run drive.main -- drive/turn.txt`, or type the steps on standard input; `save NAME` adds the session to the core's cases. The steps are in `docs/design.md`, "Driving the core by hand".
- `core/` is the loop. It keeps `caps: []`. Never call `std.perf.now_ns()` or `dbg()` there: the compiler allows both, but one reads a real clock and the other prints.
- Add a test as a case, which is data, to the harness that fits; never copy a test function. Tests of the core use only its inputs, requests and events. See "Tests" in `docs/design.md`.
- If the code's shape or interface fights you, add a line to `docs/what-got-in-the-way.md` in the same pull request.
- Everything here is public. Put no secret, email address, host name or home path in code, commits or docs.
- Read `docs/agents/issue-tracker.md` before creating, claiming or closing an issue or ticket. It also says which branches are never merged.
