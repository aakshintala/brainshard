# Brainshard

**Drop-in multi-modal intelligence in a tiny package that can run anywhere.**

Brainshard is an agent loop you put inside your own program: a coding agent, a web page, a live conversation that uses the computer. It is a library, written in [Blood](https://github.com/anomalyco/blood), and it ships no user interface.

**It isn't usable yet.** The [design](docs/design.md) came first, and [throwaway experiments](https://github.com/brainshards/brainshard/issues/4) tested it. The real core is being built: so far it takes plain turns with a model over OpenAI's Responses API, and saves them to a log. A conversation can declare functions, but the model can't call them yet. Nothing sends its requests to a real service yet.

## Building

You need Blood v0.0.30.

```text
blood check
blood test
```

## Licence

[MIT](LICENSE)
