# What got in the way

While the core is first built, this list collects whatever slows us down or fits badly: an interface that fights its caller, a part someone wants on its own, a slow build, a test that is hard to write. The architecture is chosen from it. See "Proving it" in [design.md](design.md).

Add a line in the pull request that met the problem. Say what you were doing, what got in the way, and what it cost. Don't fix the architecture there.

- **Test failures in a shared harness don't show the values.** While building the first harness for the core, a wrong number in a case failed with only the case's name, because `std.test.assert_eq` does not print what it got and what it wanted. It cost one extra look at each wrong case.
- **Changing one field inside the core's state means taking the whole state out and putting it back.** While a reply streams in, its parser lives inside the state enum, and `match` can't change what it looks at. Each status and each piece of bytes swaps the state out and back in, and an early return that forgets to put it back would leave the core ready in the middle of a turn.
- **A new field on an input or an event means editing every case that names it.** The function list went into `Input.Start` and `Event.Opened`, and the fields of an enum can't have defaults. Each existing case that spells out either one had to say that it has no functions, though most of them have nothing to do with functions.
- **The core's harness knew exactly one waiting request, and the exact number of every entry.** Functions run side by side and run again after a crash, so neither holds any more. The harness now keeps a second list for running functions. For cases with functions it compares a restarted log without its run entries and numbers, and works out what the restart should add. That is the largest part of its new code, and one more thing that can be wrong.
- **Entry numbers are spelled out in every expected log.** A case with three rounds names each number by hand, and one more entry near the top changes all those after it.
