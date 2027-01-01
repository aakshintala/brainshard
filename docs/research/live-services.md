# What live model services send and expect

## Summary

1. OpenAI and Google now each run two live designs: turn-based (Realtime API; `BidiGenerateContent`) and full-duplex, where both sides talk at once (GPT-Live; Gemini Live Duplex 1). Fake the turn-based pair first.
2. **Playback:** over WebSocket, OpenAI takes a played position from the client. Gemini documents no message for it and keeps what it *sent*.
3. **Resume:** Gemini has handles. I found no Realtime resume, so the host must rebuild the conversation.
4. **Slow functions:** both can keep talking, but a late result is handed back differently.
5. **Usage:** it isn't one continuous stream. Realtime reports per response, Gemini "periodically", and the duplex services report running totals.
6. **"Stop now":** Realtime has `response.cancel`; Gemini `BidiGenerateContent` documents no equivalent.
7. **Images:** Gemini takes up to 1 frame per second. I found no Realtime image rate.
8. **Design risk:** direct browser WebRTC sends sound past the host, which the design forbids.

All sources were read on 2027-01-01. I made no live calls, so this is documented behaviour, not observed traffic. "Inference" marks my own reasoning.

## 1. Opening, resuming and expiring

### OpenAI Realtime

- **Open:** connect to `wss://api.openai.com/v1/realtime?model=…` ([WebSocket guide][ows]). The server sends `session.created`; the client may send `session.update` ([conversations][oconv]), answered by `session.updated` ([events][ose]).
- **Locked setting:** the voice can't change once the model has produced audio ([conversations][oconv]).
- **Expiry:** sessions last at most 60 minutes ([conversations][oconv]). `session.created` can carry `expires_at` ([events][ose]).
- **Warning or close code at expiry:** not confirmed. Holding a session open for 60 minutes would settle it.
- **Drop:** I found no resume handle in the guides or event reference. The Python client can reconnect its socket and tracks unsent messages ([client][opy]), but I saw nothing there that restores the conversation.
- **Rebuild:** history can be re-added with `conversation.item.create`, except assistant audio messages ([client events][oce]).

### Gemini `BidiGenerateContent`

- **Open:** the first message is `setup`. The client should wait for `setupComplete` before sending more ([reference][gapi]).
- **Session limits without compression:** 15 minutes for audio, 2 minutes for audio with video. Context compression removes these limits ([sessions][gses]).
- **Connection limits:** about 60 minutes on `gemini-live-1` and `gemini-4-live`, with `goAway` at about 57; about 10 minutes on earlier models ([sessions][gses]). Another Google page still says about 10 minutes generally ([session reference][gbidi]), so make this configurable.
- **Idle limit:** 120 seconds without client messages or active model output closes the socket with code `1008` and no `goAway`. WebSocket pings don't count ([sessions][gses]).
- **Resume:** if `sessionResumption` is set, the server sends `sessionResumptionUpdate {newHandle, resumable}`. During generation or function calls, `resumable` can be false and `newHandle` empty; resuming from an older handle then loses some data ([reference][gapi]).
- **Handle life:** 2 hours after termination on `gemini-4-live` and earlier. `gemini-live-1` state is evicted after 1 hour with no client and doesn't survive a host restart ([sessions][gses]).
- **Knowing what was lost:** the client library defines `lastConsumedClientMessageIndex`, sent only in `transparent` mode ([types][gtypes]). `gemini-live-1` rejects that mode ([sessions][gses]).
- **Close codes:** `1007` bad input, `1008` policy or idle, `1011` quota, internal error or overrun ([reference][gapi]).

## 2. When the person interrupts

### OpenAI Realtime

The server's voice detection notices by default and cancels the response ([conversations][oconv]). Over WebSocket:

