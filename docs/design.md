# Design

How Brainshard is meant to work. None of it is built yet. "Settled" can still be reopened with a reason; "Open" lists what nobody has decided.

## What it is

A program gives Brainshard some work, with the models and tools it may use. Brainshard runs the loop between them, records everything, survives a restart and reports the result.

## Settled

- **It is a library with no user interface.** A program with a screen builds that screen on the events the library sends.
- **It must run anywhere:** in a terminal program, a web page, a phone app, or inside a program written in another language.
- **The core is only the loop.** Everything around it is a part that can be replaced. The library ships a ready-made version of each part, and a program includes only the ones it uses.
- **Every kind of model is supported from the first version:** ones that stream an answer, ones that take minutes and run as a job, and live ones where input and output flow at once.
- **It is written in Blood** and follows each Blood release. The version in use is written in the repo.
- **Encryption stays outside the core.** Native programs start with Mbed TLS, client only. In a web page, the browser does it.

## The core

The core has no clock, file, network or thread. It is a state machine: the program (the *host*) hands it an input, and it returns a list of requests and events.

```text
          inputs: user message, model output, tool result, "saved", "the time is now"
  host  ------------------------------------------------------------------>  core
        <------------------------------------------------------------------
          requests: save, call model, run tool, start job, wait until
          events: turn started, text arrived, tool finished, turn ended
```

- **Requests carry an id,** and the answer names it. A late answer to a request that was cancelled, or that was made before a restart, is ignored.
- **The host does all the work with outside effects,** so the same core runs in a browser, a phone app or a server.
- **The compiler checks this.** The package declares `caps: []`, so using a host service is a compile error. `std.perf.now_ns()` and `dbg()` get past that check, so a lint of our own has to ban them.
- **Content is typed, not interpreted.** Text, images, sound, video and other files carry a media type. Large content is stored by the host, and the core holds only its id.

## The parts

| Part | Its job |
|---|---|
| Model | Talks to one provider and says what it takes in, what it gives out, and whether it streams, runs as a job or is live |
| Tools | Runs what the model asks for |
| Store | Saves the log in order and says when it is safe |
| Prompt | Turns the history into what the model is sent |
| Compaction | Decides when and how to shorten the history |
| Review | Allows or refuses a tool call before it runs |

## Rules the loop must keep

Each rule needs a test. The first four also need a property test over random orders of events, and a model check. The ticket that builds the loop sets the model check's limits and states them.

1. **Save first.** Nothing with an outside effect starts until the record that leads to it is saved. This covers tools, jobs, ordinary model calls and opening a live session. For model calls it adds one save to each call; that cost has to be measured.
2. **Never run a tool twice.** If a crash leaves a tool call without a result, its outcome is recorded as unknown. The model is told, and decides what to do.
3. **Every turn ends,** as done, cancelled, failed or unknown. That includes when the host cannot do what it was asked. If the host's timer fails while a job is running, the turn ends as failed; the job's id stays in the log, so the job can be checked again later. If a save fails, the turn also ends as failed: the program is told, and nothing that waits on that save starts. That ending is not recorded, because the store cannot take it. A rebuild from what was saved finds the turn still open and carries on under rules 2, 4 and 5.
4. **Any start of the log is a valid state.** Rebuilding from the first *n* records gives an agent that can carry on, for every *n*.
5. **Never pay for a job twice when it can be avoided.** The intent is saved before a job starts, and its id as soon as it is known. After a restart, the loop checks on that job. If the id was never saved, the job starts again only when the provider treats the same key as the same job. Otherwise its outcome is unknown.
6. **Keep what was heard.** When someone interrupts a live model, the log keeps what was played, not everything that was generated.
7. **A slow tool doesn't silence a live conversation.** It runs beside it.

## Where it runs

The aim is to test every platform we claim. Support differs in Blood v0.0.28:

| Platform | In Blood | Our tests |
|---|---|---|
| Linux x86-64 and arm64, macOS on Apple silicon | Supported | Every change |
| Web page, in Chrome and Safari | Builds for it | Every change |
| Windows x86-64 | Experimental | Every change; failures don't block at first |
| iOS | Builds for it | In the simulator, once the loop runs |
| Android arm64 | Builds for it, but not as a static library | In the emulator, once the loop runs |
| Windows arm64 | Builds for it only | Later |

## Proving it

Three small example programs, outside the library, are built alongside it: a coding agent without a screen, an agent in a web page, and a live agent that uses a computer. If one of them needs a change to the loop that serves only that program, the design is wrong.

## Open

- **How an Android app includes the library,** given that Blood builds no static library for it. This is the biggest risk to running anywhere, so it is tried early.
- **World models.** They should fit the live kind, but nobody has tried one here.
- **What each Blood release costs to follow.**
- **How an agent asks for help from another agent,** and how limits on spending are shared between them.
- **Whether code mode belongs in the ready-made tools.** In code mode, the model writes a short script that calls its tools.
- **The interface for programs in other languages.** C is the likely first one.
