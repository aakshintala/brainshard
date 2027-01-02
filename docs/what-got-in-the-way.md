# What got in the way

While the core is first built, this list collects whatever slows us down or fits badly: an interface that fights its caller, a part someone wants on its own, a slow build, a test that is hard to write. The architecture is chosen from it. See "Proving it" in [design.md](design.md).

Add a line in the pull request that met the problem. Say what you were doing, what got in the way, and what it cost. Don't fix the architecture there.

- **Test failures in a shared harness don't show the values.** While building the first harness for the core, a wrong number in a case failed with only the case's name, because `std.test.assert_eq` does not print what it got and what it wanted. It cost one extra look at each wrong case.
- **Changing one field inside the core's state means taking the whole state out and putting it back.** While a reply streams in, its parser lives inside the state enum, and `match` can't change what it looks at. Each status and each piece of bytes swaps the state out and back in, and an early return that forgets to put it back would leave the core ready in the middle of a turn.
- **A case is source code, and the harness's made-up world is private to the core's tests.** `drive/` has to save a session as a case and play the same world. It could not use either: it writes Blood source, quoted by hand, into `core/saved_tests.blood`, and has a second made-up world of its own. Cost: a change to `Case` or to `World` has to be made in `drive/session.blood` too.