1. The server sends `input_audio_buffer.speech_started`.
2. The client stops playback, discards queued sound, and sends `conversation.item.truncate {item_id, content_index, audio_end_ms}`.
3. The server sends `response.done` with `status: "cancelled"`. The client shouldn't wait for it before step 2 ([conversations][oconv]). The reason is `turn_detected`, or `client_cancelled` after `response.cancel` ([events][ose]).
4. The server confirms with `conversation.item.truncated` ([events][ose]).
5. When speech ends, the server sends `speech_stopped` and `committed`, then starts a new response ([conversations][oconv]).

The relative order of steps 3 and 4 isn't documented, so the fake should vary it.

Details that matter:

- `response.output_audio.done` and `response.function_call_arguments.done` also fire on cancelled responses ([events][ose]). Neither "done" proves success.
- An `audio_end_ms` beyond the real audio length returns an error ([client events][oce]).
- Truncation removes the unplayed text but **doesn't provide a truncated transcript** ([conversations][oconv]).
- Over WebRTC and SIP, the server tracks playback and truncates by itself ([conversations][oconv]). It also sends `output_audio_buffer.started`, `.stopped` and `.cleared` ([events][ose]).
- OpenAI's own JavaScript client estimates played time as wall-clock time since the first audio, capped at the audio length. It skips truncation if everything appears played ([client][ojs]).

### Gemini `BidiGenerateContent`

- **Who notices:** server voice detection by default. If it is disabled, the client sends `activityStart` and `activityEnd`. `NO_INTERRUPTION` turns barge-in off ([reference][gapi]).
- **Order:** `interrupted`, then `turnComplete`, with no `generationComplete` for that turn. A normal turn has `generationComplete`, then `turnComplete`, possibly delayed for assumed playback ([reference][gapi]).
- **Transcripts:** the last output transcript arrives before `interrupted` or `generationComplete`. Exact ordering against audio isn't guaranteed ([reference][gapi]).
- **What history keeps:** "only the information already sent to the client" ([capabilities][gcap]). Audio is generated faster than real time ([reference][gapi]), so history can include unheard speech (inference).
- **Played position:** the `turnComplete` description mentions "playback status reporting" ([reference][gapi]), but I found no such field in the reference or the [Python types][gtypes]. Not confirmed; a published schema or Google's answer would settle it.

### Full-duplex services

- **Gemini Live Duplex 1** never sends `output.interrupted`. Google advises keeping about 250 ms of playback buffer and not cutting playback on local voice detection ([duplex][gdup]).
- **GPT-Live** over WebSocket sends audio with no timing fields and no "audio done" event ([WebSocket guide][ows]). I found no interruption event in its [reference][olref].

## 3. Function calls

| | OpenAI Realtime | Gemini `BidiGenerateContent` |
|---|---|---|
| Arrival | Streamed `response.function_call_arguments.delta` and `.done`; also in `response.done` with `call_id` ([conversations][oconv]) | One `toolCall` with a `functionCalls` list, matched by `id` ([reference][gapi]) |
| Talking meanwhile | Yes: OpenAI says long calls don't disrupt the session ([announcement][oblog]) | Yes: `NON_BLOCKING` is the default on current models; `BLOCKING` pauses ([tools][gtools]) |
| Returning a result | `conversation.item.create` with `function_call_output`, then `response.create` ([conversations][oconv]) | `toolResponse` with the matching `id` ([reference][gapi]) |
| When it is spoken | The client decides, by sending `response.create` | `scheduling`: `INTERRUPT`, `WHEN_IDLE` or `SILENT` ([tools][gtools]); the default is `WHEN_IDLE` ([types][gtypes]) |
| Interrupted call | No tool-cancel event found | `toolCallCancellation` with `ids`, in some modes |

**OpenAI collision.** Only one response at a time can write to the default conversation ([client events][oce]). A late result may therefore arrive while the model is talking. OpenAI's client queues `response.create` for this ([sequencer][oseq]). The exact error code for a collision is not confirmed.

**Gemini varies by mode** ([tools][gtools]):

