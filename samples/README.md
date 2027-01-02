# Python samples

These are demonstrations, not products. Both use the installed Python package and
made-up services; neither opens a network connection or needs a key. Build and
install the wheel as in the repository README, then from the repository root run:

```sh
python3 samples/coding_loop.py
python3 samples/live_screen.py
python3 -m unittest discover -s samples -p test_samples.py
```

The coding loop creates a disposable calculator project, reads its source and
runs its failing test, replaces the source through agent functions, then runs
the test again.
The live sample gives a conversation an in-memory screen and a `click` function.
Its fake live service directs two clicks, waits for each result, and sends an
assistant speech transcript. It uses text as the person's request, not a
microphone or real audio. The scripted services
illustrate the integration, not a model's ability to solve arbitrary problems.
