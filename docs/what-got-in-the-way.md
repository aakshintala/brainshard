# What got in the way

While the core is first built, this list collects whatever slows us down or fits badly: an interface that fights its caller, a part someone wants on its own, a slow build, a test that is hard to write. The architecture is chosen from it. See "Proving it" in [design.md](design.md).

Add a line in the pull request that met the problem. Say what you were doing, what got in the way, and what it cost. Don't fix the architecture there.

- **Building a long request is slower than the prototype figure.** On the first real-core native measurement, a roughly 3.8 MB conversation took 21.88 to 23.26 ms including host page copies, against 4.6 ms for the earlier in-memory prototype. The workloads and machines are not controlled alike, so this is a signal to investigate, not a direct benchmark comparison.
- **Test failures in a shared harness don't show the values.** While building the first harness for the core, a wrong number in a case failed with only the case's name, because `std.test.assert_eq` does not print what it got and what it wanted. It cost one extra look at each wrong case.
- **Changing one field inside the core's state means taking the whole state out and putting it back.** While a reply streams in, its parser lives inside the state enum, and `match` can't change what it looks at. Each status and each piece of bytes swaps the state out and back in, and an early return that forgets to put it back would leave the core ready in the middle of a turn.
- **A new field on an input or an event means editing every case that names it.** The function list went into `Input.Start` and `Event.Opened`, and the fields of an enum can't have defaults. Each existing case that spells out either one had to say that it has no functions, though most of them have nothing to do with functions.