- With thinking at `LOW` or above, only `NON_BLOCKING` is allowed and `scheduling` isn't supported.
- On `gemini-live-1`, cancellation is sent only for functions explicitly marked `BLOCKING`, in default or minimal thinking.
- The [capabilities page][gcap] says more broadly that pending calls are discarded on interruption. Follow the model-specific rule.
- With thinking on, `turnComplete` can fire several times per request. Only `interactionStatus: IDLE` means finished ([thinking][gthink]).

**Duplex services:**

- GPT-Live in client mode sends `session.delegation.created` **without the task text**; the app works it out from transcripts. Results return through `session.commentary.append` (to be spoken) or `session.thinking.append` (quiet) ([delegation][odel]).
- On Duplex 1, tools over about 15–20 seconds can cause filler or invented results. Tools keep running through an interruption, with no cancel event ([duplex][gdup]).

## 4. Usage

| Service | When | Shape |
|---|---|---|
| OpenAI Realtime | Once per response, in `response.done` | Tokens for that response. The whole conversation is input again each time ([costs][ocost]) |
| OpenAI input transcription | In `conversation.item.input_audio_transcription.completed` | Separate bill, in seconds or tokens ([costs][ocost]) |
| Gemini `BidiGenerateContent` | "Periodically" ([capabilities][gcap]); `usageMetadata` can accompany any other server message ([session reference][gbidi]) | Token counts by modality |
| Gemini Live 1, Live Interactions API | `usage_update` | Per-turn token deltas ([interactions][gint]) |
| Gemini Live Duplex 1 | About every 15 seconds and at the end ([model page][gdupm]) | Running totals: seconds plus thinking tokens |
| GPT-Live | `session.usage.updated`, final in `session.closed` | Running total in seconds; don't add updates together ([costs][ocost]) |

- **Not confirmed:** whether `BidiGenerateContent` counts are per turn or running totals, and how often they arrive. A recorded multi-turn session would settle both.
- **Not confirmed:** whether a cancelled Realtime response always carries `usage`. `response.done` is always sent, but `usage` is optional in the schema ([events][ose]).
- **After a drop:** GPT-Live says usage is unconfirmed if the socket closes before `session.closed` ([sessions][olconv]).

## 5. Text and images many times a minute

**OpenAI Realtime**

- Text and images go in as `conversation.item.create`; images use `input_image` with a data URL ([conversations][oconv]). Adding an item and asking for a reply are separate events.
- I found no per-minute image limit for Realtime. `gpt-realtime-2.1` lists 400 requests and 200,000 tokens per minute on the lowest paid tier ([model page][om21]). Whether each item counts as a request is not confirmed.
- Inference: cost is the practical limit, since each response re-reads the conversation. Old items can be removed with `conversation.item.delete` ([costs][ocost]).

**Gemini `BidiGenerateContent`**

- `realtimeInput` carries `audio`, `video` or `text` continuously. Order across those streams isn't guaranteed ([reference][gapi]).
- Images are limited to 1 per second ([capabilities][gcap]), so up to 60 a minute.
- Text counts as activity when automatic detection is on ([reference][gapi]), so **a text update may interrupt speech** (inference).
- `clientContent` interrupts any current generation, according to the [reference][gapi]. The [sessions page][gses] recommends it with `turnComplete: false` for quiet background context. Whether that form interrupts is not confirmed.
- `gemini-live-1` allows 150 requests and 250,000 tokens per minute on Tier 1, and 100 concurrent sessions ([rate limits][grate]). I found no separate text-message rate.

**Others**

- The Live Interactions API silently drops frames sent faster than 1 per second ([interactions][gint]). Whether `BidiGenerateContent` does the same is not confirmed.
- Duplex 1 accepts no text turns mid-session ([interactions][gint]).
- GPT-Live takes video over WebRTC on `gpt-live-1.2` ([WebRTC guide][ortc]). Its context appends are capped at 500 tokens each ([sessions][olconv]).

## 6. Differences one interface can't hide

