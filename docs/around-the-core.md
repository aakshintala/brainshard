# Brainshard: what goes around the core

Ideas for what surrounds the core of Brainshard, as they stood on 31 December 2026. This is a draft to be corrected, not a plan, and nothing in it is built beyond throwaway experiments. **Proposed** marks a suggestion that has not been agreed. The premises are what the ideas rest on, and most are untested.

Three words used below:

- **Core:** the engine. It runs the agent but never touches the network, files or clock itself.
- **Kit:** the ready-made parts around the core, such as retries and storage.
- **Bindings:** the thin piece that makes both feel natural in each language.

## Goals

**Be SQLite for agents.** A small, dependable library that runs anywhere, inside anything. We provide the tools; builders do whatever they want with them.

### The shape

- The kit is written once, in Blood. Every language gets access to both the core and the kit.
- On the web, the same code runs as WebAssembly with a small piece of JavaScript.
- TypeScript, Python, C and Rust come first, beside the native Blood API. The TypeScript package is published as plain JavaScript with its types, so a page with no build step can use it too.
- The kit never blocks the program it lives in. From the first version it can wait in three ways: on a background thread, inside the app's own event loop, or through the app's own network code. The thread comes from the app's language, because a library written in Blood can't own one. In a web page it is a worker.
- Five test programs prove this: a web page, a Python server running many agents, a game loop in C, a plug-in that is loaded and unloaded repeatedly, and a script on a small computer that is killed and resumed.

### What a developer gets without setting anything

- **On:** what keeps a run going. That means retries, shortening long conversations, and caching.
- **Off:** what refuses work, writes to disk or adds a second model. That means spending limits, saving, and the reviewer.

### The tools

- **Models:** the code for talking to each kind of model API is ours. The list of models and prices comes from models.dev, used as directly as possible. A copy ships inside and the app can supply a newer one. The library never downloads it by itself.
- **Scripts:** the kit has a place for running short scripts written by the model. What a script could do is checked before it runs. Each function says which of its targets must be visible in advance; a rule can check the others while the script runs.
- **Saved runs:** save everything that went in and out, with its timing, and play it back without a real model. This includes live conversations.
- **Looking inside a run:** a small command explains what an agent did, as text or JSON.
- **Several agents:** start another agent, message it, stop it, and share a spending limit.
- **Saved-run format:** published, and kept stable from version 1.0, once real apps have used it.

## Non-goals

- A managed platform or hosted service.
- The server a web page needs to keep its model key secret. We let builders point Brainshard at theirs, and give a short example.
- Deciding how teams of agents are organised. One conversation handing a task to an agent of its own is not a team; see "The log" in [the design](design.md).
- Deciding what an app's tests check, or when they fail. Tools for editing recordings are out too.
- Publishing our own list of models.
- Designing the scripting language here. It is its own project.

## Premises

If one of these is wrong, part of the above changes.

1. Blood can produce a library that is small and dependable on every platform we name. For Android, Blood can since v0.0.29, by its release notes; we have not tried it.
2. One design can serve all three ways of waiting. A rough live core did, in Python, Node and Chrome, with the same log every time ([the experiment](https://github.com/brainshards/brainshard/issues/11)). The code around it was written by hand for each language, so a kit written once in Blood is still untested.
3. models.dev stays open, accurate enough and in a format we can rely on.
4. Checking what a script could do before it runs will reduce the need for a reviewer model. This is untested.
5. The whole kit stays small enough for a web page. We have not measured its size. The live core alone is 71 KB compressed.
6. A live conversation can be saved with enough timing to play it back faithfully. This is untested.

## Open questions

1. **Ready-made functions:** which ones ship? **Proposed:** files and search, working on storage the app provides, with shell commands separate and only outside the browser. Connecting to outside tool servers (MCP) and fetching web pages were also suggested.
2. **Scripting language:** which one? It should be small, about as fast as Lua, and need no large runtime. **Proposed** starting point: Lua 5.4.
3. **One file or several:** does each release come as one library, or several loaded when needed? **Proposed:** several files from one release, with no plug-in system yet.
4. **Corrections to models.dev:** do we keep a small file of our own fixes until they are accepted there? **Proposed:** yes, with the app's own facts always winning.
5. **New model addresses:** may an updated list change where a key is sent? **Proposed:** only if the app agrees.
6. **Recording live calls:** **Proposed:** sound and video are saved only if the developer turns that on, because they contain people's voices.
7. **Names:** are "core", "kit" and "bindings" the right words?
