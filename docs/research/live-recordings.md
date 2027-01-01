# What two real live services sent

Recorded on 2027-01-01 for [the ticket](https://github.com/brainshards/brainshard/issues/8): OpenAI Realtime (`gpt-realtime-2.1`) and Gemini `BidiGenerateContent` (`gemini-4-live`), both over WebSocket. It checks [the findings from documentation](https://github.com/brainshards/brainshard/blob/research/live-services/docs/research/live-services.md).

Each situation was recorded once or twice, on one day, with one model per service. So this shows what can happen, not what always happens.

## Summary

1. **How far sound runs ahead differs a lot.** OpenAI sent it 5 to 7 times faster than real time, up to 46 seconds ahead. Gemini stayed about 1.5 seconds ahead.
2. **A reply can be finished long before it has been heard.** One OpenAI reply ended with about 46 seconds still to play.
3. **One OpenAI reply can hold several spoken parts.** The played position has to be worked out across all of them.
4. **A person is not the only thing that interrupts.** On Gemini, a text message and a function result marked `INTERRUPT` both cut the reply off.
5. **After a reconnect, Gemini carried on the cut-off reply without being asked.** The recorded text has a gap where the connection was down.
6. **Stopped replies reported usage** on both services.
7. **Gemini usage is per turn,** not a running total.
8. **Gemini stayed silent while a function ran,** until the person spoke or the result arrived.

## The recordings

They are in [live-recordings](live-recordings/). Each line has the time in ms, the connection (`a`, or `b` after a reconnect), the direction and the message. `node play.mjs openai-talk.jsonl` plays one back with its timing.

All speech is synthetic. Sound is replaced by its byte count, ids are renumbered, and resume handles and rate limits are removed. `note` lines come from the recorder.

| File | What happens |
|---|---|
| `openai-talk` | An exchange, an interruption, a truncation past the end, a cancel with nothing running, two replies colliding, a cancel |
| `openai-tool` | A slow function whose result arrives while the model talks |
| `openai-drop` | A connection dropped in mid-reply, then a new one with the history rebuilt as text |
| `gemini-talk` | An exchange and an interruption |
| `gemini-text`, `gemini-context` | Text sent while the model talks, as `realtimeInput.text` and as `clientContent` with `turnComplete: false` |
| `gemini-toolidle`, `-toolint`, `-toolsilent` | A result arriving while the model is silent, for each `scheduling` value |
| `gemini-tooltalkidle`, `-tooltalkint`, `-tooltalksilent` | The same, arriving while the model talks |
| `gemini-toolblock` | A person talking while a `BLOCKING` function runs |
| `gemini-drop`, `gemini-dropwait` | A connection dropped in mid-reply and resumed. The person then speaks at once, or after 15 seconds |

## Questions the documentation left open

| Question | What was recorded |
|---|---|
| OpenAI's error when two replies collide | `conversation_already_has_active_response`. The running reply carries on |
| Does a cancelled OpenAI reply report usage? | Yes, for `turn_detected` and for `client_cancelled` |
| Order of OpenAI's cancelled reply and truncation | `response.done`, then `conversation.item.truncated` 45 ms later. Seen once |
| When Gemini's usage arrives | Once per turn, with `turnComplete`, interrupted turns included |
| Is Gemini's usage a running total? | No. Output counts in one conversation were 392, 956, then 374. Input grows because each turn reads the history again |
| Does Gemini text interrupt speech? | `realtimeInput.text` did, within 80 ms, and the model answered it. `clientContent` with `turnComplete: false` did not |

## Where it differs from the findings, or adds to them

### Sound and interruption

- **Gemini is not much faster than real time.** The findings expected a long queue on both services. Gemini's stayed near 1.5 seconds, so less unheard speech can enter its history.
- **OpenAI's second spoken part queues behind the first.** Our recorder timed the second part from when it arrived, and told the service 3,310 ms had been played. About 540 ms had: the first part still had most of its 3,650 ms to play. The service accepted the wrong number, because it only rejects a position past the end.
- **OpenAI sends the full transcript of a cancelled reply,** including words nobody heard.
- **Gemini sends `voiceActivity` messages** when the person starts and stops. The findings don't mention them.
- **Gemini's transcript of the person arrived only when they stopped.**

### Functions

- **OpenAI can speak and call a function in one reply.** It said it would look, called the function, and ended the reply.
- **OpenAI accepts a result while the model talks.** Only the request for a new reply is refused, so the host asks again later.
- **Gemini ended its turn at the function call** in every non-blocking run, although it had been asked to keep talking. The session stayed open and answered when the person spoke.
- **`WHEN_IDLE` waited** for the current reply to finish, then started a new turn by itself.
- **`INTERRUPT` cut the reply off** within 80 ms, with the same `interrupted` message a person causes.
- **`SILENT` started no speech.** When the model was silent, it stayed silent for the 20 seconds recorded.
- **Talking during a `BLOCKING` function cancelled it** with `toolCallCancellation`. A result sent afterwards caused no error.

### Dropping and resuming

- **Gemini's first handle still worked, and the conversation was remembered,** including a turn after the handle was issued. No newer handle arrived on that connection.
- **Gemini resumed the cut-off reply unasked.** Sound began within 100 ms of `setupComplete`. Before the drop the text ended "for decades, finding"; afterwards it began "One stormy evening".
- **The voice clock carried on** across the two Gemini connections.
- **The first part of a dropped reply had no usage report** on either service. Gemini's report after resuming counted only the later sound in its audio figure.
- **On OpenAI a new connection was empty.** Adding the history as text was enough for it to recall the first question.

### Limits

- **A token limit cuts OpenAI off in mid-speech,** with status `incomplete` and reason `max_output_tokens`.

## What changes in the list for the fake

The numbers are those in section 7 of the findings.

| Item | Change |
|---|---|
| 5 | Keep a handle valid for later turns. After a resume, carry on the cut-off reply with a gap in it |
| 7 | OpenAI mode: 5 to 7 times real time. Gemini mode: a burst of about 1.5 seconds, then real time |
| 8 | Recorded order: cancelled, then truncated. Still vary it |
| 9 | Also accept a wrong position that is within the length, without complaint |
| 10 | Send `interrupted` for text and for `INTERRUPT` results too |
| 12 | Gemini mode: the person's transcript comes when they stop |
| 14 | Gemini mode: end the turn at the call and stay quiet until spoken to. OpenAI mode: speech and a call in one reply |
| 15 | Use the recorded error code. Accept the result itself at any time |
| 16 | `WHEN_IDLE` starts a turn after the current one; `SILENT` starts none |
| 19 | Gemini mode: one report per turn, with `turnComplete` |
| 20 | Report usage on a cancelled reply by default. Omitting it stays as a setting, because the schema allows it |
| 22 | `realtimeInput.text` interrupts; `clientContent` with `turnComplete: false` does not |
| 23 | Use `response_cancel_not_active` when nothing is running |
| New | Several spoken parts in one OpenAI reply |
| New | A reply cut off by a token limit |
| New | `voiceActivity` messages in Gemini mode |

## What changes in the design

- A reply being finished and a reply being heard are separate facts, and the host reports the second.
- The played position covers the whole reply, across all its parts.
- An interruption has a cause: a person, the app, or a result.
- After a reconnect, a service may carry on by itself with a piece missing. The log marks the gap.
- Whether a model talks while a function runs is the model's choice. The core only makes sure it can.
- A connection lost in mid-reply can lose that reply's usage report, so the log says the usage is unknown.

## Not tested

- OpenAI at 60 minutes, and Gemini's `goAway`, idle limit and expired handles.
- Whether Gemini remembers speech it sent that nobody heard, and whether it used the quiet text or the `SILENT` result later.
- `resumable: false`, thinking modes, images, and real network loss: the recorder closed the connection itself.
- Services where both sides talk at once.

## Cost

About $0.28 for OpenAI and about $0.25 for Gemini. This leaves out two small charges: transcribing the input, and making the synthetic speech. Both are worked out from the usage reports and list prices, not from a bill.

---
*Written by an AI agent, the Fiber role.*