1. **Who knows what was played.** OpenAI over WebSocket needs the host to say; over WebRTC its server knows. Gemini can't be told, so the app's log and Gemini's memory can disagree.
2. **Resume or rebuild.** A Gemini handle restores the service's state. Realtime needs a new session with replayed text. On `gemini-live-1`, `BidiGenerateContent` also rejects model-role history ([capabilities][gcap]), so replay there is limited.
3. **Who starts speech.** OpenAI has an explicit `response.create`. Gemini decides from activity, `turnComplete` or `scheduling`.
4. **Stopping.** OpenAI has `response.cancel`. Gemini's documented client messages are `setup`, `clientContent`, `realtimeInput` and `toolResponse` ([session reference][gbidi]), plus `contextUpdate` on newer models ([sessions][gses]). None is a cancel.
5. **Meaning of "done".** It can mean generated, played, turn finished or all work finished, and the services signal different subsets.
6. **Usage units.** Tokens or seconds, deltas or totals.
7. **Editing history.** OpenAI can delete and truncate items. I found no Gemini equivalent.
8. **Audio format.** Gemini takes 16 kHz and returns 24 kHz ([overview][glive]). Realtime's PCM examples use 24 kHz both ways ([events][ose]).

### What this means for the design text

| Design line | Verdict |
|---|---|
| Sound passes the host, not the core | Works over WebSocket. Direct browser WebRTC breaks it, though OpenAI offers a server side-channel for events and tools ([server controls][osc]) |
| The log keeps what was played | Right goal, but the host must supply the played position. Exact played *words* aren't available from OpenAI, so mark that text as approximate |
| A slow function doesn't silence the conversation | Supported, but Gemini `BLOCKING` functions break it |
| Usage is a continuous stream | **Change this.** Say "usage arrives as reports", each marked delta or total, tokens or seconds, and final or not |
| The app can say "stop now" | The host must always stop local playback first. Cancelling at the service is best effort |

## 7. What the fake service must do

Build one fake with two wire-accurate modes, **Realtime over WebSocket** and **Gemini `BidiGenerateContent`**, plus a small full-duplex switch. Use a scripted clock.

**Sessions**
1. Require the right opening order: `session.created` and optional `session.update`, or `setup` and `setupComplete`.
2. Expire on a configurable timer: 60 minutes for Realtime; 10 or 60 for Gemini, with `goAway {timeLeft}` first.
3. Close an idle Gemini session at 120 seconds with `1008` and no warning.
4. Drop the connection at any point, including mid-speech and mid-function.
5. In Gemini mode, issue handles, send `resumable: false` during generation and calls, lose recent data when an old handle is used, and reject expired ones.
6. In Realtime mode, offer no resume: a new connection starts empty.

**Sound and interruption**

7. Send audio faster than real time, so unplayed sound is always queued.
8. In Realtime mode, send `speech_started`, accept `truncate`, and send `response.done` (`cancelled`) in varying order around the truncation reply.
9. Reject an `audio_end_ms` beyond the audio length, and drop the unplayed transcript.
10. In Gemini mode, send `interrupted` then `turnComplete`, without `generationComplete`. Keep everything *sent* in history.
11. Send "done" events for cancelled audio and function arguments.
12. Deliver transcripts late and loosely ordered against audio.
13. In duplex mode, yield with no interruption event.

**Functions**

14. Keep talking while a call is open, and accept results minutes later.
15. In Realtime mode, stay silent about a result until `response.create`, and return an error if a response is already active.
16. In Gemini mode, support `BLOCKING`, `NON_BLOCKING` and all three `scheduling` values, plus a thinking mode that rejects `BLOCKING` and `scheduling`.
17. Send `toolCallCancellation` only where documented, and let a result arrive after cancellation.
18. Send several `turnComplete` messages with `IN_PROGRESS` before one `IDLE`.

**Usage**

19. Support per-response reports, reports attached to other messages, and running totals.
20. Sometimes omit usage on a cancelled response, and lose the final report on a drop.

