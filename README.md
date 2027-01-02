# Brainshard

**Drop-in multi-modal intelligence in a tiny package that can run anywhere.**

Brainshard is an agent loop you put inside your own program: a coding agent, a web page, a live conversation that uses the computer. It is a library, written in [Blood](https://github.com/anomalyco/blood), and it ships no user interface.

**It isn't usable yet.** The [design](docs/design.md) came first, and [throwaway experiments](https://github.com/brainshards/brainshard/issues/4) tested it. The real core is being built: so far it takes turns with a model over OpenAI's Responses API, asks the app's policy before each model call and each function call if there is one, asks its host to run the functions the model calls, and saves everything to a log. It can also hold a spoken conversation over OpenAI's Realtime API, and have functions run beside it, or make a single call with no loop, for text, an image, speech or a transcript. From Python it can do all of this except ask a policy, and in a web page it can hold a text conversation with functions; no package is published yet.

## Building

You need Blood v0.0.30.

```text
blood check
blood test
```

To call it from C or another language, build the native library. [The C interface](docs/design.md#the-c-interface-as-built) says how, and what it can do so far. `python3 native/boundary/run.py` tests it.

For Python, build a wheel with `python3 -m pip wheel --no-deps -w dist ./python`. Installing the wheel needs no Blood. [The Python package](docs/design.md#the-python-package-as-built) says how to use it, and `python3 python/tests/run.py` tests it.

For a web page, `python3 web/build.py` builds `web/brainshard.wasm`, which `web/brainshard.js` loads. [The page library](docs/design.md#the-page-library-as-built) says what the build needs and how to use it. `python3 web/tests/run.py` tests it in Chrome, and [`samples/page`](samples/page) is a page whose agent uses one of the page's own functions.

## Licence

[MIT](LICENSE)
