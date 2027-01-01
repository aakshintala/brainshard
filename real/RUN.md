# The run against the real OpenAI service

You need: Linux x86-64 (glibc 2.34 or newer), Python 3.14, git, this folder (`work.patch`, `libembed.so`, `RUN.md`), the five speech files, and an OpenAI key. Nothing is installed. About 10 minutes, and about $0.65 by our estimate. The guard stops everything at $4 spent plus set aside, over all runs together. Set the $5 limit on the OpenAI project as well: the guard is the first fence, that is the second.

## 1. Set up

Run all commands from one new folder. `HAND` is the folder that this file is in, `SPEECH` the one with `hello.pcm`, `story.pcm`, `stop.pcm`, `weather.pcm` and `first.pcm` (24 kHz, mono, s16le).

```sh
HAND=/path/to/this/folder
SPEECH=/path/to/speech
git clone https://github.com/brainshards/brainshard.git
git -C brainshard checkout 4d3c574301178f20677e2467f85edd668be66921096a69726c314258e92c0a40
git -C brainshard apply "$HAND/work.patch"
cp "$HAND/libembed.so" brainshard/real/
cd brainshard/real
python3 --version
```

It should print `Python 3.14` and some number. If `git apply` complains, the checkout is not the commit named here: stop.

## 2. Without the real service, for nothing

```sh
python3 tests.py ./libembed.so wire
python3 tests.py ./libembed.so guard
python3 tests.py ./libembed.so edge
python3 tests.py ./libembed.so key
python3 tests.py ./libembed.so breaks
```

About 90 seconds in all. They use a local stand-in, made-up keys, and ledgers of their own. Each ends with `wire: all good`, `guard: all good`, and so on. If one says `BAD`, do not go on. `wire` needs the `openssl` program; if that is missing, it stops with `FileNotFoundError`, and only the TLS tests are missing.

## 3. The key and the ledger

Put the key in a file without typing it into a command. Then make the ledger, once:

```sh
(umask 077; cat > ../../key)          # paste the key, Enter, Ctrl-D
python3 scenes.py ledger --ledger ../../ledger
run() { python3 scenes.py "$1" --key-file ../../key --speech "$SPEECH" --out ../../out --ledger ../../ledger $BASE; echo "exit $?"; }
```

It should print `ledger: made, nothing spent`. **Never delete, copy back or edit the ledger**, whatever happens: it is how the next command knows what was spent. The same `ledger` command shows the sums at any time.

To rehearse all of step 4 for nothing, do step 3 in another folder with any made-up key of 20 letters or more, and point `run` at the stand-in (`BASE` is empty otherwise, and then the address is OpenAI's; no other address is accepted but a loopback one):

```sh
python3 tones.py ../../tones; SPEECH=../../tones
python3 standin.py --key-file ../../key --records ../../records > ../../port &
sleep 1; BASE="--base http://127.0.0.1:$(cat ../../port)/v1"
```

Afterwards `kill %1; BASE=`, and set `SPEECH` again. Do not use the rehearsal's ledger, `out` or key for the real run.

## 4. The scenes

One after the other, in this order. Never two at once: the account's rate limit is not known.

| command | takes | about | it should show |
|---|---|---|---|
| `run talk` | 30 s | $0.10 | an answer with Paris; a long reply `cancelled: turn_detected`, with less heard than made; a short last reply |
| `run errors` | 20 s | $0.03 | `401 invalid_api_key` twice, `unknown_parameter` twice, `conversation_already_has_active_response` |
| `run work` | 60 s | $0.10 | `news: hand_over done`, `news: make_picture done`, and a picture in the scene's folder |
| `run late` | 75 s | $0.18 | "Let me look", other turns, then the weather some 30 s later; then news after a reply that it arrived in |
| `run drop` | 60 s | $0.07 | a reply `lost`, then `first` answered right; the weather told after the second cut |
| `run kill` | 45 s | $0.06 | `killed with SIGKILL`, then `first` answered right, and the second agent's work done |
| `run history` | 20 s | $0.10 | `100 entries: accepted`, `1000 entries: accepted`, both answering `Marigold` |

Each scene prints what was said, a line for each check, and last:

```
talk: GOOD, 20 s; cost $0.0697, set aside and never reported $0.0000; all runs: spent $0.0697 and set aside $0.0000 of $4.0000
exit 0
```

`drop` and `kill` always leave some money set aside (about $0.15 and $0.08 here): a cut reply has no usage report. Words, times and sums will differ from the ones here. After each scene look at the last line, and after the first also at the usage page of the OpenAI project: it should be no more than the ledger's "spent" plus "set aside". If it is more, stop.

## 5. If it differs

| exit | means | do |
|---|---|---|
| 0 | every check is good | go on |
| 1 | a line says `BAD`, or the scene stopped waiting for something | keep the folder, go on with the next scene; repeat this one once at the end |
| 3 | four minutes were over | keep the folder; repeat once |
| 4 | the guard refused | stop. That is the limit, or a damaged ledger; the line says which. Do not make a new ledger |
| 5 | the service refused | the line says why, see below |

- `401` in any scene but `errors`: the key file is wrong. `403` or `model_not_found`: the project may not use that model. The names are at the top of `money.py`, with their prices: change both together.
- `invalid_request_error` or `unknown_parameter` on the first connection: the service does not take a field that we send. Its name is in the message, and in `recording.jsonl`. Stop, and report it: every other scene would fail the same way.
- `429` or `insufficient_quota`: a request that is refused for its rate is tried again by itself. If it keeps on, wait a minute. With no credit, stop.
- `others can read the key file`: `chmod 600 ../../key`.
- A check that is `BAD` only because the model chose other words, or did not call a function: repeat the scene once.
- `waited in vain for …`: look at the end of `recording.jsonl` for the last thing that the service said.
- Ctrl-C is safe at any time. What was under way stays set aside.

`python3 probe.py <key file> <ledger> <out folder> <result file>` was added after the first run. It tells two of the recorded histories to new sessions in three forms, five times each, and costs money too.

The recordings of the paid run are in `recordings/`, with sound, ids and keys taken out. `late-1` and `drop-1` stopped early because those two scenes counted replies too late; `scenes.py` is corrected, and `late-2` and `drop-2` are the repeats.

`python3 scenes.py check ../../out/talk-1` holds a log against its recording again, for nothing (not the sums of the ledger).

## 6. Afterwards

Hand back `../../out` and `../../ledger`. Look first that the key is in neither; this prints only file names, and should print none:

```sh
grep -rlFf ../../key ../../out ../../ledger
```

`out` holds the words that were said, and the picture, but no sound. Then delete the key file, and the key at OpenAI.