**Other input and stopping**

21. Accept images and text during speech. Enforce 1 frame per second, with drop or reject as a setting.
22. Offer a setting for whether Gemini text or `clientContent` interrupts speech.
23. Support `response.cancel`, including the harmless error when nothing is running. In Gemini mode offer no cancel, so the host must cope.
24. Return quota errors: an `error` event for Realtime, close code `1011` for Gemini.

**Record from real sessions before trusting the fake:** Realtime's behaviour at 60 minutes, its collision error code, usage on cancelled responses, Gemini's usage cadence and meaning, and whether Gemini text interrupts speech.

[oconv]: https://developers.openai.com/api/docs/guides/realtime-conversations.md "Read 2027-01-01"
[ows]: https://developers.openai.com/api/docs/guides/voice-websockets.md "Read 2027-01-01"
[ose]: https://developers.openai.com/api/reference/resources/realtime/server-events.md "Read 2027-01-01"
[oce]: https://developers.openai.com/api/reference/resources/realtime/client-events.md "Read 2027-01-01"
[opy]: https://raw.githubusercontent.com/openai/openai-python/main/src/openai/resources/realtime/realtime.py "Read 2027-01-01"
[ojs]: https://raw.githubusercontent.com/openai/openai-agents-js/main/packages/agents-realtime/src/openaiRealtimeWebsocket.ts "Read 2027-01-01"
[oseq]: https://raw.githubusercontent.com/openai/openai-agents-js/main/packages/agents-realtime/src/responseCreateSequencer.ts "Read 2027-01-01"
[oblog]: https://openai.com/index/introducing-gpt-realtime/ "Read 2027-01-01"
[ocost]: https://developers.openai.com/api/docs/guides/voice-latency-cost.md "Read 2027-01-01"
[om21]: https://developers.openai.com/api/docs/models/gpt-realtime-2.1.md "Read 2027-01-01"
[osc]: https://developers.openai.com/api/docs/guides/voice-server-controls.md "Read 2027-01-01"
[ortc]: https://developers.openai.com/api/docs/guides/voice-webrtc.md "Read 2027-01-01"
[olconv]: https://developers.openai.com/api/docs/guides/live-conversations.md "Read 2027-01-01"
[odel]: https://developers.openai.com/api/docs/guides/live-delegation.md "Read 2027-01-01"
[olref]: https://developers.openai.com/api/reference/resources/live/primary-websocket.md "Read 2027-01-01"
[gapi]: https://aistudio.google.com/api-reference/live.md "Read 2027-01-01"
[gbidi]: https://aistudio.google.com/api-reference/live/bidi-generate-content.md "Read 2027-01-01"
[gses]: https://aistudio.google.com/docs/live-api/session-management.md "Read 2027-01-01"
[gcap]: https://aistudio.google.com/docs/live-api/capabilities.md "Read 2027-01-01"
[gtools]: https://aistudio.google.com/docs/live-api/tools.md "Read 2027-01-01"
[gthink]: https://aistudio.google.com/docs/live-api/thinking.md "Read 2027-01-01"
[gtypes]: https://raw.githubusercontent.com/googleapis/python-genai/main/google/genai/types.py "Read 2027-01-01"
[gint]: https://aistudio.google.com/docs/live-api/live-interactions.md "Read 2027-01-01"
[gdup]: https://aistudio.google.com/docs/live-api/duplex.md "Read 2027-01-01"
[gdupm]: https://aistudio.google.com/docs/models/gemini-live-duplex-1.md "Read 2027-01-01"
[grate]: https://aistudio.google.com/docs/rate-limits.md "Read 2027-01-01"
[glive]: https://aistudio.google.com/docs/live-api.md "Read 2027-01-01"


---
*Written by an AI agent, the Fiber role, for [the ticket](https://github.com/brainshards/brainshard/issues/5). The main claims about interruptions, usage and functions were checked against the sources a second time.*
