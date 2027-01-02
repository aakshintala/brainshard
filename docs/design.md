# Design of the core

This is how the core of Brainshard is meant to work. So far the core can begin a conversation, take turns with a model over OpenAI's Responses API, have the host run the functions the model calls, and rebuild from its log. An app can have a policy, which is asked before each model call and each function call. It can open and close a live session with OpenAI's Realtime API under that policy, and log what a person and the model said there and how much of the model's sound was heard. The app can hand news to the model in it, and the functions that the model calls there run beside the talk. If the service can take a session up again, it goes on after a lost connection or a restart. A program can also make one call on its own, with no loop, for text, an image, speech, a transcript or a video, and log how it ended apart from what it cost. A video runs as a job, which a restart finds again. From Python, all of these can be used except a policy; live talk there needs a WebSocket library that the app brings. What surrounds it is in [around-the-core.md](around-the-core.md): the *kit*, which is the ready-made parts, and the *bindings*, which make both feel natural in each language.

A statement with no mark is settled, and can still be reopened with a reason. **Proposed** marks what has been suggested but not agreed. "Open" at the end lists what nobody has decided.

## What it is

What SQLite is to data, Brainshard is to agents: a small, dependable library that a program carries inside it. The program (the *app*) gives it a model and some functions. Brainshard calls the model, runs the functions the model asks for, repeats until the work is done, and records everything.

Three tests decide whether the core is right:

1. It can power a coding agent.
2. It is small enough to embed in a web page.
3. It is general enough for anything else, such as a game engine or a small computer of the Raspberry Pi class.

### What it is not

- It has no user interface.
- It does not host models. Whether a model runs on a remote service or on the same machine is the app's concern.
- It is not a new language. Functions and policies are written in the app's own language.
- It does not target microcontrollers.

## Who decides

**The app sets the policy. Brainshard enforces it.** The core asks at every point where a decision matters, never makes the decision itself, and holds to the answer.

- With no policy, everything the model asks for runs. Handing the core a function is permission to use it.
- A policy is a function the app writes. A ready-made one, outside the core, reads a list of rules.
- Something belongs in the core only if it cannot be built as well outside it.

| In the core | Outside, ready-made and replaceable |
|---|---|
| Calling models and speaking their protocols | The list of models, their abilities and prices |
| Running functions and returning results | Retry rules |
| Asking the policy and obeying it | Budgets in money, shared or not |
| Order and content of the log | Where the log is stored |
| Swapping a stretch of the conversation | When to shorten, and what the replacement says |
| Placing cache markers | Which entries are temporary, and other caching rules |
| Stopping, waiting, resuming. **Proposed:** passing on the results of work a conversation started | Waking up, and groups of agents |

## Shape: a state machine

The core has no clock, file, network or thread. The *host* (the kit, or the app itself) hands it one input, and it returns a list of requests and events.

```text
          inputs: message, model bytes, function result, "saved", policy answer, "the time is now"
  host  ------------------------------------------------------------------------------------>  core
        <------------------------------------------------------------------------------------
          requests: save, fetch entries, send to model, run function, ask policy, wait until
          events: turn started, text arrived, function finished, usage, turn ended
```

- **Requests carry an id,** and the answer names it. A late answer to a request that was cancelled, or made before a restart, is ignored. The id is the number of the run and a count within it. The host gives each new core a run number that no earlier core for that log had, because the core has no source of random numbers.
- **Opening is the same for a new log and an old one.** The core asks for the log a page at a time, until a page comes back empty. If the log holds no instructions, the core asks the app for them and for the functions, and saves both. If it does, the log's own are used and the app is not asked.
- **One save at a time, for now.** Functions run beside it, and a result that comes during a save waits for its turn. A message that comes while the core waits for an answer is refused as "busy", and the app keeps it in its own queue.
- **"Failed" after a save means that the entry is not in the log.** The core gives the same number to the next entry. A host that can't tell whether the entry was written makes a new core and opens the log again.
- **There are no callbacks into the app.** A new question for the app is one more kind of request through the same door.
- **The core builds each model request and reads each reply.** The host only moves the bytes. In a web page the browser does the encryption; native programs start with Mbed TLS, client only.
- **The compiler checks the boundary.** The package declares `caps: []`, so using a host service is a compile error. `std.perf.now_ns()` and `dbg()` get past that check, so a lint of our own has to ban them.

### A plain turn, as built

A message begins a turn. Each step waits for the one before it:

1. Save the message, and tell the app that it is saved.
2. Fetch the entries the model is sent, at most 64 KB at a time unless one entry is larger, and write each page into the request.
3. Save the intent to call the model.
4. Ask the host to send the request. The core gives the path and the body; the host adds the address and the key. It passes back the status, the bytes as they come, cut anywhere, and the end.
5. Pass the text on to the app as it arrives.
6. Save the whole reply. If it calls functions, go on as in "A round with functions, as built". Otherwise save the end of the turn, and tell the app. Only then is the next message accepted.

How a turn ends:

- **Done** when the whole reply and the ending are saved.
- **Failed** when the service reports an error or stops early, when its message can't be read, when the reply holds neither a message nor a function call, or something that was not asked for, when a function call lacks its id, name or arguments or shares its id with another, when a part of the message lacks its text, when the history can't be fetched, or when a save fails. After a failed save, that ending may not be in the log (rule 3).
- **Unknown** when the request was handed to the host and no whole reply came back. The core does not send it again.

Text that came before a failure is not saved, with one exception: when the reply was saved and the ending could not be, the reply stays in the log. The model is not sent it on later turns, because a reply without function calls counts only once its turn has ended as done. The message does stay, so the model sees it on the next turn. An answer to a request the core is not waiting for is ignored, so a host may pass on the rest of a reply whose turn has ended, or close the connection.

**When the log ends inside a turn,** because of a crash or an ending that could not be saved, opening it finishes that turn. The core says that the log is open, and refuses messages as "busy" until the turn has ended. The last entry decides:

| Last entry | What the core does |
|---|---|
| `message` | Nothing was sent, so it goes on from step 2 |
| `model_call` | The request may have been sent, so it is not sent again. The turn ends as unknown |
| `reply` without function calls | The answer is safe, so the turn ends as done. The text is not told again; it is in the log |
| `reply` with function calls, `function_run` or `function_result` | Each call without a result gets one, as the next section says. Then the model is asked again, from step 2 |

If the app was told that a turn failed and the store could not take that ending, opening the log tells it a second ending, which is the one that counts. If a later message follows such a turn in the log, the turn stays as it is, and only the last one is finished. With a policy, no message follows such a turn: "Model calls, as built" says what is saved first.

An app with a policy has more steps in such a turn. "Model calls, as built" and "Function calls, as built" give them.

**Not built yet:** a limit on the size of one message from a service.

### A round with functions, as built

When a saved reply calls functions, the turn goes on until a reply calls none:

1. **Check each call.** The function exists, and the arguments match its schema. A call that fails gets a result that says why, and does not run. The others still do.
2. **Save a `function_run` for each call, then ask the host to run it** with `Run`, which gives the name and the arguments. Each function starts as soon as its own entry is saved, and does not wait for those before it to finish.
3. **Take the answers in any order.** `Result` carries the text for the model. `Failed` means that the function failed, or that the host can't run it, and the model is told so. Each is saved as a `function_result`. Only the first answer to a run counts.
4. **Once every result is saved, ask the model again.** It is sent the reply's own function calls unchanged, and then the results in the order of the calls.

There is no event for a function that starts or ends, since the host sees both. There is no timeout or cancelling for functions yet, so a function that never answers holds its turn open. Nothing limits the rounds except a policy, which is asked before each model call. It is asked about each function call too, between steps 1 and 2: "Function calls, as built" says how.

**After a crash,** the log says which calls have no result:

| In the log | What the core does |
|---|---|
| No `function_run` | It never started. The call is checked and runs as usual |
| A `function_run`, and the function is safe to repeat | It saves another `function_run`, which records that the outcome of the earlier run is `unknown`, and runs the function again. The call still gets one result, that of the last run. Its text begins by telling the model that an earlier run was cut off and may have done its work |
| A `function_run`, and the function is not safe to repeat | It does not run again. Its result is `unknown`, and the model is told that it may have done its work |

**If a save fails in between,** no more functions start. Functions that already run can't be called back, so the core waits for their answers. Then it tells the app that the turn has failed. The results still unsaved are kept in memory, and a call that never started gets one that says so. They are saved before the next message, so the log stays complete. If one of those saves fails too, the message has failed and can be given again. If the program stops first, opening the log goes on with that turn, by the table above.

## Three ways in

1. **One call.** One request to one model, with no loop: text, image, video, speech to text, text to speech.
2. **Taking turns.** Model calls repeated, with functions in between.
3. **Live.** Input and output flow at once.

Each is a first-class interface. Work that takes minutes runs as a job: the core records its id, waits without running, and checks on it later or is told that it has finished. Video usually works this way, and images and transcripts sometimes do, so each call says whether it is a job. Services delete results, some within an hour, so the core also records when a result must be collected by, if the service says.

### One call

- One interface covers text, images, speech in both directions and video. What differs between kinds of model stays in the part that speaks each service's protocol.
- One call can take several requests: upload a file, start, look up, check, cancel and collect. The host sends each request at most once.
- The app or the host gives each call a name that is unique to the account, because the core has no source of random numbers. It is the key or the id of our own in rule 5. Where a service reports back to a web address, the address can hold the name. A start whose reply was lost can then still be matched to its job.
- **A call ends as done, failed, cancelled, lost or unknown.** *Lost* means that the result was made, and can no longer be had. *Unknown* means that nobody here knows whether it was made or paid for.
- A call that is not a job can't be asked about later. If its reply is cut off by a crash or a lost connection, its outcome is unknown.
- **Cancelling is a request.** It can be refused, come too late, or still cost money. Only what the service then says about the job ends the call. Some services delete a finished job when asked to cancel it, which can destroy a result that was paid for.
- **The ending and the cost are separate entries.** The cost can come after the result, and a failure can cost money. Until the service gives a figure, the cost is an estimate or unknown, never zero. Some services report tokens and no price. The log then holds the tokens, and turning them into money is the policy's work. When nothing was started, the ending is logged before the cost of zero. The other way round, a crash between the two could start a job whose cost already reads zero.
- After a crash, the log holds all but the last stretch of a text, and the id of each sound or preview. Progress is not logged. The host stores large content safely before it tells the core about it.
- A link to a result can expire while the job is still there. The core then asks for a new one.

### Single calls, as built

`Single` makes one call to one of OpenAI's services, without functions: text from text, an image, speech, or a transcript ("Media in single calls, as built"), or a video, which is a job ("Jobs in single calls, as built"). Other services are still to come. It is a state machine of its own, with the same numbered requests as the core (`Read`, `Save`, `AskPolicy`, `Timer`, `Clock` and `Send`) and two more, `SendMedia` and `Get`, and **each call has a log of its own.** A conversation's log can't hold one yet.

1. The app opens the log. If it is empty, the app makes the call: a name, a model, the text, what to make if that is not text, and if it likes instructions and an estimate of the cost. The core saves that as `single_call`, the intent.
2. With a policy, the core saves `single_question`, asks, and saves the `policy_answer`. The policy can say yes, with limits as for any model call, or no, or that it answers later. A policy that can't be asked counts as a no.
3. The core saves `single_sending` and then sends the request. A log holds that entry once at most, and nothing else leads to a request, so a call is sent once at most. A job whose start was lost is the one exception ("Jobs in single calls, as built").
4. It saves how the call ended, and after that what is known of the cost.

| Ending | When |
|---|---|
| `done` | The text is in the log, or the ids of the image or sound that the host stored |
| `failed` | The service refused, failed or stopped early; the policy said no; or a save failed before the request was sent |
| `cancelled` | The app gave the call up, before it was sent or while the reply came. In the second case the host closes the connection, and the call can still cost money. A job that was sent ends like this only when the service says that it cancelled it |
| `lost` | The service said that the reply was complete, and it can't be used: a part is missing or unknown, or it calls a function. For media, also: the host could not store it, or it is not what was asked for |
| `unknown` | The request was sent, and then the connection was lost, the time ran out, a message before the end could not be read, or the program stopped |

**The cost says where it comes from.** It is `given` if the service reported tokens or the host handed in a figure: tokens, a price or both. Otherwise it is the app's estimate, `estimated`, or else `unknown`. It is `nothing` only if nothing was sent. The host can hand in a figure at any time after the request was sent, also after a restart. Each gets a new entry, and the last one counts. A figure that the new one lacks is kept from the given one before. Prices are whole billionths of a unit of a currency, and the core turns no tokens into money.

**After a restart,** a call without a `single_sending` goes on where it was: an open question is asked again, a yes keeps its limits, and a no stands. With a `single_sending` and no ending, the call ends as unknown and is not sent again. A job can go on instead ("Jobs in single calls, as built"). A cost that is missing is added. If the program stops just after the app cancelled during the save of `single_sending`, the log can't show that nothing was sent, and the cost reads unknown.

**If a save fails,** nothing that waits on it is sent, and the app is told an ending or a cost that is marked as not saved:

- The intent: the app is told so, and can make the call again.
- Anything else before the request is sent: the call ends as failed and costs nothing. The log still holds the intent, so opening it again goes on with the call. An app that no longer wants it cancels it then.
- The ending, once the request was sent: the call ends as unknown, and the text that was streamed is not in the log. Opening the log again says unknown too.
- The cost: the next figure from the host is saved together with what could not be saved. That also saves a missing ending first.

### Media in single calls, as built

`makes` in the call says what comes out. Each kind is one request to one service of OpenAI, and its reply is not a stream.

| `makes` | Path | The request | The reply |
|---|---|---|---|
| `Image` | `/v1/images/generations` | JSON: `model`, the text as `prompt`, and `response_format` = `b64_json` for a model whose name starts with `dall-e-` | JSON: `data`, a list of images with each one's base64 in `b64_json`, and `usage` |
| `Speech` with a voice | `/v1/audio/speech` | JSON: `model`, the text as `input`, `voice`, `instructions` if there are any | The sound itself |
| `Transcript` of a stored sound | `/v1/audio/transcriptions` | A form: `model`, `response_format` = `json`, the text as `prompt` if there is one, and the sound as `file` | JSON: `text` and `usage` |

A recorded request for an image and its reply, in `core/recordings/openai-image.jsonl`, back the first row. That request also chose a size, a quality and a format, so ours, which sends only the model and the prompt, was not itself tried. The `dall-e-` field, speech and transcripts follow OpenAI's published description of its API (version 2.3.0), and no recording backs them. The newer image models always send the image itself and don't take `response_format`.

**The core never holds an image or a sound.** A sound that goes in is named by the host's own id, its media type and its size, and the host reads it from its store. For what comes out, `SendMedia` says in `keep` what the host must store: nothing, the whole body, or each base64 string with a given name. The host does this only if the status is from 200 to 299, and passes on any other reply whole.

1. The host passes on the status.
2. It stores each image or sound safely, and only then hands in `Stored` with the id, the media type and the size. If it can't, it hands in `NotStored`.
3. For speech, that ends the call. For an image, the host then passes on the JSON with an empty string in each place that it took an image from, and `End`. For a transcript it passes on the JSON and `End`.

The ids come in an input of their own, and not inside the service's JSON, so that a reply can't name something in the host's store.

- **What was stored is in the ending, whatever that is.** An image that came before the connection was lost may have been paid for, so the app is told its id, and the log keeps it.
- **A reply that is not readable JSON ends as unknown,** as does a lost connection. One that can be read and lacks its text or its images ends as lost. So does one that names more or fewer images than the host stored, or whose content is empty or of another media type. An image that comes as a link is not fetched, and the call ends as lost, even if other images of the reply were stored.
- **The cost is given only if the reply reports tokens.** Speech reports none, and some transcripts report seconds. Their cost is the app's estimate or unknown, until the host hands in a figure.
- **A policy's limit on tokens can't be kept,** since these services take none. The call then ends as failed before it is sent. A limit on seconds works as for text.
- **Refused before anything is saved:** speech without a voice, a transcript without a sound, and instructions for an image, a transcript or a video, which those services don't take.

### Jobs in single calls, as built

A video takes minutes, so the service runs it as a job. The call starts the job once, waits without running, and collects the video. If the service allows it, a start that was lost is looked up or sent again, and a job that was sent is cancelled. Jobs for other kinds of media are still to come.

| Step | Request | The reply |
|---|---|---|
| Start | `SendMedia` to `/v1/videos`, JSON: `model`, the text as `prompt`, and the call's `name` if the service looks jobs up by it or takes it as a key | JSON with the job's `id` |
| Look up | `Get` `/v1/videos?name=NAME` | JSON: `data`, a list of jobs with `id` and `name` |
| Look | `Get` `/v1/videos/ID` | JSON: `id`, `status` (`queued`, `in_progress`, `completed`, `failed` or `cancelled`), `progress`, `expires_at`, `error` |
| Cancel | `SendMedia` to `/v1/videos/ID/cancel`, JSON: `{}` | Only its status counts |
| Collect | `Get` `/v1/videos/ID/content`, and the host stores the whole body | The video itself |

`Get` starts nothing, so it can be asked again. The host sends each request at most once and never resends one by itself. These messages, and the one from the webhook below, follow OpenAI's published description of its API, and no recording backs them. That does not hold for `name`, the lookup, the cancel and the status `cancelled`: we found no description of them for this service. They have the shape that a service with such promises could have, and are used only if the app says that the service makes them.

1. The start is like any single call: `single_call`, the policy's questions, `single_sending`, and then the request.
2. The core saves the service's id as `single_job` before it does anything else with the job. The app is told `Started`.
3. It tells `Waiting` and asks for nothing: no request and no timer is open. **The host decides when to look.** It hands in `Check`, or `Told` with a message of the service's webhook, whose signature it has checked. If either comes while a request or a save is under way, the core looks once more after it.
4. When the service says that the video is made, the core saves `single_ready`, with the time until which the service keeps it if it named one, and then collects. The app is told `Ready`. If a later look names a time for the first time, or another one, that is saved in one more `single_ready` and told before the core collects again. A look that names none leaves the last one.
5. The host stores the video and hands in `Stored`. The core saves the ending, and then the cost.

**A message from the webhook is only a reason to look.** What it says of the result is not used. One that can't be read or says nothing of an end is refused, and so is one about another job. One that comes before the id is known is kept until then.

| What the service says | To the start | To a look | To collecting |
|---|---|---|---|
| A usable answer | The job runs | It waits, collects, or ends as `failed` | `done`, or `lost` if it is empty or no video |
| 404 or 410 | `failed` | `lost` | It looks at the job once more and collects again. The second time: `lost` |
| 408, or 500 and above | The start is lost | It waits | It waits |
| 429 | `failed` | It waits | It waits |
| Another refusal | `failed` | It waits | It looks once more and collects again. The second time it waits |
| An answer that can't be used, or a lost connection | The start is lost, unless the id came first | It waits | It waits |

- **Waiting is never an end.** `Waiting` says what went wrong, and the next `Check` tries the same again. The core does not try again by itself, except for the one look in the table.
- **The id counts even if the rest of the reply is damaged or cut off,** because the job then runs and costs money. An id with anything but letters, digits, `_` and `-`, or with more than 200 of them, is not used, since it becomes part of a path.
- **No link is logged.** This service gives none: the address of the video follows from the job's id. If it refuses to hand the video over, a fresh look at the job takes the place of asking for a new link.
- **A job that was sent can be given up, but not stopped here.** See "Cancelling a job that was sent" below. Before it is sent, `Cancel` works as for any single call.
- **A policy's limits can't be kept,** neither on tokens nor on seconds, because the job goes on at the service. The call then ends as failed before it is sent.
- **The cost can come first.** A figure that the host hands in while the job runs is told at once as not saved, and is saved after the ending. This service reports none. A figure after the result works as for any single call.

**What the service promises is part of the call.** The app gives it in `jobs`, a `JobRules`, and it is saved with the intent, so that a restart goes by the same promises. Each is off unless it is given. We found no promise of any of them by OpenAI. One that the service doesn't keep can pay for a job twice.

| Promise | Meaning |
|---|---|
| `finds` | A job can be looked up by the call's name |
| `refuses_used_names` | It refuses a start whose name was used before |
| `same_key_seconds` | For so long after a start reached the service and made a job, another one with the same name that reaches it is the same job |
| `cancels` | It can be asked to cancel a job, and that never deletes a result |

Only a video takes `jobs`. The name then goes into a path, so it can hold only what an id can. Otherwise the call is refused before anything is saved.

**A start is lost** if nobody here knows what became of it: see the table, or the log has `single_sending` and no id when it is opened. What follows depends on the promises:

| The service | What the core does |
|---|---|
| `finds` | It looks the job up. If there is one, its id is saved, and the core goes on with it |
| `finds`, and there is none | It starts the job again only with `refuses_used_names`. Otherwise the call ends as `unknown`, because the start may still be on its way. A key does not help here: the lookup comes first, and only the name settles what it leaves open |
| `finds`, and the answer is a refusal, damaged, or about another name | It waits. That is not the same as finding nothing |
| Only `same_key_seconds` | It starts the job again while the key is valid. Otherwise the call ends as `unknown` |
| Neither | The call ends as `unknown` |

- **When.** After a restart this happens at once. While the program runs, the core tells `Waiting`, and the next `Check` leads to it.
- **A second start is saved first,** as `single_restart`, with the safeguard it relies on. It sends the same request as the first. Each further one needs its own entry and the same checks.
- **The key is checked after that save, just before sending.** With `same_key_seconds` the core asks for the time before the first start and logs it in `single_sending`. It asks again before a second start, and sends only if less than `same_key_seconds` have passed since the first. It does not send if the clock reads earlier than before, or if the log has no time. The call then ends as `unknown`. If the host can't read the clock, the core waits, and the next `Check` tries again.
- **A key leaves one gap, which the core can't close.** The service counts from when a start reaches it, and the core knows only when it sent one. A start that was sent in time can be on its way for so long that the key has run out when it arrives, and the service then makes a second job. So the app should give fewer seconds than the service promises, by at least the longest time that a start can be on its way. With that margin no start arrives too late.
- **After a restart, a key is used only if the log has no `single_restart` yet.** With one, the clock may have been read again before the crash, and the log doesn't say what it showed. If the clock went back since, nobody could tell, and the key may have run out. So the call ends as `unknown`, even if the crash came before the second start was sent. A start that is safe by its name has no such limit.
- **A refusal of a second start says nothing about the first,** and may mean that the name is taken. So the core waits and then looks again, where a refusal of the first start ends the call as `failed`.

**Cancelling a job that was sent** is a request. The call goes on until the service says how the job ended.

1. The core saves `single_cancel`, also while another request is open, and then tells `GivenUp`. From then on the job is never started again, also not after a restart. If its start was lost, it can still be looked up.
2. It looks at the job. If that still runs and the service `cancels`, it sends the cancel. It tells the outcome as `CancelAnswered`, and then looks once more.
3. Only what the look says ends the call:

| `CancelAnswered` | When | What follows |
|---|---|---|
| `Accepted` | The service took the request | The call ends as `cancelled` once the service gives that status. If the video was made after all, it is collected, and the call is `done` |
| `Refused` | It refused | The job goes on, and is collected |
| `TooLate` | The look says that the video is made, so nothing was asked | It is collected |
| `Unsupported` | The service does not promise `cancels` | The job goes on, and is collected |

- If the cancel is answered with 408, 429, or 500 and above, or the connection is lost before the reply is over, even after a good status, nobody knows whether it was heard. The core waits, looks again, and asks again only if the job still runs. The service's answer is not in the log, so a restart does the same.
- **A cancelled job can cost money.** Its cost is a figure from the host, the estimate or `unknown`, and never `nothing`.
- A `Cancel` after the video is made is refused as too late, and so is a second one, since the job was given up before.
- A job that the service cancelled although the app did not ask ends as `failed`.
- Deleting a video is not used as a cancel, since it could destroy one that was paid for.

**After a restart,** a job whose id is in the log is told as `Started` again, and the core looks at it at once, or collects it if `single_ready` is there. A log with `single_sending` and no id is a lost start, as above. With a `single_cancel` the job is never started again, and the service is asked to cancel it if it still runs. A video that was stored just before the program stopped is collected again, so the host can have it twice.

**If a save fails,** the job goes on at the service:

- The id: the app is told `Started`, marked as not saved, and nothing is asked about the job. The next `Check` saves the id first. If the program stops before that, the start is lost.
- A second start: nothing is sent, and the core waits. The next `Check`, or opening the log again, tries to recover the job again.
- The cancel: the app is told `GivenUp`, marked as not saved, and the service is not asked. The app can give `Cancel` again. Until the program stops, the job is not started again all the same; after a restart it can be, since the log doesn't know of the cancel.
- That it is ready, or a new time for that: nothing is collected. The next `Check` saves it first.
- The ending: the app is told the real one, marked as not saved. Opening the log again looks for the job again.

Not built: an image or a sound as input beside text, a choice of size or format, more than one image on request, streamed media, and progress. A single call that goes on after the host's crash can't find what the host had stored: with no ending in the log it ends as unknown, without the ids.

### One round of turn-taking

`step` runs one round and returns control to the app, which an interactive app needs. `send` repeats `step` until the work is done. The fixed rules live inside the step, so both keep them.

1. Ask the app whether it wants to add anything. The app keeps its own queues, and decides what goes in and when.
2. Ask the policy whether this model call may go ahead.
3. Fetch the entries, build the request and send it.
4. Read the reply. Check each function call: the function exists, and the arguments match its schema.
5. Ask the policy about every call, then run the approved ones side by side.
6. Return every result to the model in the order the calls were made.

Steps 2 to 6 are built. "Model calls, as built", "A round with functions, as built" and "Function calls, as built" say how.

A reply with no function call ends the turn. **Proposed:** before it ends, the core asks once more for anything to add, and asks the policy whether to accept "done".

### Live

- The service starts replies by itself, so the core cannot save first or ask the policy before each one. Both happen before the session opens. After that, the core logs each reply as it begins, and reports its usage when the service gives it.
- The core tells the host when the session is ready. The host sends no sound from the microphone before that.
- Sound goes straight between the model and the device, past the core but not past the host. The host can copy it to the store on its way; the log then points to it, with timing.
- When a reply is interrupted, the log keeps what was played, not everything that was generated. The host tells the core how much was played, counted across every spoken part of the reply. Services don't say which words that covers, so the log marks the text as approximate. When the log says that the time is exact, that is about the time only.
- A reply being finished and a reply having been heard are separate facts. A service can finish a reply while most of it is still waiting to be played, so it can still be interrupted after that. The log has separate entries for a reply that began, was finished and was heard, and now and then notes how much has been heard so far.
- Playing sound does not wait for a save, because that would delay every reply. A crash can therefore lose the last stretch that was heard. The log then gives what it knows and says that it is not exact.
- The log says what caused an interruption: a person, the app, a limit, a failure, a function's result, the service itself, a lost connection or a crash. On some services, sending text is enough to cause one.
- A slow function runs beside the conversation and does not block it. Whether the model goes on talking meanwhile is the model's choice.
- After a lost connection, a service may carry on with the reply by itself, with a piece missing. The log marks the gap, also after a crash. No message says that a reply is a continuation, so the mark is the core's best guess. If the reply had already been stopped, it stays stopped.
- The log notes when a text or a result was handed to the service. What was saved but not handed over is sent once the session goes on after a reconnect or a restart. A crash between handing something over and noting it means it is sent again, so the model may see the same text or result twice. We accept that, because losing a result is worse. The core itself does not run the function again.
- The model can still ask for it again. What a person said may reach it twice, and it can also overlook a result in the history it was given. To the core that is a new call, and it runs if the policy says yes. With a real service, one weather lookup ran twice this way. So an app should have the policy ask the person before a function that costs money or can't be undone.
- Handed over does not mean received. What was sent just before a connection died can be lost, even when the service resumes the session. So after a reconnect the core sends again whatever was handed over with no reply begun since. A reply that began for another reason can still hide a loss. Where a service confirms what it received, the core goes by that.
- A connection lost while the service is still being told the history is not resumed. The next one starts afresh.
- A service that starts with an empty memory is told the conversation, with only what was heard of each reply. Where the service takes them, each thing said, call and result goes in as an item of its own kind. Otherwise it goes as one text, which opens by saying that the conversation was cut off and goes on now, that "you" is the model, and that a last result not yet told should be told. Plain text without that opening often failed with a real service: the model said that nothing had been asked before. See "Measurements". Neither form is a guarantee. The core asks for the history in pages, so a long one holds nothing up. "Telling the history" in "Live sessions, as built" says how. **Not built yet:** it can still be more than the service accepts, and then the app's shortening policy has to act first.
- Some services can't be told how much was heard, so the model may remember a little more than the person heard.
- The core has no clock, so the host decides how long to wait before reconnecting, and when to give up. Some refusals are final, such as a wrong key, and one service sends that only after the connection has opened. The core passes the service's error on, so that the host does not keep trying.
- A service can refuse our own request for a reply. If one is already under way, that one goes on, and the core asks again when it ends, because the refused request may have been for a result that is still untold. Any other refusal is logged and the request dropped.
- Usage arrives as reports. Each one says whether it is an addition or a running total, whether it counts tokens or seconds, and whether it is the last. A connection lost in the middle of a reply can lose its report, and the log then says that the usage is unknown.
- The app can say "stop now" at any time. The host stops the sound first. Some services have no way to cancel, so telling the service is best effort.

### Live messages, as built

`core/realtime.blood` reads what comes from OpenAI's Realtime API. It takes one whole message, or the end of the connection, and says what it means. It keeps nothing between them. "Live sessions, as built" says what the core does with them. It also writes the messages that the core sends: the settings, with the functions; a request for a reply; news, and the result of a function (both `conversation.item.create`); a request to stop one (`response.cancel`), how much of a spoken part was heard (`conversation.item.truncate`), and the history for a service that starts empty (`conversation.item.create` again).

**The host takes the sound out first.** In a `response.output_audio.delta` it puts `{"audio_bytes":N}` in the place of the sound, where `N` is the size of the decoded sound in bytes. The core needs only the size. Sound that is still there makes the message unreadable.

| Message | What it means |
| --- | --- |
| `session.updated` | The service has taken our settings, and the session is ready. `session.created` comes before that and means nothing |
| `input_audio_buffer.speech_started`, `speech_stopped` | A person began or stopped talking |
| `conversation.item.input_audio_transcription.completed`, `failed` | What the person said, with its usage, or why it could not be written down |
| `response.created` | A reply began |
| `response.output_audio.delta`, `response.output_audio_transcript.delta` | More sound of one spoken part of a reply, or more of its words |
| `response.done` | The service has finished with the reply: whole, cut by a person, cut by the app, cut by the service (a limit, for instance) or failed. It comes with the reply's usage and its function calls, each marked if the service cut it off |
| `conversation.item.truncated` | The service now remembers only the start of a spoken part, up to a time |
| `error` | A refusal: of a reply while another is under way, of a cancel with nothing to cancel, or any other. It has the service's words and code, and the id of our request if the service names it |
| Anything else | Nothing. A new kind of message does no harm. The messages that bring a function call piece by piece are among these, since `response.done` has it whole |

- **Usage** is an addition, and the only report for that reply or that piece of speech. It counts tokens for a reply, and tokens or seconds for writing down speech. The service's own report is kept beside the figure, because sound and text have different prices. A report that is missing or can't be read is unknown, never zero, and does not spoil its message.
- **A reply that is done is done,** even if the message doesn't say how in a way the core can read. It then counts as failed, so that nothing waits for it forever.
- **A function call without a readable id** can't be answered, so it is left out and reported as unreadable. The rest of the reply still counts, its other calls included. A call whose name or arguments can't be read is kept with those empty. The check before the run refuses it, and the model is told.
- **The end of the connection** comes from the host, since no message says it: the code and the reason of the WebSocket, whether the service, the host or the network ended it. Nothing more comes on that connection. A reply that has not ended by then never will, and its usage is unknown. The reason is kept up to 500 bytes. If there is none, the code stands for it.
- **A damaged message** is reported as unreadable, with the place and at most 500 bytes of it, and the session can go on. A message is damaged if any of it is not JSON, if something the table needs is missing, empty or of the wrong type, or if it gives more sound or time than an hour, the longest that a session lasts.

### Live sessions, as built

`core/live.blood` opens one live session at a time, watches it and closes it. It logs what a person said, what the model said and how much of that was heard. It hands news from the app to the model. It has the host run the functions that the model calls, and hands over their results. It goes on with a session whose connection was lost, if the service can take it up again or can be told what happened ("Going on after a lost connection", below). It carries nothing from one session of the app into another. It has been tried only against a made-up world.

1. The app gives `OpenLive` with a model and a voice, when no turn and no other session is open. With `history`, `Items` or `Text`, it also says how to tell an empty service what happened. Without it, a session that has no handle ends with its connection.
2. With a policy, the core saves a `live_question`, asks the app with `AskLive`, and saves the answer, which comes with `Decided`.
3. It fetches the instructions and saves the `live_opening`. Only then does it ask for a connection with `Connect`, which also holds the first message to send: the settings, with the instructions, the functions and the voice. If the yes had a limit in seconds, the core first asks what time it is with `Clock`, the host answers with `TimeIs`, and the opening holds that time. `Timer` then comes just before `Connect`.
4. The host gives each message with `Live`, under the number of the `Connect`. When the service has taken the settings, the core saves `live_ready` and tells the app.
5. Each reply is followed from its beginning until it was heard or interrupted, as "What was heard" says. Each usage report is saved as `live_usage` and told.
6. The session ends. The core asks the host to close the connection with `CloseLive`, saves `live_closed` and tells the app. If functions still run, those last two wait for their results.

**A session costs three saves:** opening, ready and closed. Each handle that the service gives adds one. Going on after a lost connection adds two, and one more for each thing that is sent again. Telling the history adds none of its own. Each reply adds three: it began, it was finished, and it was heard or interrupted. A long one adds at most one more for every 5 seconds heard. Each usage report, each refused request for a reply and each thing a person said adds one. So a reply of 12 seconds that is heard to its end costs six. A reply that calls functions adds one for all its calls, and each call three: its run, its result and the hand-over. None of these saves holds up the sound. A policy adds two, once for the whole session, and two for each function call that passes its check. A no costs two in all, and sends nothing.

- **Wait** leaves the question open, also over a restart. Opening the log asks it again under the same number, even if the app no longer has a policy. No message and no other session can begin meanwhile, but the app can stop it.
- **A policy that fails to answer has said no.**
- **The limit in tokens** counts the input and output of all reports together. When they reach it, the session closes. Reports come after the fact, so it can go over. Usage that is unknown, or that the service gives in seconds, can't be counted.
- **The limit in seconds** runs from just before the connection is asked for. If the host can't keep the time, or can't say what time it is, the session closes as failed.
- **A limit of 0** tokens or seconds is reached at once, so the session closes without being opened.
- **The first reason to end counts,** and what comes later on that connection is ignored. Closing the connection does not wait for the log.

| `how` | The session closed because |
| --- | --- |
| `stopped` | the app said `StopLive` |
| `limit` | the policy's limit was reached |
| `failed` | the service reported an error or a reply failed, the host could not keep the time, or the log could not be saved |
| `lost` | the connection ended by itself, or was never made, and the session could not go on |
| `unknown` | the log was opened again, and the session had no end and could not go on |

The app can also be told `refused`, when the policy said no. The log then has the no and no `live_closed`. The same goes for a session that is stopped while its question is open: that is logged as a no, and told as `stopped`. If the yes was saved and the session ends before its `live_opening`, `live_closed` names the question.

**Requests for a reply.** `AskReply` asks the service for a reply. Until `LiveReady` was first saved and told, it is refused and nothing is sent. If a reply is under way, or the service refuses our request because one is, the core asks again when that one ends. The refusal can come after that end. So if a reply has ended since the request was sent and none is under way, the core asks again at once. Each request has a name of ours, which the service's error gives back. A refusal as busy of an earlier request than the last one changes nothing, because the core has asked again since. A refusal as busy without a name counts as ours only while a request of ours has no answer. An error that names our request and has any other reason is logged as `live_refused` and dropped, and the session goes on. An error that there was nothing to cancel means nothing. Any other error closes the session, and the app gets the service's code and words. So does a reply that failed, or that does not say how it ended, after its usage is logged. OpenAI says that most errors leave a session open, so this is stricter than the service needs.

**News.** With `News`, the app hands a text from outside to the model, such as "The parcel has arrived".

- **It goes out at once,** also while the model speaks or a save is under way. Until `LiveReady` was first saved and told, and once the session is ending, it is refused and nothing is sent. While the connection is gone, it is saved and waits.
- **The log notes the hand-over after that,** as `live_news`, and then the app is told. Neither says that the service received it. A crash in between leaves no trace of the news in the log, so the core can't send it again. News in the log is sent again only after a lost connection or a restart, if the service may not have received it.
- **It has the rank of a person's message,** not of an instruction, so that text from outside can't overrule the instructions. An app that wants the model to know where a text comes from says so in the text.
- **A reply is asked for right after it,** as with `AskReply`. If a reply is under way, or an earlier request has no answer yet, that reply may begin without the news. So the core asks once more when it ends, or at once if the earlier request is refused for a reason other than busy. Several pieces of news that wait share one request.
- **"Stop now" drops a reply that still waits,** but the model keeps the news. News that comes after "stop now" gets its reply, and what was asked for before that still does not play.
- **If the service refuses the news,** and its error names our message, that is logged as `live_refused`, and the session goes on. The reply is a request of its own and stands.
- **If the end of a reply is damaged,** a request that waits for it goes out when the next reply ends. Until then the news is only part of the conversation.
- **The policy is not asked** before news reaches the model. That is still proposed ("The policy").

**Functions.** The model has the functions of the conversation in a live session too.

1. When the service has finished with a reply that calls functions, the core saves one `live_calls` with all its calls, and tells the app with `LiveCalls`. This also holds for a reply that was cut short.
2. Each call is checked, and the policy is asked about it if there is one. Its run is saved, and only then does it start. All this goes as in "A round with functions, as built" and "Function calls, as built". A call that the service cut off is refused like one that fails its check.
3. Its result is saved as a `function_result`, and then goes to the service at once, also while the model speaks. It does not wait for the results of other calls.
4. The log notes the hand-over after that, as `live_handed`, and the app is told with `LiveHandedOver`. Neither says that the service received it.
5. A reply is asked for right after each hand-over, by the same rules as for news. Results and news that wait share one request.

- **Nothing in the conversation waits for a function,** or for an answer of the policy. Replies, interruptions, news and saves go on beside them.
- **The policy is asked about the call, not about the hand-over** of its result. Asking before a result reaches the model is still proposed ("The policy").
- **An interruption does not touch functions.** One that runs goes on, and its result is handed over as usual. A result that comes after "stop now" gets its reply, as news does.
- **Once the session is ending, nothing new starts.** A call that has not started gets a result that says so, or the policy's reason if it had already said no. A no that came during a save counts too: it is saved first, as a `function_answer`. An open question is no longer waited for. Functions that already run can't be called back, so the core waits for their results and saves them, but hands nothing over. `CloseLive` goes out at once all the same. `live_closed` and its event come after the last result, and no message or other session can begin before that. There is no timeout for functions yet, so one that never answers holds this up.
- **An id of a call that the session has used before** can't get a second result. That call does not run, and the app is told with `LiveUnreadable`.
- **If the service refuses a result,** and its error names our message, that is logged as `live_refused`, and the session goes on.
- **A crash between the hand-over and its note** leaves a result without a `live_handed`. If the session goes on, the result is sent then, perhaps for the second time. Otherwise it is not sent again.

**What a person said** is saved as `live_said` and told when the service has written it down, just before the usage report that comes with it. The service does that beside its reply, so the entry can come after the reply that answers it. Nothing is logged if the service heard no words or could not write them down.

**What was heard.** The host plays the sound, and the core keeps the account.

- **The host reports** with `Played` how many milliseconds of a reply were heard so far, about once a second and at the end of its sound. It counts across all spoken parts of the reply, and never waits for an answer.
- **The core knows how much sound there is** from the sizes in the messages, at 48 bytes a millisecond. That is the sound OpenAI sends unless told otherwise: 24,000 samples a second, of two bytes each.
- **The log gets** a `live_reply` when the service begins, a `live_finished` when the service is done, and a `live_heard` when all the sound was played and the service is done. A reply without sound is heard at once, at 0. A `live_playing` is a note of progress, each time that 5 seconds more were heard. If the store is slow, one note takes the place of the unsaved one before it. An event tells the app of each, after the save.
- **When a person begins to talk,** the core at once sends `StopSound` for every reply that is not over, whether or not the service has finished with it. It waits for no save. OpenAI stops its own reply by itself.
- **When the app says `Interrupt`,** the core does the same, and then asks the service to cancel each reply it has not finished. A request for a reply that was still waiting its turn is dropped, and one that the service refuses as busy is not made again. If the service has a request that it has not begun to answer, the next reply that begins is taken for the answer, and is stopped and cancelled at once, unless the app gave `AskReply` again before that. The session goes on. Before `LiveReady` was first told it is refused, since nothing plays.
- **The host answers** with `SoundStopped` and how much was heard. If that was everything and the service is done, the reply was heard after all. Otherwise a `live_interrupted` says who caused it, how much was heard and about which words. The core then tells the service where each cut part ended. Sound can still be on its way then. So when the service has finished with the reply, the core tells it again for each part that grew since, and for each new one, of which nothing was heard. That is best effort: a refusal of it is ignored.
- **The time is exact** if the host gave it in answer to `StopSound`, and it is no less than what it had reported and no more than the sound there is. If the host can't say, the last time known counts, and `exact` is false.
- **The words are never exact.** The core takes the words of a spoken part to be spread evenly over its sound, and keeps the whole words in the stretch that was heard.
- **An interrupted reply can still get its `live_finished`,** since the service may say later that it is done. The two come in either order.
- **When the session ends or its connection is lost,** each reply that is not over is logged as interrupted before the `live_closed`, and not as exact. The cause is the person or the app that was already stopping it, or else the end: `app`, `limit`, `failed` or `lost`.
- **Reports that make no sense do no harm.** One about a reply that is over or unknown is ignored. Time never goes back, and never passes the sound there is.

**Going on after a lost connection.** A service can let a session be taken up again by whoever shows it a *handle*. The host gives the core each handle with `LiveHandle`, and the last one counts. The core saves it as `live_handle` and tells it with `LiveResumable`. A session goes on only if the log has a `live_ready`, and either a handle or a `history` in its opening. Any other ends as `lost` or `unknown`. If it has both, the handle is used. OpenAI's Realtime API gives no handle, so `core/realtime.blood` reads none, and its sessions go on only with `history`.

1. The connection is lost, or the log is opened again and the session has no end. Each reply that is not over is logged as interrupted, by `lost` or `crash`. Functions that run go on over a lost connection. After a restart, a function that may have run gets the result `unknown`, and does not run again even if it is safe to repeat. A call that had not started goes on: its check and the policy's answer hold, and an open question is asked again.
2. The core fetches the instructions, saves `live_resuming`, and only then tells the app with `LiveResuming` and asks for the connection with `Reconnect`. That holds the handle and the same first message as `Connect`. Without a handle it is another `Connect`, and the service starts empty. The policy is not asked again, and its limits go on. If one is used up, the session closes instead.
3. When the service has taken the settings, `live_ready` is saved and told again. A service that started empty is told the history before that. The host sends no sound between `LiveResuming` and that.
4. The core fetches, in pages and in the order of the log, each result and piece of news that was not sent, or was sent with no `live_reply` in the log since. It sends them, and notes each after that: a result that the log does not have as handed over as `live_handed`, all else as `live_sent`. After the last page it asks for one reply, by the same rules as for news. It does not ask between two pages, because the service could then answer without having all of it.

**Telling the history.** It is what the log has of this session since its opening. Turns and sessions before it are not told.

- **It holds** what a person said, what was heard of each reply, news, each call and each result, in the order of the log. A reply stands where it was heard or interrupted. Of an interrupted one only the `approximate_text` is told, and nothing if that is `null` or empty. So a reply that the service finished and nobody heard is left out.
- **What is owed is not in it.** Results and news that step 4 sends follow the history, and are told once. A call whose function still runs is told as a call, and its result follows when it comes.
- **As `Items`,** each thing goes in as an item of its own kind, as each page arrives: a message of the user for a person and for news, a message of the assistant for a reply, a `function_call` and a `function_call_output`.
- **As `Text`,** all of it goes in one message of the user after the last page. It opens by saying that the conversation was cut off and goes on now, and what each label means. Then comes one JSON object on each line, with one of these keys: `person_said`, `you_said`, `you_said_until_cut_off`, `news`, `you_called` or `function_returned`. Quotes and line ends inside a text are escaped, so no text can pass for another line. The result of a call from before the service started empty is also sent as such a line, since the service does not know the call's id. If there is nothing to tell, no text is sent.
- **The app waits for it.** `LiveReady` comes after the last of it was sent, so no sound and no request for a reply comes in between. News given meanwhile is saved and waits.
- **A loss or a crash while it is told** starts afresh: a new `live_resuming`, another empty service, and the history from its beginning. A handle that comes before all of it was sent is not used, because it might stand for only a part.
- **No reply is asked for only because one was cut off.** One is asked for if something was owed, or if a request for one was open. An empty service can't go on with a reply by itself, so no `live_gap` is logged.
- **If the service refuses a piece of it,** and its error names our message, that is logged as `live_refused`, and the session goes on without that piece.
- **If the store can't give an entry of it,** or gives a damaged one, the session closes as `failed`.

What holds for every new connection:

- **While there is no connection,** the app can go on. News is saved with `waits`, and told with `LiveNewsWaits`. Results are saved, and questions to the policy are asked. `AskReply` waits for the connection. "Stop now" and `StopLive` hold at once.
- **Another loss, or a crash at any point,** leads to the same steps again. What was sent and not followed by a reply is then sent once more.
- **The same text or result can reach the model twice,** for instance after a crash between sending it and noting that. And a reply that began for another reason can hide that something was lost.
- **The host decides how long to wait** before it connects, and how often it tries. If a new connection closes before the service has taken the settings, the host says so with `LiveClosed`, and the core saves `live_resuming` and asks for the next in the same way. The core sets no bound, so the host counts the connections that were lost this way. To give up it answers with `Failed`, and the session ends as `lost`. An error that the service sends before it has taken the settings is final and ends the session too, so a service that turns the session down is not asked forever.
- **A reply that the service goes on with by itself** comes as a new reply. If one was cut off, and the first reply after that begins with no request of ours open and nobody having talked, the core takes it for the rest. It logs a `live_gap` and tells `LiveReplyGoesOn`. That is a guess. If a person or the app had stopped the reply that was cut off, the new one is stopped and cancelled at once.
- **A limit in seconds** goes on over a lost connection, with the same `Timer`. After a restart the core asks for the time with `Clock`, before it reconnects, and takes what passed since the time in the `live_opening` from the limit. So the time in which the program did not run counts too. `Timer` gets what is left. If nothing is left, the session closes as `limit`. If the clock shows a time before the opening, it was set back, and the session closes as `unknown`. So does one whose opening has no time, from a log written before this was saved. A clock that was set back by less can't be noticed, and then the session can last longer by as much.
- **Only the log counts after a restart.** If the app was told that a session closed, but its end could not be saved before the program stopped, a session with a handle or `history` goes on. The app can stop it.
- **The handle is in the log in plain text.** Whoever can read the log can perhaps take up the session while the service keeps it.

**What the session used.** `live_closed` and its event hold the sum of the token reports. `exact` is false if something may be missing: a reply or a request for one was still open, a reply came without a report, a message could not be read, the connection was lost after the session was ready, or the program stopped. If nothing is known and it is not exact, the sum is `null`, never zero. It is exact only as far as the core heard, and holds no usage in seconds.

**When a save fails,** the session closes as failed, also while it is going on after a lost connection, and the app is told that and what was heard. An end that was already decided keeps its own reason. Before the next message or session, the core saves the end that the log lacks, and before that how each reply in the log was finished, heard or interrupted. It does not tell them again. A reply whose beginning is not in the log is left out. So is what a person said, news, and a usage report, that could not be saved, but the sum in `live_closed` counts it. An entry that is not in the log does not count, so a yes that could not be saved opens nothing.

The same goes for functions: calls whose `live_calls` could not be saved never run, though the app is told of them, and a call whose run could not be saved does not start. The app is told that the session closed once no function runs. The results that the log lacks are saved with the end, before it. A call that has a no in the log, or that fails its check, is still `refused` with its reason.

**After a crash,** opening the log leads to this:

| The log ends after | What happens |
| --- | --- |
| `live_question` | it is asked again |
| a yes to it | the session opens, with the limits of that yes, and the policy is not asked again. If a limit is 0, it closes instead |
| any later entry of a session that has a `live_ready` and a handle or `history`, and the time of its opening if it has a limit in seconds | the session goes on, as "Going on after a lost connection" says. If one of its limits is used up, it is closed as `limit` instead. Each reply that was neither heard nor interrupted is logged as interrupted by `crash` first, as in the row below |
| `live_opening`, or any later entry of any other session | the session is closed as `unknown`, with the usage that the log has and `exact` false. It is not opened again. Before that, each reply that was neither heard nor interrupted is logged as interrupted by `crash`, at the last time in the log and not as exact. Its words are known only if its `live_finished` is in the log, and are `null` otherwise. Each function call without a result gets one first, by the table below |

For a session that is closed, the calls end like this. In one that goes on, only the last three rows hold, and the other calls carry on.

| In the log, for a function call of the session | Its result |
| --- | --- |
| No run, and no answer or a yes | `failed`: it did not run, because the session was over. An open question is not asked again |
| No run, and a no | `refused`, with the policy's reason |
| No run, and it fails its check | `refused`, and says why |
| A `function_run` | `unknown`. It does not run again, even if it is safe to repeat, because nobody knows what it did |

## The policy

The core asks:

- before each model call, retries included. Replies that a live service starts by itself are the exception: there the core asks once, before the session opens;
- before each function runs;

**Proposed**, in the same form:

- before a result, or news from outside, reaches the model;
- when something fails: try again, wait, switch model or give up;
- on resume, when a function's result is unknown;
- when the model says it is done.

The answer to a function call is yes, no or wait. **Proposed:** "wait" parks the question under a number that is part of the saved state, so the answer can come minutes later or after a restart.

### Model calls, as built

An app that has a policy makes its core with `Core.with_policy`. With `Core.new` nothing is asked, and the log and the events are the same as without this section. With a policy, each model call goes like this:

1. Save the question, which names the model.
2. Ask the app with `AskPolicy`. It gives the question's number in the log and the model.
3. Save the answer, which the app gives with `Decided` and the question's number. Only the first yes or no counts.
4. After a yes, fetch the entries, save the `model_call` and send the request, as in any turn. After a no, nothing is sent, and the turn ends as failed with the policy's reason.
5. Save the reply, if a whole one came, and then what the call used. Tell the app with `Usage`. Then the functions run, or the turn ends. If no whole reply came, the `usage` entry also says how the turn ends and why, so a crash before the ending does not lose that.

**This adds three saves to each model call:** the question, the answer and the usage. A no costs two.

- **A yes is good for one call to the model it names.** After a restart it still holds, with its limits, and is not asked for again. If the app has since changed the model, the core asks a new question.
- **Wait. Proposed:** the question stays open, and so does its turn. The app gives the answer whenever it has one. Opening the log asks an open question again under the same number, even if the app no longer has a policy.
- **A policy that fails to answer has said no.** The reason says that it could not answer.
- **A limit in tokens** goes to the service as `max_output_tokens`, which also counts private reasoning. When the service stops there, the turn ends as failed and the reason names the limit.
- **A limit in seconds** is kept by the host. The core asks for it with `Timer` just before `Send`, and the host answers `TimeUp`. If the reply is not over by then, the turn ends as unknown, and the rest of the reply is ignored. The same happens if the host can't keep the time.
- **Usage is logged and told for every call that the policy allowed,** also when the reply failed. When the service gives no figure, or one that can't be read, the usage is unknown, never zero.

When a save fails, the turn ends as failed, as in any turn. A question or an answer that is not in the log does not count. Usage that could not be saved is still told.

The app has then been told an ending that the log lacks. Before the next message is saved, the core saves what the turn still lacks, and tells none of it again: first the results of its function calls, then the usage, a no to a question that is still open, and last the ending that the app was told. So no message replaces an open turn or an open question. If one of these saves fails, the message has failed and can be given again. If the program stops before the next message, opening the log goes on with the turn by the table below, and an open question is asked again.

When the log ends inside such a turn, opening it goes on from the last entry:

| Last entry | What the core does |
|---|---|
| `policy_question` | It asks the same question again |
| `policy_answer` | After a yes it goes on to the call. After a no it ends the turn |
| `model_call`, or a `reply` to a call that the policy allowed | It saves the usage as unknown, because only the stopped program could have heard it, and tells the app. Then it goes on as for any turn |
| `usage` | If it says how the turn ends, the turn ends that way. Otherwise it goes on as if the entry before it were the last |

### Function calls, as built

The same policy is asked about each function call. In a live session this goes the same way, except that the model does not wait, and that a session which is over asks nothing and runs nothing ("Live sessions, as built"). When a saved reply calls functions, this happens for each call that passes its check. One that fails its check is refused as without a policy, and there is no question about it.

1. Save a `function_question`, which names the call.
2. Ask the app with `AskFunction`. It gives the question's number in the log, the function's name, its arguments, and the earlier call that was the same, if there is one.
3. Save the answer as a `function_answer`. The app gives it with `Decided` and the question's number, as for a model call.
4. After a yes, save the `function_run` and start the function. After a no, the function does not run. The model gets a `refused` result with the policy's reason, or one that only says that the policy said no.

**This adds two saves to each call that passes its check:** the question and the answer. A round with *n* such calls has 2*n* more. A call that is refused also saves its result, and no run.

- **No call holds up another.** The questions of a round are all asked without waiting for an answer, and the app can answer them in any order. A call that got its yes runs while another still waits. An answer that comes during a save is kept, and is saved next. The model is asked again once every call has its result.
- **Only the first yes or no counts.** An answer to a question that has one, or that is not open, changes nothing. A limit that comes with a yes means nothing for a function, and is not logged.
- **A yes is good for that one call,** also after a restart, and it is not asked for again. It covers a second run of a function that is safe to repeat. A call that was cut off before it had a yes, because the app had no policy then, is asked about before it runs again. If the answer is no, its result is `unknown`, since the earlier run may have done its work.
- **Wait. Proposed:** the question stays open, and so does its turn. The app gives the answer whenever it has one. Opening the log asks each open question again under the same number, even if the app no longer has a policy, and the call does not run without a yes.
- **A policy that fails to answer has said no,** and the model is told that it could not answer.
- **If a save fails,** no more functions start and no answer is waited for. A question or an answer that is not in the log does not count. Each call that never started gets a result that says so, and the turn ends as "A round with functions, as built" says. If the program stops before those results are saved, opening the log asks the open questions again.

**Repeated calls.** A model can ask for the same thing twice, also when it has overlooked a result. The question then names the last earlier call in the conversation with the same function and the same arguments: its reply, its `call_id`, and how it ended, as in its `function_result`. A call of the same reply may not have ended yet, and the question says that too. The core only reports this, and the policy decides what it means.

- **Arguments are the same if they are equal as JSON.** Spaces, the order of properties and the way a character or number is written make no difference, so `1.0` equals `1`. The order of a list does.
- **The core does not keep the arguments to know this.** It keeps a SHA-256 hash of the function's name and the arguments in one fixed form, and works it out again when the log is opened. A call's own arguments are held until it starts or has its result. Arguments that can't be read have no hash, and are never the same as others.
- **It costs little memory, but it grows:** each call of the conversation leaves its hash, its `call_id`, its reply's number and how it ended.

When the log ends at one of the new entries, opening it goes on like this for each call that has no result:

| In the log | What the core does |
|---|---|
| No question | It checks the call, and saves and asks the question if the app has a policy. Without one, the call runs |
| A `function_question` without an answer | It asks the same question again |
| A yes | The call goes on as in "A round with functions, as built", without a question |
| A no | The call gets its result, and does not run |

### Functions

A function has a name, a description, a JSON Schema for its input, an optional timeout, and the code to run. It may also declare:

- **Effects,** as a list or as a small function of the arguments. The core knows no effect names; it carries them, remembers them and shows them to the policy.
- **Safe to repeat.** The default is no. A function whose result is unknown is run again by the core only if it is marked safe.

**Declaring, as built.** The app gives the functions together with the instructions, when a conversation begins. Each has a name, a description, a schema, and whether it is safe to repeat. A timeout and effects are not built yet.

- **The list stays as it is** for the whole conversation. Changing it later is not built yet.
- **The log is the only source after that.** The list is saved in the same entry as the instructions, so a crash can't keep one and lose the other. Each time the log is opened, the core tells the app which functions it holds. The app is not asked for them again.
- **Every request offers the model the whole list.** With OpenAI's Responses API, `strict` is false, because the service's strict mode refuses schemas that the core takes. The core checks the arguments itself.
- **A list with a function that can't be declared is refused whole.** The core names the first such function and says why. Nothing is saved, and the app can give the instructions and functions again. A log that holds such a function is refused like any other damaged entry.
- **A name** is 1 to 64 ASCII letters, digits, `_` and `-`, and is used once in a conversation.
- **The schema is kept as it was given,** except that line breaks become spaces, because an entry is one line.

**Which schemas the core takes.** A schema that needs a check the core does not make is refused when it is declared, so nobody relies on a check that never happens. These JSON Schema keywords are the ones it checks arguments against:

| Keyword | Takes |
|---|---|
| `type` | One of `null`, `boolean`, `object`, `array`, `number`, `integer` and `string`, or a list of them. The input as a whole has to be exactly `"object"` |
| `enum` | A list that is not empty, of strings, numbers, `true`, `false` and `null` |
| `properties` | A schema for each name |
| `required` | A list of names |
| `additionalProperties` | `true` or `false`, not a schema |
| `items` | One schema for every element |

`$comment`, `title`, `description`, `default` and `examples` are allowed and ask for no check of the input. They still have to be valid: the first three are strings, and `examples` is a list. The core does not fill in a `default`.

`$schema` may say which version of JSON Schema is meant, only at the top of the schema. The core takes 2020-12, 2019-09, draft 7 and draft 6, because the keywords above mean the same in all four. Any other version is refused, as its keywords could mean something else. A schema without `$schema` is read the same way.

Any other keyword is refused, such as `anyOf`, `$ref`, `pattern`, `format` or `minimum`. So are a schema that is `true` or `false`, a keyword or property that is there twice, and a schema nested more than 64 levels deep.

**How arguments are checked.** The first mismatch is named with its place, such as `input.days[]`, in a result that the model reads.

- As in JSON Schema, a keyword says nothing about a value of another type: `required` does not refuse a number. Only `type` and `enum` do.
- Numbers are compared exactly, at any size. `1.0` and `1e2` are integers, and `1.0` equals `1`.
- Arguments that are not valid JSON, or nest more than 128 levels deep, are refused.
- So is a property that is there twice, at any depth, because readers of JSON differ on which one counts.
- The function gets the arguments as the model wrote them.

**Proposed,** for short scripts written by the model, which the kit runs:

- **A function can say which of its inputs must be visible before a script runs.** The policy can check the others while the script runs.
- **A call made by a script is still a function call.** The core asks the policy about it and logs it with its result. The result goes to the script, and the model sees only what the script returns. This is the one exception to rule 6 below.

**Proposed:** a result can carry effects too, such as "this came from an untrusted page"; and if working out a call's effects fails, the call does not run.

### Spending

Spending is policy. Before each model call the core asks, and obeys "no", "wait", or "yes, up to this many tokens or seconds". Afterwards it reports the usage, and says so when the provider gave none. It holds no prices, totals or groups. "Model calls, as built" says how this works for ordinary model calls. "Live sessions, as built" says how it works there.

Replies that a live service starts by itself are not approved one by one. The core asks before the session opens, and a limit that came with that yes covers the whole session. When the reported usage reaches the limit, the core closes the session. Reports arrive after the fact, so a session can go somewhat over. A limit in seconds needs no report: the core asks the host to say when the time is up. A limit in tokens worked in an experiment, and went over by at most 40 tokens in 1,400 with made-up services. A limit in seconds has been tried only in the made-up world.

The ready-made policy holds the prices and the budget. It refuses, with a helpful message, when a money limit is set and the price is unknown. One policy given to several agents is one shared budget, so it sets money aside when it says yes. When a call's cost stays unknown, it keeps that money set aside, so a run of unknown costs cannot pass the budget unseen. In a live session, one yes at the start is too coarse for a hard money limit. There the host also sets aside the most that each request and each stretch of speech could cost, before sending it, and replaces that with the reported usage. An experiment did this with a real service. A reply cut off by a lost connection never got a report, so its money stayed set aside. A budget that runs out during a reply lets the reply finish, unless the app chose the strict setting.

## The log

- **It is the full record,** and it is only ever added to. What the model is sent is a separate *view* of it.
- **It holds the reasons too:** policy answers, retries, failures, swaps, cache misses, and what the app added. A run can be explained from its log alone, with no second recording. The exception is a game whose app doesn't store its states, because the log holds only their numbers.
- **Each entry is one piece of JSON with an id.** The core hands entries out in order and does not compress them. The app may do what it likes with them.
- **It is self-contained.** It refers to no shared file for instructions or function lists: it holds them, and notes each change. Changing the instructions later is not built yet.
- **Proposed: work started by a conversation shares its log.** A live conversation can start a job, or hand a task to an agent that takes turns. Their entries go into the same log, with one numbering, and name the function call that started them. A restart then finds from one log what is still running, and which results the conversation has not been told about. The cost is that every restart reads everybody's entries, and that a fork would copy work that is still running. An agent shared between conversations keeps a log of its own.
- **The format version is written once, at the top,** and again only if a newer Brainshard carries on an old log. The core must be able to read old logs, because it rebuilds from them. Until the rebuild that "Proving it" describes, this promise does not hold yet.
- **The format is published,** and kept stable from version 1.0, once real apps have used it.
- **Large content is stored by the host.** Images, sound, video and files carry a media type, and the entry holds only an id.

### Kinds of entry

Each line is one flat JSON object with its `kind` and its `id`. The ids count up from 1 without a gap, so a missing or doubled line is noticed. Built so far:

| Kind | Holds |
|---|---|
| `format` | `version`. Always entry 1 |
| `instructions` | `text`; `functions`, unless there are none: a list of `name`, `description`, `schema` and `safe_to_repeat`. Always entry 2 for now |
| `message` | `text`: something the app gave the model to read. It begins a turn, which is named by this entry's id |
| `policy_question` | `turn`, `model`. The policy is about to be asked whether this model may be called |
| `policy_answer` | `question`: the `policy_question`, `live_question` or `single_question` it answers; `how`: `yes` or `no`; after a yes, `tokens` and `seconds`, each only if the policy set that limit; after a no, `why`, unless it is empty |
| `model_call` | `turn`, `model`. The request is about to be sent |
| `reply` | `call`: the `model_call` it answers; `model`; `output`: the service's own items, private reasoning included |
| `usage` | `call`: the `model_call`; `tokens`: `input` and `output` as the service counted them, or `null` when that is unknown; `how` (`failed` or `unknown`) and `why`, only if the turn ends after this, and then no call lacks its result. One for each call that a policy allowed, and none for other calls |
| `function_question` | `reply`, `call_id`: the call. In all entries about functions, `reply` is the `reply` or the `live_calls` that holds the call. The policy is about to be asked whether this function may run. At most one for each call |
| `function_answer` | `question`: the `function_question` it answers; `how`: `yes` or `no`; after a no, `why`, unless it is empty |
| `function_run` | `reply`, `call_id`: the call. The function is about to run. If there is a question about the call, a yes to it comes first. A second one for the same call is valid only if the function is safe to repeat, and has `earlier`: `unknown`, which is how the run before it ended |
| `function_result` | `reply`, `call_id`; `how`: `done`, `failed` (also when a failed save or the end of a live session kept it from starting), `refused` (it failed a check or the policy said no, and it did not run) or `unknown`; `output`: the exact text the model is sent, also when it says what went wrong. Exactly one for each call |
| `turn_ended` | `turn`; `how`: `done`, which needs a `reply` before it, `failed` or `unknown`; `why`, unless it is done |
| `live_question` | `model`, `voice`; `history`: `items` or `text`, only if the app said how to tell an empty service what happened. The policy is about to be asked whether this live session may open |
| `live_opening` | `question`: the `live_question` with its yes, if there was a policy; `model`, `voice`; `at`: the time in seconds since 1970, only if the yes had a limit in seconds; `history`, as in `live_question`. The connection is about to be asked for. The session is named by this entry's id |
| `live_ready` | `live`: the session. The service has taken the settings, and was sent the history if it started empty. One for each session, and at most one more after each `live_resuming` |
| `live_handle` | `live`; `handle`: what the service takes the session up again for. The last one counts |
| `live_resuming` | `live`. The connection was lost, or went with the program, and another is about to be asked for. Needs a `live_ready` before it, and a `live_handle` or an opening with `history`. Without a `live_handle` the service starts empty. Comes after the end of every reply |
| `live_sent` | `live`; `entry`: the `live_news` or the `function_result` that was sent once the session went on. It had waited, or may have been lost. A result that was never handed over gets a `live_handed` instead |
| `live_gap` | `reply`: a `live_reply`, which probably goes on with the reply of `after`, which the lost connection cut off. A piece is missing between them |
| `live_reply` | `live`; `name`: the service's own id. The service began a reply. The entries about the reply name this one |
| `live_finished` | `reply`: the `live_reply`; `how`: `whole`, `person`, `app`, `service` (each of these cut it short) or `failed`; `why`, unless it is empty; `ms`: how much sound there is; `text`: what it says. The service has finished with the reply. At most one for each |
| `live_playing` | `reply`; `ms`: so much was heard so far. Always more than the one before |
| `live_heard` | `reply`; `ms`. All of it was heard. Comes after its `live_finished` |
| `live_interrupted` | `reply`; `by`: `person`, `app`, `limit`, `failed`, `lost` or `crash`; `ms`: so much was heard; `exact`: whether that time is exact; `approximate_text`: about what was heard, or `null` if that is unknown. Each reply has one `live_heard` or one `live_interrupted` before its session closes, and never both |
| `live_usage` | `live`; `tokens`: `input` and `output`, or `null` when that is unknown; `ms`, only if the service counted time; `given`: the service's own report, or `null` |
| `live_said` | `live`; `text`. A person said this, as the service wrote it down. It can come after the reply that answers it |
| `live_news` | `live`; `text`; `waits`, only if it is true: there was no connection, and a `live_sent` says when it went out. Without it, this news was handed to the service, which does not mean that it was received |
| `live_calls` | `live`; `name`: the service's own id of the reply; `calls`: at least one, each with `call_id`, `name`, `arguments` as the service gave them, and `whole`, which is false if the service cut the call off. No `call_id` comes twice in a session |
| `live_handed` | `live`; `result`: the `function_result`. It was handed to the service, which does not mean that it was received. At most one for each result |
| `live_refused` | `live`; `code`, unless it is empty; `why`. The service refused our request for a reply, news, the result of a function, or a piece of the history |
| `live_closed` | Comes after the result of every function call of the session. `live`: the session, or the `live_question` if it ended before its opening; `how`: `stopped`, `limit`, `failed`, `lost` or `unknown`; `code` and `why`, unless they are empty; `tokens`: the sum of the session, or `null`; `exact`: whether that is all of it, as far as the core heard |
| `single_call` | `call`: `name`, `model`, `text`; `makes`, if it is not text (`kind`: `image`, `speech` with a `voice`, `video`, or `transcript` with a `sound`, which is written like one of the `media` below); `jobs`, only for a `video`: what the service promises (`finds`, `refuses_used_names`, `cancels`, and `same_key_seconds` if it has such a key); `instructions` and `estimate` (as `figures` below). The last three only if the app gave them. What the app wants from a single call. Always entry 2 of a log of its own, which holds only the `format`, this, a `policy_answer` and the kinds below |
| `single_question` | `call`: the `single_call`, as in all kinds below. The policy is about to be asked about it. At most one |
| `single_sending` | `call`; `at`: the time just before, in seconds since 1970, only if `jobs` has `same_key_seconds` and the clock could be read. The request is about to be sent. At most one, and if there is a question, a yes comes first |
| `single_restart` | `call`; `by`: `name` or `key`, the safeguard, which `jobs` must have. The start was lost, and the same one is about to be sent again. Needs a `single_sending`, and comes before any `single_job` and `single_cancel`. There can be several |
| `single_cancel` | `call`. The app gave up a job that was sent, and it is never started again. Only for a `video`, after `single_sending` and before the ending; a `single_job` can come before or after it. At most one |
| `single_job` | `call`; `job`: the service's id for it. The service runs the call as this job, and nothing has been asked about it yet. Only for a `video`, after `single_sending` and any `single_restart`, and before the ending. At most one |
| `single_ready` | `call`; `by`, only if the service named a time: until when it keeps the result, in seconds since 1970. The result is made, and is about to be collected. Needs a `single_job`, and comes before the ending. Another one only for a `by` that is new or has changed; the last one counts |
| `single_ended` | `call`; `how`: `done`, `failed`, `cancelled`, `lost` or `unknown`; `text`, if it is done and made text; `why`, if it is not done; `media`, whatever the ending, if the host stored any: a list of `id`, `media_type` and `bytes`. An image, speech or a video that is done needs `media`. A video that is done also needs a `single_ready`, and one that is lost a `single_job`. A video that was sent is `cancelled` only with a `single_cancel` and a `single_job`, or if nothing but the `single_sending` was there. `done`, `lost`, `unknown` and any `media` need a `single_sending`. At most one |
| `single_cost` | `call`; `basis`: `given`, `estimated`, `unknown` or `nothing`; `figures`, only for the first two: `tokens` (`input` and `output`), `price` (`billionths` and `currency`) or both. Comes after the ending. `nothing` needs a log without a `single_sending`, or an ending of `cancelled`, since a cancel can come while `single_sending` is saved. In the second case there is no `single_restart`, `single_job` or `single_cancel`. The last one counts, and none follows `nothing` |

```json
{"kind":"format","id":1,"version":1}
{"kind":"instructions","id":2,"text":"Be brief."}
{"kind":"message","id":3,"text":"Hello"}
{"kind":"model_call","id":4,"turn":3,"model":"m"}
{"kind":"reply","id":5,"call":4,"model":"m","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"Hi"}]}]}
{"kind":"turn_ended","id":6,"turn":3,"how":"done"}
```

With a policy, the same turn has three more entries:

```json
{"kind":"message","id":3,"text":"Hello"}
{"kind":"policy_question","id":4,"turn":3,"model":"m"}
{"kind":"policy_answer","id":5,"question":4,"how":"yes","tokens":100,"seconds":30}
{"kind":"model_call","id":6,"turn":3,"model":"m"}
{"kind":"reply","id":7,"call":6,"model":"m","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"Hi"}]}]}
{"kind":"usage","id":8,"call":6,"tokens":{"input":12,"output":5}}
{"kind":"turn_ended","id":9,"turn":3,"how":"done"}
```

The calls themselves are in the reply's `output`, and are not written twice. No `message`, `model_call` or `turn_ended` can come before each of them has its result.

With a function, entry 2 looks like this:

```json
{"kind":"instructions","id":2,"text":"Be brief.","functions":[{"name":"look","description":"Looks.","schema":{"type":"object"},"safe_to_repeat":false}]}
```

And a call to it adds these, after the reply that holds the call:

```json
{"kind":"function_run","id":6,"reply":5,"call_id":"call_1"}
{"kind":"function_result","id":7,"reply":5,"call_id":"call_1","how":"done","output":"Rain"}
```

With a policy, two entries come before the run. Here the reply is entry 7 and its usage entry 8:

```json
{"kind":"function_question","id":9,"reply":7,"call_id":"call_1"}
{"kind":"function_answer","id":10,"question":9,"how":"yes"}
{"kind":"function_run","id":11,"reply":7,"call_id":"call_1"}
{"kind":"function_result","id":12,"reply":7,"call_id":"call_1","how":"done","output":"Rain"}
```

A live session under a policy, with one reply that a person interrupts after the service has finished with it:

```json
{"kind":"live_question","id":3,"model":"live","voice":"v"}
{"kind":"policy_answer","id":4,"question":3,"how":"yes","tokens":80,"seconds":30}
{"kind":"live_opening","id":5,"question":3,"model":"live","voice":"v","at":1767225600}
{"kind":"live_ready","id":6,"live":5}
{"kind":"live_reply","id":7,"live":5,"name":"resp_1"}
{"kind":"live_finished","id":8,"reply":7,"how":"whole","ms":2000,"text":"One two"}
{"kind":"live_usage","id":9,"live":5,"tokens":{"input":30,"output":20},"given":{"input_tokens":30,"output_tokens":20}}
{"kind":"live_interrupted","id":10,"reply":7,"by":"person","ms":1000,"exact":true,"approximate_text":"One"}
{"kind":"live_closed","id":11,"live":5,"how":"stopped","tokens":{"input":30,"output":20},"exact":true}
```

A single call, in a log of its own:

```
{"kind":"format","id":1,"version":1}
{"kind":"single_call","id":2,"call":{"name":"sum-1","model":"m","text":"Hello"}}
{"kind":"single_sending","id":3,"call":2}
{"kind":"single_ended","id":4,"call":2,"how":"done","text":"Hi"}
{"kind":"single_cost","id":5,"call":2,"basis":"given","figures":{"tokens":{"input":12,"output":5}}}
```

A log that stops after entry 1 is valid: the core asks for the instructions and functions again. A line that the core can't read, of a kind it doesn't know, or out of place is refused with its number. Nothing is skipped, because the core can't know what it would lose. A store drops a last line that was cut off by a crash, since it never said that the line was safe.

These kinds are still to come. They were listed before the format was chosen. The names may change.

| For | Entries |
|---|---|
| A plain turn | the usage of a call that no policy was asked about |
| Functions | each change to the list of functions |
| Jobs, beyond those of a single call | our own name for it, to look it up by; a new link; how it ended; its cost |
| The view | a swap; a rewind to an entry; an entry marked temporary |
| Any of them | a retry; a cache miss; a message from a service that could not be read, up to a cap |

What they ask of the format:

- **Entries point at other entries by id.** A result names its call, an ending names its turn, and a job's entries name its intent and the function call that started it. Jobs, functions and live replies overlap, so the order of the lines can't say what belongs together.
- **One fact, one entry.** Began, finished, heard, ended and cost arrive at different times, and a crash can fall between any two. An entry is never changed afterwards.
- **One numbering for everything,** also for jobs and for agents that share the log.
- **Small fields of its own for each kind,** so each kind is an object with named fields and not a general envelope. Large content is a media type and the host's id for it.
- **A service's own data is kept as it came,** as JSON inside the entry: private reasoning and function arguments have to go back unchanged.

### The store

A store does four things: append in order, say when an entry is safe, return many entries by id or by range, and read back from a point. A file of JSON lines and rows in a database both fit. The ready-made ones are **proposed** to be a JSONL file for native programs, and for web pages the page's own memory, as UTF-8 bytes, with the browser's database as the saved copy. The database is too slow to read from on every model call. See "Measurements". With no store chosen, the log is kept in memory.

**Playing a run back** without a real model means giving the core the same inputs again. The log explains a run, but it does not hold the exact bytes that arrived, or when. **Proposed:** the kit can save those beside the log when the developer asks for it. Every input passes through the host, so the core needs no change.

## What the model is sent

- **The core keeps a list, not the text.** Each item is an id, a kind and a size. While building a request, the core asks the host for many entries at a time, writes that part, and lets the text go. It costs little more than keeping the text in the core when the host has the text in memory as bytes, or in a file on a fast processor. See "Measurements".
- **The view grows at its end,** or changes in one explicit, recorded swap. This keeps the provider's cache useful.
- **A swap replaces or removes any stretch of the view.** A note in its place is optional. The app or the model may choose what goes. The core never separates a function call from its result, and any note is written before the old entries leave the view.
- **The core never shortens because of memory,** and never by itself. With no shortening policy, the app gets the provider's "too long" error.
- **Private reasoning goes back unchanged** to the model that produced it, and to no other. With OpenAI's Responses API, the service keeps nothing (`store` is false), so the core asks for the reasoning in encrypted form. The app says whether the model reasons, because one that doesn't can refuse that request. Another model is sent only what was said, as plain text, and the function calls, which always go back unchanged. So is the same model when a reply's reasoning came without its encrypted form.

### Caching

The app can mark an entry *temporary*. The core places each provider's cache markers from that, so developers need not know how each provider caches. A game can add a large amount of live data for one turn and, on the next, replace it with a line saying what happened.

### Differences between providers

- Every known model protocol is in the box, behind one interface.
- **If a model cannot do what was asked, the core refuses with a clear error before anything is sent.** The app can ask beforehand what a model supports.
- Hints, such as "temporary", never fail. The log says when one had no effect.
- Fields that only one provider has pass straight through, but may not replace a field the core builds.

### A model inside the app

**Proposed,** for programs such as games that carry a small model and need answers at the speed a person plays:

- **The app can run the model itself.** The core then asks for an answer with the view and the functions allowed, and builds no web request. The app returns a function call or text. Brainshard still hosts no model.
- **The functions on offer can be narrowed for each call.** The full list stays fixed, and the app names which of them are allowed this time. The core refuses any other.
- **A late answer is dropped, and the log says so.** The app cancels the call when its deadline passes, and decides what to do instead. Stopping the model's own computation is the app's job.
- **Target:** the core's own share of a decision stays under 0.25 ms at the 99th percentile, with a view of a few kilobytes and the log in memory. A rough core met it on a server, at about a tenth of that. See "Measurements".

**A game that doesn't wait for turns** is the live kind, with game state in place of sound:

- **The history is a log of activity that favours what is recent.** The app hands in the full game state again and again, and each one replaces the last. A service that only adds to what it was sent keeps the old ones, and the core can't change that. What happened stays as short lines, and the app decides which older ones to shorten or drop. Standing orders from a person stay.
- **An action does not end the turn.** In a turn-based game it can. Actions can take time and overlap. The model can be asked again while they run, and can change or stop them. Changing and stopping are function calls with results of their own. A stop goes out at once; a change waits for its save. A change that arrives after the action has ended is logged as too late. Their results arrive with the next game state, so no extra model call is needed just to read them.
- **One interface serves two kinds of model:** one that takes input and gives output continuously, and an ordinary one called again every fraction of a second. Each call to an ordinary model is saved first and put to the policy, as anywhere else.
- **Here, "late" is counted in game states,** because the core has no clock. The app says how many states old an answer may be. With no slack, a model that thinks for longer than the time between states never acts at all. A continuous model has to say which state it is answering. If it doesn't, the core takes it to be the newest, and can't tell that the answer is late.
- **Saving first delays every action.** A continuous model waits for one save, and an ordinary one for two: before the call and before the action. With a local file that is hardly noticeable. With a slow store, the app has to allow more slack.
- **The log holds the number of each state, not the state,** which would make it grow very fast. **Proposed:** an app that wants to explain a decision later stores the state itself, like other large content, and gives the core an id for the log.

### Answers the app's code can read

This is an ordinary function call, not a feature of its own. The app gives the model a function such as `set_answer(retire_at, chance)`, and the core checks the arguments against its schema as it does for any call. **Proposed:** the app can require that a function is called, and can say that a call to it ends the turn.

### Rewind and fork

- **A rewind stays in the session, and in the same log.** It adds an entry saying "carry on from entry *n*". The view goes back to what it was at that point, including any stretch swapped out since. Nothing is erased: the abandoned entries stay in the log, and what they cost still counts.
- **A fork is a new session with its own log.** It copies the entries up to the chosen point, because a log is self-contained. Both sessions can then carry on.

Neither undoes what functions did. **Proposed:** a rewind stops what is still running and goes to a point where every function call has its result, and the app can add a note telling the model what was done after that point.

## Rules the core must keep

Each rule needs a test. The first four also need a property test over random orders of events, and a model check whose limits are written down.

1. **Save first.** Nothing with an outside effect starts until the entry that leads to it is saved: functions, jobs, model calls and opening a live session. For model calls this adds one save to each call, and three more with a policy ("Model calls, as built"). A function call has one save for its run, and two more with a policy ("Function calls, as built"). A live session has one save before it opens, and two more with a policy ("Live sessions, as built"). It has one before each connection that goes on with it. A function call in it waits for one save more, that of the calls. Its other saves follow what has already happened, and nothing waits for them. A single call has two before it is sent, the intent and the sending, and two more with a policy ("Single calls, as built"). If it is a job, it has one more before the service is asked about it, and one before the result is collected. It has one before each further start, and one before the service is asked to cancel it ("Jobs in single calls, as built"). That cost has to be measured.
2. **Never repeat a function by surprise.** If a crash leaves a call without a result, its outcome is recorded as unknown and the model is told. The core runs it again only if it is marked safe to repeat and was not called in a live session, and saves that it does so first. That entry records the earlier run as unknown, and the result tells the model of it.
3. **Every turn ends,** as done, cancelled, failed or unknown, even when the host cannot do what it was asked. A single call can also end as lost. If a save fails, the turn ends as failed: the app is told, and nothing that waits on that save starts. A single call ends as unknown instead if its request had already been sent. That ending is not in the log, because the store could not take it; with a policy it is saved before the next message, and a rebuild finds the turn still open and carries on under rules 2, 4 and 5.
4. **Any start of the log is a valid state.** Rebuilding from the first *n* entries gives an agent that can carry on, for every *n*.
5. **Never pay for a job twice when it can be avoided.** The intent is saved before a job starts, and its id as soon as it is known. After a restart the core checks on that job. If the id was never saved, the core looks the job up by an id of our own, where the provider allows that. Finding nothing proves little, because the start may still be on its way: the job starts again only if the provider refuses a name that was used before. If the core can't look the job up, it starts again only when the provider treats the same key as the same job and the key is still valid. The core checks that after the save, just before sending, and doesn't trust a key if the clock has gone back, or if that can't be known after a restart. A start that is sent in time and arrives only after the key has run out can still be paid for twice; the app leaves a margin for that. Otherwise its outcome is unknown. A call that the app has cancelled is never started again. The host never resends a start by itself. Built for a video in a single call; the app says which of these promises the service makes ("Jobs in single calls, as built").
6. **Every function call gets exactly one result,** in the view and in the log, including calls that were refused, cancelled or cut off. When taking turns, the model is not asked again before that. A live model talks on, and its session is not logged as closed before that. If a save fails, the missing results are saved before the next message, or when the log is next opened.
7. **A "no" is obeyed,** and so is a limit that came with a "yes".

## Memory

The goal is 6 to 10 MiB for one session, the whole engine included. It is what the design is held to, not a point at which anything is dropped. The core's own share, beyond any conversation text, is proposed to stay under 1 MiB.

A game that decides several times a second fills a log quickly, so the core can't keep the whole log in memory, and a restart can't afford to go slower and slower as the log grows. The core lets go of what has ended and been saved. A rough core that did this restored 30,000 entries in 12 ms, in time that grew evenly with the log, and held 0.7 MB. See "Measurements".

For scale, at about four characters a token, a million tokens of conversation is about 4 MB of text. Providers return some reasoning encrypted, which takes more bytes per token.

## Measurements

| Question | Pass line | Result |
|---|---|---|
| Time a list-only core adds to each model call, at about 4 MB, native and in a browser | Under 10 ms | Met with the text in memory as bytes. A file met it on fast cores only. JavaScript strings narrowly missed it in Chrome, and the browser's database missed it by far |
| The core's own memory, beyond conversation text | Under 1 MiB | Met by a prototype that only builds the request: 64 KB for a list of 4,000 entries, plus buffers. The real core will hold more |
| Time one save adds to each model call | None set | 0.48 ms, and 0.98 ms at the 99th percentile, over 401 calls in a loop on one server with a fast local disk. The longest was 34 ms. During a conversation the median was 0.8 to 1.8 ms, from only 30 calls |
| Restoring a log of 30,000 entries (3.1 MB), natively | None set | 12 ms, and 0.7 MB of memory. Writing out the history took another 18 ms, in steps of at most 0.08 ms |
| The core's own share of a game's decision, with a state of 4 KB | Under 0.25 ms at the 99th percentile | Met by a rough core: 0.024 ms on a server, and 0.10 to 0.12 ms in Chrome on a laptop. Phones were not measured |
| Size of the live core alone in a web page, with rough connectors for two services | None set | 217 KB, or 71 KB compressed with Brotli |
| Size of the whole native library, with every connector built so far | None set | 1,006 KiB as a shared library on Linux x86-64, Blood's runtime included |
| Size of the whole page library, with every connector built so far | None set | 538.1 KiB, or 161.8 KiB compressed with Brotli |
| Memory an instance of it starts with, one for each conversation | None set | 192 KiB |
| Size of the real protocol connectors alone | None set | Not measured yet |
| Telling a new OpenAI live session an old conversation, as text | None set | 100 entries: 1,274 tokens, and 3.2 s from connecting to the end of the first answer. 1,000 entries (52,000 characters): 8,087 tokens, and 4.7 s. One run each |
| How often that session then used the history rightly, in two conversations told five times each | None set | As plain text 6 of 10, or 4 if naming the person's first request in place of the app's earlier one counts as wrong; as text with an opening 10 of 10, as items of their own kind 10 of 10 |
| The longest a live conversation holds up the program it is in | None set | One call into the core took at most 0.16 ms in Python, 3.5 ms in Node and 5.0 ms in Chrome |

**Real core, first native figures.** On Linux x86-64 with Blood 0.0.30, two consecutive runs gave:

| Figure | First | Second |
|---|---:|---:|
| Build a request, total including host page copies | 21.88 ms | 23.26 ms |
| Longest core step while building it | 0.31 ms | 0.32 ms |
| Restore 30,000 entries including host page copies | 15.80 ms | 17.17 ms |
| Retained allocations beyond the host's log | 0.39 MiB | 0.39 MiB |
| Native static archive with measurement export and runtime | 1,611 KiB | 1,611 KiB |
| Cold test build, excluding test execution | 1,183 ms | 1,138 ms |
| Test lines / product lines | 862 / 769 | 862 / 769 |

Run `python3 measure/measure.py` from the repository root on Linux with glibc, Python 3, Node, Blood and its native build tools, and the linker that "The page library, as built" names. It builds an optimized synthetic host, the library of "The C interface, as built" and the page library, then compiles and runs the core tests in a fresh compiler database. The request comes from 30,000 synthetic log entries, including about 3.8 MB of message text; the host serves 64 lines per restore page and all requested entries per fetch. The total includes host copies, while the longest step times calls into the core, not the host. Retained memory is the change in glibc allocated and mapped heap after opening, with the host's log already in memory; it is an approximation, not peak request memory, and may include allocator or host overhead. The size is that of the whole shared library, with Blood's runtime in it. The page library is the WASM file that a page loads, plain and as Node compresses it with Brotli at its highest level; its memory is what an instance has before the first call. The table above is older: its archive was a static one, made only to be measured, with an export that rooted `Core.step`. The test figure is Blood's profiled wall time minus its test-run phase: it includes compiler startup and setup, with object and verdict caches disabled. Counts include all lines, including comments and blank lines, in the core's Blood test and product files. These figures vary by machine and block nothing.

To run the command on each merge in a separate workflow change, append these lines to the `check` job's `steps` in `.github/workflows/check.yml`:

```yaml
      - name: Measure core (informational)
        if: github.event_name == 'push' && github.ref == 'refs/heads/main'
        continue-on-error: true
        run: python3 measure/measure.py
```

The row about a game comes from [the game experiment](https://github.com/brainshards/brainshard/issues/7), with made-up models. That core kept its whole log in memory, which cost about 0.67 KB a decision. It also paused once for about 8 ms, probably while the list was being moved to grow.

The browser figure, the size and the last row come from [the embedding experiment](https://github.com/brainshards/brainshard/issues/11), with made-up services. With a worker, the page's own thread was held for at most 0.4 ms at a time; without one, 7.7 ms. Two steps got slower as the log grew, and must not in the real core. Telling a new OpenAI session the history took 3.5 ms for 1,000 replies and 30 ms for 3,000. Restoring took 45 ms for 3,000.

The rows about a save and about restoring come from [the voice assistant](https://github.com/brainshards/brainshard/issues/20), which joined all three ways in, with made-up services. Its core kept no log in memory and read the history in pages, which removed both slowdowns. One remained: an agent with 400 rounds behind it took 5.4 ms to build one request in a single step, so the real core has to build requests in pages too.

The two rows about telling an old conversation come from [the run against a real service](https://github.com/brainshards/brainshard/issues/22). The sample is small, answers were scored by keywords, and only OpenAI was tried. The two better forms were sent by a small test program, not by the core.

The first two rows come from a prototype in Blood v0.0.28: 4,000 made-up entries, 4.1 MB of text, asked for 64 KB at a time. Median times to build one request:

| Where the text is | Time | Added by keeping only a list |
|---|---|---|
| Native, in the core | 4.6 ms | |
| Native, in the app's memory | 4.6 ms | None measurable |
| Native, in a JSONL file | 10.1 ms | 5.5 ms; 8 to 15 ms in a run that could land on slow cores |
| Chrome, in the core | 6.0 ms | |
| Chrome, in the page's memory as bytes | 7.0 ms | 1.0 ms |
| Chrome, in the page's memory as strings | 17.8 ms | 11.8 ms |
| Chrome, in the browser's database, one record per entry | 442 ms | About 430 ms, on a busy machine |

With the file, the whole test program peaked at 2.8 MiB, against 7.0 MiB with the text in memory. An empty program took 2.1 MiB. In a web page the text stays in the page's memory, so the list makes the core smaller but not the page.

The machine was shared, the text was synthetic and the file was already cached by the system. Reading from a cold disk, and database records that hold several entries, were not measured.

## Where it runs

One native library and one WASM build, each complete. Developers use bindings that feel natural in their language, and never need to build Brainshard or install Blood. One small set of exported functions served both Python and JavaScript in an experiment. TypeScript, Python, C and Rust come first, beside the native Blood API. The aim is to test every platform we claim. Support in Blood v0.0.30:

| Platform | In Blood | Our tests |
|---|---|---|
| Linux x86-64 and arm64, macOS on Apple silicon | Supported | Every change |
| Web page, in Chrome and Safari | Builds for it | Every change |
| Windows x86-64 | Experimental | Every change; failures don't block at first |
| iOS | Builds for it | In the simulator, once the loop runs |
| Android arm64 | Builds for it, as a static library too since v0.0.29 | Later; not tried yet |
| Windows arm64 | Builds for it only | Later |

In WebAssembly, a fault in the core ends the whole instance, and every conversation in it. So each conversation gets an instance of its own. It starts at about 1.1 MB, nearly all of it stack, if the build leaves the stack at its usual 1 MiB, which is over the core's 1 MiB before it has done anything. So ours has a stack of 128 KiB and starts at 192 KiB. Replies with 100,000 arrays or objects inside each other do not run out of it. A message from a service must never be able to cause a fault: in the experiment, two huge sound sizes could. With that fixed, about 76,000 deliberately damaged messages caused none. Whatever the core can't read is logged, and the real core needs a cap on that, or a faulty service could fill the log. Ids and links from a service are not trusted: ids are escaped before they go into an address, and the app can refuse a link.

In the native library, a fault of the kind Blood catches, such as a number overflow, ends only that conversation. In Python it arrived as an error, and the other conversations carried on. The lost one's memory can't be freed, about 5.7 KB in that experiment. Running out of stack or memory was not tried. "The C interface, as built" says how a caller sees a fault.

Blood can build a static library for Android since v0.0.29, which is what we were waiting for. We have not yet built ours or put it in an Android app.

Brainshard follows each Blood release. The version in use is written in the repo.

### The C interface, as built

The package `native/` is the core behind five C functions. It does conversations in text with functions, live talk, single calls and jobs, but no policy yet. Other languages can be built on it. [`native/brainshard.h`](../native/brainshard.h) documents each function. Build it from the root of the workspace, with the name that your system gives a shared library, and link your program to it:

```text
blood build native --emit cdylib --release -o libbrainshard.so
cc -I native app.c libbrainshard.so -Wl,-rpath,. -o app
```

The program does what a host does in Blood: it makes a conversation, gives it one input at a time, and reads the requests and events that the input led to. It owns the log, the network and the functions.

```c
uint64_t c = brainshard_new(run, model, model_len, false);
if (brainshard_step(c, input, input_len) == BRAINSHARD_OK) {  /* {"kind":"open"} */
    uint64_t len = brainshard_output(c, NULL, 0);
    uint8_t *out = malloc(len);
    brainshard_output(c, out, len);  /* [{"kind":"read","id":{"run":1,"n":1},"from":1}] */
}
brainshard_free(c);
```

**An empty model makes a single call** instead of a conversation: `brainshard_new(run, NULL, 0, false)`. The model comes with the call then. The same five functions serve both, but they take different inputs, as the tables say. An input that only the other kind takes is refused as one that can't be read.

**Inputs and outputs are JSON,** with the names and meanings that `Input`, `Request` and `Event` have in `core/lib.blood`, and `SingleInput` and `SingleEvent` in `core/single.blood`. An input with an unknown kind or field, also inside its `id`, is refused, and changes nothing. An `id` is `{"run":1,"n":1}`, and an answer repeats the one of its request.

| Input of both | Other fields |
|---|---|
| `open` | |
| `lines` | `id`, `lines`: the answer to `read` and `fetch`. Each line is a string, as it was saved |
| `saved` | `id` |
| `status` | `id`, `status`: the HTTP status of the reply, before its bytes |
| `end` | `id`: the reply is over |
| `time_is` | `id`, `seconds`: since 1970 |
| `time_up` | `id` |
| `failed` | `id`, `why`: the request could not be done. Any request can get this |

| Input of a conversation | Other fields |
|---|---|
| `start` | `instructions`, and `functions` if there are any: each has `name`, `description`, `schema` (a JSON object) and, if it is true, `safe_to_repeat` |
| `message` | `text` |
| `result` | `id`, `output`: what the function returned |
| `open_live` | `model`, `voice`, and `history` if a new connection is to be told what was said: `items` or `text` |
| `live` | `id` of the connection, `message`: what the service sent |
| `live_closed` | `id` of the connection, `code`, `reason`: it is over |
| `live_handle` | `id` of the connection, `handle`: with it, the service can take the session up again |
| `played` | `id` of the connection, `reply`, `ms`: how much was heard so far |
| `sound_stopped` | `id`, `ms`: how much was heard in all |
| `news` | `text` |
| `ask_reply`, `interrupt`, `stop_live` | |

| Input of a single call | Other fields |
|---|---|
| `make` | `call`: `name`, `model`, `text`, and if wanted `instructions`, `makes`, `jobs` and `estimate`, as in the log |
| `stored` | `id`, `media`: its `id`, `media_type` and `bytes` |
| `not_stored` | `id`, `why` |
| `check`, `cancel` | |
| `told` | `message`: what the service's webhook sent |
| `cost_known` | `figures`: `tokens`, with `input` and `output`, or `price`, with `billionths` and `currency` |

The bytes of a reply to `send`, `send_media` and `get` go through `brainshard_bytes` instead. They can be cut inside a character, and JSON can't hold half of one.

| Request | Other fields, after `id` | Answers |
|---|---|---|
| `read` | `from`: the first entry wanted, counted from 1 | `lines`, empty at the end of the log |
| `save` | `entry`, `line` | `saved` |
| `fetch` | `entries` | `lines`, in that order |
| `clock` | | `time_is` |
| `timer` | `seconds` | `time_up`. None comes without a policy |
| `ask_policy` | `question` | only `failed`, which is a no. None comes without a policy |
| `send` | `path`, `body` | `status`, bytes, `end` |
| `run` | `name`, `arguments` (a string that holds JSON) | `result` |
| `connect` | `model`, `first`: the first message to send | each message of the service as `live`, and `live_closed` at the end |
| `reconnect` | the same, and `handle`, which is empty if the service has none | the same |
| `send_live` | `on`: the id of the connection; `message` | none |
| `stop_sound` | `on`, `reply`: play no more of it | `sound_stopped` |
| `close_live` | `on` | none |
| `send_media` | `path`; `body`: `{"kind":"json","body":…}`, or a form with `fields` and the `media` to send as its file; `keep` | as for `send`, with `stored` for what was kept |
| `get` | `path`, `keep` | the same |

`keep` says what in a good reply the host stores and the core never sees: `{"kind":"nothing"}`, `{"kind":"body"}` for all of it, or `{"kind":"base64","field":…}` for the strings with that name in the JSON, which reach the core empty.

The sound in a live message does not reach the core either. The host plays it, and puts `{"audio_bytes":N}` in its place.

| Event of a conversation | Other fields |
|---|---|
| `needs_instructions` | |
| `opened` | `items`: each has `entry`, `bytes` and `kind`, which is `instructions`, `message`, `reply` or `function_result`; `functions` |
| `message_saved` | `entry` |
| `message_failed`, `start_failed`, `open_failed` | `why` |
| `text` | `text` |
| `turn_ended` | `turn`, `how` (`done`, `failed` or `unknown`), `why` |
| `function_refused` | `name`, `why` |
| `log_refused` | `entry`, `why` |
| `refused` | `why`: `busy`, `not_open`, `already_open`, `needs_instructions` or `no_live` |
| `usage` | `call`, `tokens` |
| `live_…` | `live`, and the fields of the core's event with that name: see `Event` in `core/lib.blood` |

| Event of a single call | Other fields |
|---|---|
| `needs_call` | |
| `made`, `opened` | `name`: the log took the call, or held it |
| `make_failed`, `open_failed` | `why` |
| `text` | `text` |
| `started` | `job`, `saved` |
| `waiting` | `progress`, `why`: nothing more happens until `check`, `told` or `cancel` |
| `ready` | `by`: when the service deletes the result |
| `given_up` | `saved`, `why` |
| `cancel_answered` | `how`, `why` |
| `ended` | `how` (`done`, `failed`, `cancelled`, `lost` or `unknown`), `why`, `text`, `media`, `saved` |
| `cost` | `cost`: its `basis` and `figures`; `saved` |
| `log_refused` | `entry`, `why` |
| `refused` | `why`, a name from `SingleRefusal` |

**Conversations share nothing.** Calls on one of them must not overlap, but each can come from another thread. Different ones can be used at the same time.

**A fault that Blood catches ends only its own conversation.** The call returns `BRAINSHARD_FAULT`, and `blood_last_trap_msg` says why. The core is out of its place while it takes a step, so a half-changed one is never used again: each later call on that conversation returns `BRAINSHARD_NO_CONVERSATION`. Freeing it still works, but the memory of the lost core itself stays taken. A new conversation, with a new run number, can open the same log and go on. Running out of stack or memory is not caught.

**Left out so far:** a policy, so nothing limits how many rounds of functions a turn takes, how long a live session lasts, or what a call may cost.

### How it looks to a developer

The Python package is built, and so is the page library, for conversations in text; the next two sections say what they do. The other languages are not. Names can change until the rebuild.

- **Each language follows its own habits** for names, errors, waiting and declaring functions. What happens, and what the log holds, is the same in all of them.
- **An agent gets its functions when it is made,** with its model, instructions and log. In Python: `Agent(model=..., instructions=..., functions=[find_order, refund], log=...)`. There is no way to add one to an agent that already exists, because the instructions and functions are saved together in one entry (see **Declaring, as built** under [Functions](#functions)).
- **In Python, a plain function can go in the list.** Its name, docstring and type hints give the name, description and schema. A decorator, `@brainshard.function(safe_to_repeat=True)`, is needed only to set options. It marks the function and ties it to no agent.
- **In Python and JavaScript, a turn that fails or ends as unknown raises,** with a separate error for each. An error raised inside a developer's function goes to the model as that call's result, and the library also shows it to the developer.

### The Python package, as built

`python/` is a package for conversations in text with functions, live talk, single calls and jobs, over the C interface. It uses only Python's standard library. A built wheel holds the native library, so whoever installs it needs neither Blood nor this repository. No wheel is published yet. Building one needs Blood, and pip fetches setuptools for it:

```text
python3 -m pip wheel --no-deps -w dist ./python
python3 -m pip install dist/brainshard-*.whl
```

```python
import brainshard

def find_order(number: int):
    """Finds an order by its number."""
    return {"number": number, "state": "sent"}

@brainshard.function(safe_to_repeat=True)
def opening_hours(day: str):
    """Says when the shop is open."""
    return "9 to 5"

with brainshard.Agent(model="...", instructions="Be brief.", functions=[find_order, opening_hours]) as agent:
    print(agent.ask("Where is order 7?"))
```

The key comes from `OPENAI_API_KEY`, or from `service=brainshard.OpenAI(api_key=...)`, which also takes another `url` and a `timeout`. `service` can be any function that takes a path and a JSON body, and returns the HTTP status and the pieces of the reply as bytes. `on_text` gets the text while it streams. `ask` returns what the model says after its last function call.

**The log** is a list, or anything with `append`, `len` and an index. `append` must return only when the line is safe, and raise only if the line is not in the log. Without `log=`, it is a new list that ends with the program. An agent made with a log that is not empty goes on from it, with the instructions that it holds, and must get functions with the same names. If the log stops in the middle of a turn, making the agent finishes that turn, and `agent.resumed` says how it ended.

**The schema** comes from the type hints: `str`, `int`, `float`, `bool`, `None`, `list`, `dict`, `Literal` and unions of them. `list` can name the type of its items; `dict` can only be plain or `dict[str, Any]`; `Literal` holds strings, integers, booleans and `None`. The core has no `anyOf`, so two kinds of union can't be told to the model exactly: a `Literal` with anything but `None` or another `Literal`, such as `Literal["id"] | str`, and two kinds of list, such as `list[int] | list[str]`. Those and any other hint raise `TypeError` when the agent is made, and so do `*args`, positional-only parameters, async functions and generators. A parameter without a hint can be anything, and one with a default is optional. `**kwargs` allows other arguments. A whole number reaches the function as an exact `int`, also when the model writes it as `7.0` or `7e0`; one that is written with a point or an exponent and has more than 4300 digits counts as an error of the function, which is not called. A result that is not a `str` is given to the model as JSON.

| What happens | What the developer sees |
|---|---|
| The turn failed | `TurnFailed`, a `TurnError`. `.text` is what the model had said, and `__cause__` is the log's or the service's own error, if there was one |
| The turn ended as unknown: the request may have reached the model | `TurnUnknown`, also a `TurnError`, with the same two |
| The message could not be saved | `NotSaved`. No turn began |
| The log could not be opened or begun | `OpenFailed` |
| A function raised | The turn goes on, and the model gets the error's type and message. `on_function_error(name, error)` is called. Without one, the error goes to the logger `brainshard` with its traceback |
| A fault in the core | `Fault`. This agent or call is closed, and the others go on |
| A single call ended, but not as done | `CallFailed`, `CallCancelled`, `CallLost` or `CallUnknown`, each a `CallError`. `.media` is what was stored all the same, and `.saved` says whether the log has the ending |
| A job is not over when the time given to `result` is | Python's `TimeoutError`. The job goes on, and `result` can be called again |
| A live session ended, and neither the app nor a limit ended it | The loop over its events raises `TalkError`, with `.how` and `.why` |

All but the function's own error and `TimeoutError` are kinds of `brainshard.Error`. A fault, an interrupt, or an error raised in `on_text` or `on_function_error` closes the agent. A new one with the same log goes on.

**A single call** is a `Call`, with a log of its own. `result` makes it and returns the text and the media, or raises:

```python
call = brainshard.Call(name="cat-1", model="...", text="A cat on a roof", makes="video", log=log, media=media)
with call:
    video, = call.result(timeout=600).media
print(video.id, video.media_type, call.cost)
```

`makes` is `"text"`, `"image"`, `"speech"`, `"transcript"` or `"video"`. `media` is where images, sounds and videos are stored: a dict, or anything that takes `media[id] = data` and gives it back. Setting must return only when the data is safe. Without `media=`, it is a dict that ends with the program. A `service` of the app gets a path and a body as for an agent. For media the body can also be a `brainshard.Form`, or `None` to get the path. `call.cost` is what is known of the cost, and `add_cost` takes the figure of a bill later. `cancel` can be called from another thread or in `on_text`, and takes hold when the next piece of the reply comes.

**A video is a job.** `result` looks at it every ten seconds, or as often as `every=` says. A program that does not want to wait calls `check`, which begins the call or looks once, or gives the text of the service's webhook to `told`. Made again with the same log after a restart, a `Call` goes on with the job that the log holds. If the program stopped before the service's answer was saved, the start is not sent again, and the call raises `CallUnknown`, unless `jobs=brainshard.JobRules(...)` says what the service promises that makes more possible. OpenAI promises none of it.

**Live talk** is a part of an agent, with the same log and functions. The app brings the WebSocket, such as one of the `websockets` package, and a player for the sound:

```python
with agent.talk(model="...", voice="...", connect=connect, player=player) as talk:
    for event in talk:
        if event.kind == "live_ready":
            start_microphone(talk.send_audio)
        elif event.kind == "live_person_said":
            print(event.text)
```

`connect(model)` returns an object with `send`, `recv` and `close`. The player has `play(reply, sound)`, and `stop(reply)`, which returns how many milliseconds were heard. The app reports what has been heard so far with `talk.played(reply, ms)`. Events have the names and fields of the core's. `ask_reply`, `news`, `interrupt` and `stop` work from any thread, and leaving the block ends the session too. It waits for functions that still run. With `history="items"` or `"text"`, a lost connection is made again, up to four times with growing pauses, and the service is told what was said before.

`send_audio` never waits for the network: a thread of the connection sends the sound. At most two seconds of it wait. While they do, new sound is dropped and `send_audio` returns `False`, so what the service hears is never far behind the person. What the core sends is never dropped.

**After a restart** a talk with `history` can go on. An agent made with its log has `can_resume_talk` set then, and `agent.resume_talk(connect=connect, player=player)` gives a `Talk` as above, with the model, voice and history of the log. Its first events tell what opening the log led to. The functions that it still has to run wait for it. An app that calls `ask` or `talk` instead ends the old session first, and one that only closes the agent leaves it in the log for the next.

**Limits so far.** A request is not sent again after an error, except the start of a job where the job rules make that safe. There is no policy, so nothing limits the rounds of functions, the time of a live session or the cost of a call. The package has no WebSocket of its own and passes on no handle with which a service takes a session up again. So a session in a log that has such a handle is ended when an agent is made, not taken up. In `ask` and in a single call everything runs on the thread that calls, and the functions of `ask` one after another. Live talk reads each connection, writes to it and runs each function on a thread of its own. Different agents and calls can run on different threads. There is no store on disk and no support for a proxy. The wheel fits systems like the one that built it. Only Linux on x86-64 with Python 3.14 was tried.

### The page library, as built

`web/brainshard.js` is a JavaScript module for conversations in text with functions. It loads `brainshard.wasm`, which has to lie beside it. That file is the package `native/`, unchanged, so it has the same five functions as the C interface. It imports nothing from the page. Nothing is published yet. Build it from the root of the repository:

```text
python3 web/build.py
```

This needs Blood, Python 3 and LLVM's `wasm-ld`, which Blood does not bring along. If it is not on the `PATH`, `BLOOD_WASM_LD` says where it is; a Rust toolchain has one.

```js
import { Agent } from "./brainshard.js";

const addItem = {
    name: "add_item",
    description: "Adds one item to the shopping list on the page.",
    schema: { type: "object", properties: { item: { type: "string" } }, required: ["item"] },
    run({ item }) { list.append(item); return "added"; },
};
const service = (path, body) => fetch("/model" + path, { method: "POST", body });

const agent = await Agent.open({ model: "...", instructions: "Be brief.", functions: [addItem], service });
console.log(await agent.ask("Add oat milk"));
agent.close();
```

**The service has no default.** It is a function that takes a path and a JSON body, and returns a `Response` or a promise of one. A page can't keep a key secret, so it should send the request to a server of the app's own, which adds the key.

**A function** is an object, because JavaScript has no type hints to take a schema from. `safeToRepeat: true` marks one that can run again after a restart. `run` can be async. A result that is not a string is given to the model as JSON.

**The log** is an array, or anything with `push(line)` and `slice(from, to)`, which can both be async. `push` must be done only when the line is safe, and throw only if the line is not in the log. Without `log`, it is a new array that ends with the page. An agent made with a log that is not empty goes on from it, as in Python, and `agent.resumed` says how an unfinished turn ended.

Errors are those of the Python package: `TurnFailed` and `TurnUnknown`, which are both a `TurnError` with `text` and `cause`, `NotSaved`, `OpenFailed` and `Fault`. An error that a function throws goes to the model and to `onFunctionError(name, error)`, or to the console without one. An error thrown in `onText` or `onFunctionError` closes the agent, and a new one with the same log goes on.

**Each conversation has an instance of its own.** The file is fetched and compiled once. An instance starts with 192 KiB of memory, 128 KiB of it stack. In WebAssembly a fault is an exception that ends the instance. The library catches it and gives the status that C gives, so `native/boundary/faults.txt` holds here too, and it lets the whole instance go, so no memory of a lost conversation stays taken. `free` lets the instance go too, also if the app keeps the `Conversation`. `memorySize` says how many bytes the instance takes, and is 0 once it is let go. `blood_last_trap_msg` is not exported, so `fault` holds the browser's words for it, which say less.

**`Conversation`** is the C interface with JavaScript's habits, for an app that wants to do the requests itself: `open`, `step`, `bytes`, `output`, `free` and `memorySize`. Run numbers have to stay under 2^53, because an `id` is read as JSON and JavaScript's numbers are exact no further. `Agent` picks a random one.

**The sample** in `samples/page` is outside the library and needed no change to the core. Its agent adds items to a list on the page. Serve the root of the repository with `python3 -m http.server --bind 127.0.0.1` and open `/samples/page/`. Its model is made up, and the page says so; `?service=URL&model=NAME` uses a real one through a server that adds the key. That was not tried.

**Limits so far.** Nothing is sent again after an error, a turn can't be stopped, and nothing limits the rounds of functions. Functions run one after another. The core runs on the page's own thread, not in a worker. There is no store in the browser's database and there are no types for TypeScript. Whole numbers above 2^53 in a function's arguments lose digits. Only Chrome on Linux was tried, not Safari.

## Proving it

Throwaway experiments came before the real core. Each one answered an open question, and the answer went into this document. Their code is never merged: the real core is written fresh, and the experiments are deleted once their recordings and useful tests have moved over. They are listed on [the map](https://github.com/brainshards/brainshard/issues/4).

### Build ahead, then rebuild to the right shape

We don't know yet which interfaces are right, which parts people will want on their own, or what will slow down builds. So the core is first built whole, at reasonable quality, and its architecture is chosen from what that teaches us.

**Strict from the first change,** because it has to survive the rebuild:

- The rules in "Rules the core must keep".
- The tests, which are written as "Tests" below says.
- Recorded conversations with real services, used as test data.

**Loose until the rebuild:**

- **Layout.** The core is one package, with folders. It is split only when something hurts.
- **Figures.** Speed, memory, library size, and the time to build and to run the tests are measured on every merge. They block nothing. The limits come later, from these numbers.
- **The interface and the log format.** Both may change in any pull request, and a log written by an older commit need not be readable. Nothing is promised to anyone outside.

Whatever gets in the way is added to [what-got-in-the-way.md](what-got-in-the-way.md) in the pull request that met it.

**We stop and choose the architecture** once the core does plain turns, functions, live talk, single calls and jobs, and runs in Python and in a web page. Gemini Live, games and the remaining services come after, so that they are written once, on the right shape. Three small sample programs, outside the library, show by then where the interface is awkward:

- a coding loop, without a screen, that fixes one failing test
- a web page where the agent uses one of the page's own functions
- a live conversation that clicks through one screen

The Python samples in `samples/` run the coding loop and live screen against made-up services without a key. Their instructions and checks are in `samples/README.md`.

They are samples, not products. If one of them needs a change to the core that serves only that program, the design is wrong. The rebuild can replace the core whole or piece by piece; the tests decide whether it kept its behaviour.

### Tests

Every line of test code has to pay for itself many times over.

- **Few harnesses, many cases.** A case is data: a row in a table, or a recording. It is not another copy of a test function. Adding one should add no code, or almost none, for the compiler.
- **There are three kinds of harness, split by what they drive,** and they share case files where they can:
  1. *The core,* in a made-up world with its own clock, network, store and crashes. Most cases live here.
  2. *Each service connector:* recorded messages in, their meaning out, and damaged messages. For OpenAI's Realtime API it is `core/realtime_tests.blood`. It cuts one recorded message of each type at every byte and puts wrong bytes at every place. The recordings are in `core/recordings`: a talk with an interruption and three refusals, a talk whose connection was lost and replaced, and one image, which `core/single_tests.blood` uses. Each connection of a talk is a case of its own, and its recorded end is given to the connector like its messages. They are unchanged, and only those that a test uses are there. Tests may read files for this; the core itself may not.
  3. *The finished library,* in C, in Python and in a web page: a few cases, to prove the wiring. All three are built. `python3 native/boundary/run.py` builds the library and a small C program that calls it through `brainshard.h`, and runs the cases in `native/boundary`, three times: on one thread, with each call on a thread of its own, and many times over with the conversations of a case at the same time, each on its own thread. The last fails if no two calls overlapped. It needs Linux, Python 3 and a C compiler. No input is known that makes the core have a fault, so `faults.txt` runs against a build of a copy of the source in which one message has one.

     `python3 python/tests/run.py` builds the wheel, installs it in a temporary directory and tests it there, with a made-up service and no key. It needs Blood and pip; `--no-build-isolation` makes it use the setuptools that is installed, without a download. The rows are not copies: `rows.py` reads cases that `drive/` saved in `core/saved_tests.blood` and conversations in `native/boundary/cases.txt`, and `ROWS` in `test_package.py` names the ones to run. `blood.py` works out cases of `core/single_tests.blood` and `core/live_tests.blood` from their source, and `CALLS`, `TALKS` and `RESTARTS` in `test_core.py` name those. They cover single calls, jobs, also after a restart, and live talk, also after a restart, each with the package's own threads. Each must lead to the same texts, endings and log, and to the same requests where its source lists them. The few other tests are about what only Python has: hints, exceptions, numbers, interrupts and the HTTP sender, over a made-up connection. No test opens a socket. A last one uses the faulty build: one agent has a fault while another is in its turn.

     `python3 web/tests/run.py` builds the page library and opens it in headless Chrome, with a made-up service and no key. It runs `cases.txt` and `faults.txt` with an instance for each conversation, and its `ROWS` names the cases to run through `Agent`, read by the same `rows.py`. It also gives the page library every reply of the first case in `cases.txt` cut at each byte and with wrong bytes at each place, and three damaged in other ways; none may cause a fault. It makes agents with the log of a turn cut at a few places, and checks what `resumed` says. Last, it uses the sample page as a person would. It needs Linux, Python 3, Chrome and what the build needs. `CHROME` can hold the path of Chrome. Where the system does not let Chrome have its sandbox, set `CHROME_FLAGS=--no-sandbox`; the page loads only files of this repository.

     CI runs these three commands and `python3 -m unittest discover -s samples -p test_samples.py` with the built wheel installed. Each runs in its own job alongside the core check.
- **The harness does the multiplying.** The core's harness runs each case straight through, then again from every start of its log, as if the program had been killed there, and checks the rules each time: nothing is sent before its `model_call` is saved, or twice for one; each request holds what the log up to it leads to; every turn ends once; no function starts before its `function_run` is saved, or twice unless it is safe to repeat; each call has one result; a log that the core wrote opens again; and late, repeated or older answers change nothing. What a restart should do follows from the last entry, so a case does not say it. A case with functions says what each one returns and in which order. After a restart a safe function may run again and results may come in another order, so those logs are compared without their `function_run` entries and numbers. A case about the policy says what the policy answers. It is restarted from every start of its log with each answer, for an app with and without a policy; the harness works out how the turn must end, and does not compare the rest of the log. It also checks that each question is saved before it is asked, that a model call or a function has its saved yes, that the question about a function call names the right earlier call, that the limits reach the service and the host, that each allowed call has its usage, and that each turn has its ending in the log before the next message. A new check in the harness covers every case already written.
- **Live sessions have their own harness for the core,** in `core/live_tests.blood`, because their connection stays open while other requests come and go. A case says what happens and lists what the host did, the events and the log. The harness checks that the opening and a yes are saved before the connection is asked for, and that nothing is sent on a closed one. It starts again from every start of each case's log, with the saves and answers after that failing in turn, and another session must then open and close. With functions, it also checks that none starts before its run is saved, that no call runs twice, and that each call in the log has exactly one result at the end, with one `live_handed` at most. The same result may still be sent more than once: the harness allows that only after the session was ready again on a new connection, and the explorations of recovery check that no reply has begun since it was last sent. Cases about going on after a lost connection cover it while nothing happens, during replies and while functions run, with failed saves, refusals and damaged messages. They too start again from every start of their logs. A table of logs says exactly what opening each of them does. The orders of playback, interruptions, function calls, news, saves, lost connections, restarts and crashes are explored too ("Model checking").
- **Single calls have their own harness for the core too,** in `core/single_tests.blood`, because their inputs and their log are their own. A case says what the policy and the service do, and what fails or comes in while which request waits. The harness checks that `single_sending` is the last entry when the request is sent, after a saved yes if there is a policy. It opens every start of each case's log again: the request may then be sent only if that start holds no `single_sending`, no ending and no "no", and the log must end with one ending and a cost. The damaged replies are those of the core's table. For media, each reply in JSON is also cut at every byte and gets wrong bytes at every place. One image case is a recorded request and reply. The other replies of the media services are written by hand, in the shape of OpenAI's published description. A case of a job also lists the answers to each look and each collecting, and what comes in while the job is waited for. A start of its log that holds the job's id must go on with that job and never send the start again. For a start that was lost, a case also lists what the clock says and what each further start gets. The harness checks that every start is the same, and that a further one follows a `single_restart` in a log without the job's id or a `single_cancel`. Answers to a lookup are damaged like the others: only a whole one that lists no job leads to another start. "Model checking" below says which orders of events and crashes are explored.
- **Tests of the core go only through its outer door:** inputs in, requests and events out. They never look inside. If the door changes, the harness is adapted and the cases stay as they are.
- **A harness grows when a case needs it.** It is not designed in full beforehand. Cases saved from a session driven by hand are rows of the same table, in `core/saved_tests.blood`.
- **The time to compile the tests is one of the figures measured on every merge.**

**Driving the core by hand.** A small command-line program puts the core in the same made-up world, so that an agent building it can try it. The agent sends a message, plays the model's reply, delays a save, kills the core and restarts it, and sees every request and the log. It reads its steps from a file or from standard input, and needs no key, network or socket. A session can be saved as a case. Runs against real services are separate, and have a spending limit.

The program is in `drive/`, a package of its own, because the core has no capabilities. From the root of the workspace:

```
blood run drive.main -- drive/turn.txt
blood run drive.main < drive/turn.txt
```

Each line is one step. A blank line, or one that starts with `#`, does nothing. A step can't hold a control character, a tab included; a line may end with CR LF. The program prints the step, then each request and event that it leads to.

| Step | What it does |
| --- | --- |
| `open` | opens the log |
| `start TEXT` | gives the instructions |
| `say TEXT` | sends a message |
| `reply TEXT` | the model says `TEXT` and finishes |
| `cut TEXT` | the model says `TEXT` and the reply ends unfinished |
| `error STATUS MESSAGE` | the model service answers with an error |
| `drop` | the connection is lost before an answer |
| `hold`, `answer` | requests wait, as a slow save does; then they are answered |
| `fail`, `fail N` | a request to the log fails: the next one, or the one after `N` that go well |
| `kill` | the core is lost and a new one takes its place, with the same log; `open` it again |
| `log` | prints the log |
| `save NAME` | adds the session so far to the core's cases |

A request to the model waits until a step gives its reply; a reply given early is kept for the next request. A bad step is reported with its line number and text, with each control character shown as `?`, changes nothing, and the program goes on. It then ends with exit code 1.

`save` writes the case into `core/saved_tests.blood`. It refuses a session that the harness cannot run as it happened: one with a `kill` (the harness already restarts every case from each entry of its log), with a step other than a reply while the model's reply is awaited, with a turn or a request still unfinished, with a log that does not hold the end of the last turn, or with a failure that has not happened, that reaches past the turn or step after it, or that hits the request to the model.

**Model checking.** For small cases, a program tries every order of events and every point to crash, on the real core, and the limits it used are written down. The rules about jobs needed no separate written model: a made-up service beside the real core was enough. The exploration tests have time limits with room for slower runs: when measured, each limit should be at least three times the test's elapsed time. Raising a time limit does not change the bounds on the exploration or its assertions.

Run `blood test core/core_tests.blood` for the bounded exploration and the other core cases. It starts with an opened, initialized log and one message whose first model reply calls two functions: one safe to repeat and one not. At each host boundary it tries the pending request and either running function in every available order; either function can succeed or fail. It tries at most one failed save and at most one crash, including after a save reaches the store but before its acknowledgement. After a crash it opens the same log with a new run number; after a failed save the host gives another message if needed to finish the log. The model response is delivered as one host action, reads and fetches succeed, and there are no further function rounds, jobs or live sessions. Live sessions have explorations of their own, below. A second exploration has a policy, and a first reply that calls no function. At each question the policy says yes with both limits, says no, or waits; it waits at most once in a run, and the yes or no then comes at once or after a crash. The time of each reply runs out or does not. The bounds on failed saves and crashes are the same. In every exploration, crashes inside a streamed response and multiple crashes or failed saves in one run are outside this bound. The harness checks rules 1, 2, 3, 4, 6 and 7, and reports the host choices on invariant failures. Existing cases also replay every start of their logs.

A third exploration has a policy and the two function calls. About each call the policy says yes, says no, or waits once and then says yes or no. That can come while a save is pending, while the other call waits or runs, or after a crash, which asks the question again under its number; after a crash the policy may wait once more. At each step the harness also gives a second answer to every question that the log has an answer to, and an answer to every open question of a turn that is over, and checks that nothing changes, that the log has the first answer, and that the turn can go on. A call with a no never runs, and its result says that it was refused.

To stay small, the third exploration leaves out what the other two cover, and some things that nothing explores:

- It has no choices before the reply with the calls is saved, nor once both calls have a result. There the policy says yes to the model call, with both limits, and there is no crash, failed save or timeout.
- Each function succeeds.
- Two schedules that lead to the same state are followed once. The state is what the host can see: the log, the pending request, the questions that are open or put off, the running functions, the replies left, whether a save failed or the core crashed, and the answers that the log does not hold yet, in the order they came. If the core kept something else that changes what it does, this exploration could miss it.
- A limit that comes with a yes to a function means nothing, so only the limits on model calls are checked.

In these three a time limit that runs out does so after the first piece of text and before the end of the reply. A time limit that runs out after the end is an answer to a request that is over: the harness gives it after every reply and checks that nothing changes.

Run `blood test core/live_tests.blood` for nine explorations of a live session. Three are about playback, two about functions, and four about going on after a lost connection or a restart. The first three start from a session that is ready, without a policy. The service begins a reply, gives its words and 6 seconds of sound in one spoken part, and finishes it with its usage, always in that order. In the second and third, a reply without sound begins after that and ends. In between, in every order:

- The store answers the save that is waiting.
- The host reports that 5 seconds were heard, or all 6. It answers a request to stop the sound with half a second more than it last reported, but no more than 6.
- At most three extra things happen in the first exploration, and at most two in the others, each at most once: a save fails; the program crashes; it crashes after a save reached the store but before the answer; the first reply ends without its usage; a person begins to talk; the app says `Interrupt`; the host can't say when the sound stopped; the connection is lost; a damaged message comes; the app gives news; the app stops the session before the service has said everything. The second leaves out news, and the third is for news and at most one other thing. They are apart so that each stays within its time limit.

Each run ends with the session closed and another one opened and closed. The harness checks that:

- each reply in the log was heard or interrupted once, and finished at most once;
- no more was heard than there is, and a reply was heard only after it was finished;
- usage is exact only if every reply had its report (not checked after a failed save), and is never zero when there was a reply;
- an event is told only after its entry is saved, unless a save failed;
- a request to stop the sound or to close the connection goes out at once, also while a save is waiting;
- news goes out at once, also while a save is waiting, with a request for a reply if none is under way. If one is, the request follows when it ends, unless the app said `Interrupt`. Without a crash or a failed save, the log has the news once;
- each session has one end, and the log opens again unchanged.

These three leave this out:

- The opening, the policy, its limits and the timer, `AskReply`, a refusal by the service, and what a person said. Cases cover these. Functions have the two explorations below.
- A second piece of news, and news with two more things in a session of two replies.
- Going on after a lost connection or a crash. No session in these three or in the two about functions has a handle or `history`, so there a lost connection ends it. The last four explorations are about that.
- Two replies with sound, a reply of several spoken parts, messages of the service in another order, and replies after the second.
- More than three things happening before the store has caught up.
- A second crash or a second failed save in one run. After a crash, one save can still fail.

Two schedules that lead to the same state are followed once, as in the third exploration. The state is the log, the pending save, what the host has done, and what happened since the core last had nothing to save.

Two more explore function calls, late results and news, one without a policy and one with. Both start from a session that is ready and has begun a reply. The service ends that reply with two calls, one to a function that is safe to repeat and one to a function that is not. It then begins a second reply and ends it, and the app stops the session. In between, in every order:

- The store answers the save that is waiting.
- Each function that runs returns, also after the session is over.
- The policy says yes or no to each call, also after the session ended, until the log has what follows from the end. A second, opposite answer comes right after each.
- Extra things happen, each at most once: a save fails; a function fails; the policy waits first; the app gives news; the app says `Interrupt`; the connection is lost; the app stops the session before the service has said everything.

At every one of these steps the program can also crash, and while a save waits it can crash after the save reached the store but before the answer. A crash is not counted as an extra thing, so it can follow each of them. Each exploration is made twice, with different bounds, to stay small:

| | Extra things in a run | Things that happen before the store has caught up |
| --- | --- | --- |
| Without a policy | 2 | 1 |
| | 1 | 2 |
| With a policy | 1 | 1 |
| | none | 2 |

At most one crash and one failed save come in a run. After a crash, one save can fail beyond these bounds. Each run ends with another session opened and closed, and with a late yes to each question still open. The harness checks that:

- each call in the log has exactly one result, runs at most once, and is handed over at most once;
- no function starts before its run is saved, or after a crash, and a call with a no never runs;
- each result says how the call ended, as the tables in "Live sessions, as built" have it, and holds the output of its own function, or the policy's reason for a no;
- a saved result is handed over as soon as its save is answered, and news goes out at once, also while a save is waiting;
- a reply is asked for after a result or news, unless one is under way or the app said `Interrupt`;
- stopping closes the connection at once, and a save under way goes on;
- the second answer to a question changes nothing;
- the log has each hand-over and the news once, if there was no crash and no failed save;
- each session has one end, and the log opens again unchanged.

They leave this out:

- More than these bounds: for example news, `Interrupt` and a lost connection in one run; with a policy, two extra things in one run, such as news and then a function that fails, or an extra thing while something else waits for the store.
- Crashes before the first reply, which the harness makes from the start of every case's log.
- Sound and playback, damaged messages, and usage that is missing. The first three explorations have these, without functions.
- A call that fails its check, more than two calls, calls in more than one reply, a second piece of news, and `AskReply`. Cases cover the check, and calls in several replies.
- A policy that waits twice, and its limits.
- A second crash or a second failed save in one run.

They too follow each state once. Here the state is the log, the pending save, the open connection, the running functions, the open questions, which extra things happened, how many results were handed over, whether a reply is owed or asked for, and what happened since the core last had nothing to save. After the connection is closed, only the number of extra things counts, with whether a save failed and why the session ended. After a crash only the log and the pending save count, with whether a save failed and which functions returned before it, because a new core knows nothing else. A crash at the same log, after the same extra things and returns, is made once. If the core kept something else, these explorations could miss it.

The last four explore lost connections and restarts. They start from a session that is ready and has begun a reply, without a policy. In two of them it has a handle. In the other two it has none, so the service starts empty each time, and is told the history as items in one and as text in the other. The service ends that reply with one call, to a function that is not run again after a crash. On each new connection it says that the session is ready, and it begins and ends a reply whenever it is asked for one. In between, in every order:

- The store answers the request that is waiting, and the function returns.
- Extra things happen: a save fails; the app gives news; the connection is lost, at most twice, also before the session is ready on it; the host gives up on a new connection; the service begins a reply by itself; the app stops the session. Each but the lost connection comes at most once.

The program can also crash once, at every one of these steps, when nothing is left to do, and after a save reached the store but before the answer. The log is then opened again, and the same goes on. As above, a crash is not an extra thing, and one save can still fail after it. The bounds are:

| | Extra things in a run | Things that happen before the store has caught up |
| --- | --- | --- |
| More goes wrong | 3 | 1 |
| A slower store | 2 | 2 |
| The service starts empty, for each form | 2 | 2 |

With a bound of 1, only an answer, a failed save or a crash can come while a request waits. So only the bounds of 2 explore a connection that is lost during a save, such as the one of `live_ready`.

If the session is still open once nothing is left to do, the app stops it. Each run ends with another session opened and closed. The harness checks that:

- the session goes on, unless a save failed, the host gave up or the app stopped it;
- `live_resuming` is saved before a connection is asked for again, and there are never two connections;
- news and results are sent only to a session that is ready, and not again on the same connection, or after a later reply that the log has;
- when a reply is asked for, the service has all the news and results in the log, or has answered them, and no reply is under way or asked for;
- at the end a reply has begun after each piece of news and each result;
- the call runs at most once, also over the crash, and has exactly one result, which says how it ended. A run that the crash cut off is `unknown`, and a call that had not started can start after it;
- an answer to a request that the core has moved on from changes nothing;
- each session has one end, and the log opens again unchanged.

For a service that starts empty it also checks that:

- each piece of news, call and result reaches it at most once on a connection, as history or sent again, and no result before its call;
- news and a result are told as history only if a reply has begun since they were sent;
- when a reply is asked for, and at the end, it knows all news, calls and results in the log.

They leave this out:

- More than these bounds, and a second crash or a second failed save in one run, apart from the one after a crash.
- A crash before the handle is saved, a handle that changes, one that an empty service gives, and a session with neither a handle nor `history`. Cases cover these.
- A history that needs more than one page. Cases cover this, with a loss and a crash between pages. An empty service with three extra things in a run is not explored.
- A policy, its limits and the clock, news that needs more than one page, `Interrupt`, `AskReply`, refusals and damaged messages. Cases cover these.
- Sound and playback, so also what was heard of a reply that was cut off. Cases cover this.
- More than one call, a function that fails, and a second piece of news.

They follow each state once. The state is the log, the pending request, whether the connection is open and ready, the reply that the service has begun or was asked for, what it got, what it was told and what it answered, whether the function runs or has returned, which extra things happened, whether a save failed, where the log ended at the crash, and what happened since the core last had nothing to save. A crash at the same log, after the same extra things, return and answers, is made once.

Run `blood test core/single_tests.blood` for single calls. Two explorations, one without a policy and one with it, each follow a call that makes text, one that makes an image and one that makes speech, from an empty log. The host sends as soon as it is asked to. In between, in every order:

- The store answers the request that is waiting, or fails at it.
- The policy says yes, with limits, or no, or it waits and then decides.
- The reply comes piece by piece. For text these are the status, the words, and the last message with the usage. For an image they are the status, what the host stored, the rest of the body with the usage, and the end. Speech is over once it is stored.
- The reply ends early: the connection is lost, the service refuses, the host can't store the media, the policy's time runs out, or the host can't keep that time.
- The app cancels, also while a save or the policy is waited for.
- The host gives a price, and later another, as soon as the log says that the request was sent.
- After a failure to open the log or to save the call, the app tries again.

Jobs have four explorations of their own, below.

The program can also crash at every one of these steps: between two pieces of a reply, after the ending, and after a save reached the store but before the answer. The log is then opened again, and the same goes on. The bounds, for one whole run with its restarts, are:

| | Failures of the store or the policy | Crashes | Waits of the policy, cancels and prices, of each |
| --- | --- | --- | --- |
| Without a policy | 2 | 2 | 2 (no waits) |
| With a policy | 2 | 2 | 1 |

The harness checks that:

- the request is sent at most once over all restarts, only when `single_sending` is the last entry in the log, with a policy only after a saved yes, and with its limits;
- the ending says what happened to the call, with what the host stored. It is `unknown` if the log has `single_sending` and no ending when it is opened;
- an ending or a cost is told as saved only if the log has it, and as unsaved only when a save has just failed;
- a call that was sent never costs `nothing`, and each cost that is saved has exactly the newest figures that the host gave, and older ones that were saved, also over a crash. The harness works these out itself and does not read them from the log;
- no save or other request waits while a reply is open: figures that come during it are saved after the ending. So a reply never overlaps with the save of a cost, and there is no such order to explore;
- a cancel, a price, a second call or a second opening is refused exactly when it can't be used, and then changes nothing. The same holds for an answer to a request that the core has moved on from;
- a run never stops before the call has an ending, which was told;
- the log then opens again, twice, with what it had unchanged, one ending, and nothing sent for a second time.

Each exploration also has a list of the endings, with the basis of the cost, that it must reach, so it can't pass by exploring too little.

They leave this out:

- More than these bounds.
- A save that fails although the entry reached the store, or that reaches it only after the restart.
- Messages that are cut elsewhere, or damaged. Cases cover these.
- Transcripts, estimates, a yes without limits, a limit on tokens for media, other errors of the service, and a log of more than one page. Cases cover these.
- An app that changes the call or the policy between two starts.
- Whether the host really closes the connection when it is told to, and what a real service does or charges.

A cancel is not in the log until its ending is. If the program crashes before that, the call goes on when the log is opened again, unless `single_sending` was saved. The explorations allow this.

They follow each state once. The state is the log, the pending request, whether the reply is open and which pieces came, what has decided the ending, whether the app cancelled, the last ending and cost that were told, the last price, how often the request was sent, and how often each thing in the table happened. If the core kept something else, these explorations could miss it.

**Jobs.** The same command runs four explorations of a video, one for each set of promises that a service can make: none; it can be looked up by name; it can be looked up and a used name is refused; and the same key is the same job for 600 seconds. The last three services can also cancel. Each starts from a log that holds the intent and nothing after it. The made-up service outlives every crash, and keeps how many jobs it made and was paid for, which starts are still on their way, and what became of the job. In every order:

- The store answers, or fails at a save.
- The service answers the start, the lookup, the look, the cancel or the collecting, and says what is true by then. The job still runs, is made, has failed or was stopped after a cancel.
- The connection is lost. A lost start, or one that was open at a crash, can still reach the service at any later moment, or never does.
- The service refuses a start, a cancel or the collecting, no longer has the job or its result, or the host can't store the video.
- The clock fails or goes back. For the service with a key, so much time passes, at any moment and once, that the key is no longer valid. That can also be while a start is on its way, and the service counts from when the start arrived that made the job.
- The app gives the job up, looks at it when nothing waits for that, or passes on a message of the webhook, also before the reply to the start.
- The program crashes, also after a save reached the store but before the answer.

The bounds, for one whole run with its restarts, are:

| In one run | At most |
| --- | --- |
| Failures, refusals and lost connections | 2 |
| Crashes | 2 |
| Cancels | 1 |
| Looks that find the job still running | 1 |
| Checks that nothing waits for, and messages of the webhook, together | 1 |
| All of these together | 3 |

So a crash is tried at every point of each run with at most two other such things. Late starts and the time that passes don't count.

The harness checks rule 5, that no job is paid for twice when that can be avoided:

- the service never makes a second job, in whatever order the starts arrive. The one exception is the gap of a key: a start that was sent less than 600 seconds after the first, and arrived when the key had run out. The exploration must come to that, so it can't be overlooked;
- a start is sent only if the last entry in the log is a `single_sending` or a `single_restart` that no other start has used, and every start is the same;
- a further start is sent only if a lookup found nothing and a used name is refused, or if the clock has just said that the key is valid, has not gone back, and no earlier run had started the job again. It is never sent once the id is known or the app gave the job up;
- the job is looked at only when its id is saved, looked up only while its id is not known, and collected only when `single_ready` is saved with the time until which the result is kept;
- the service is asked to cancel only when that is saved, if it can cancel at all, and not once the job is known to be made or a cancel was answered;
- the ending is what the service said. It is `unknown` only if the id is not known and no safe way was left to find the job or to start it again;
- what is told as saved is in the log, and a job that was sent never costs `nothing`;
- a run never stops before the call has an ending, unless it waits for the host to look;
- once every late start has arrived, the log opens again, twice, with what it had unchanged, one ending and its cost, and a job that has ended is not started again.

Each exploration has a list of the endings that it must reach, with and without a further start and a cancel, and a least number of runs to the end.

They leave this out:

- More than these bounds.
- What comes before `single_sending`: a policy, and failures to read the log or to save the call. The explorations above cover that for other calls.
- Prices and estimates; 408, 429 and 500 and above; messages that are cut or damaged, also a start that is cut after its id; lookups with an answer that can't be used; and the last second of a key. Cases cover these.
- A save that fails although the entry reached the store, or that reaches it only after the restart.
- A time that is less than the key's but more than nothing between two starts, and a result whose time has run out unless the service says so.
- An app that changes the call or the service's promises between two starts.
- A service that breaks its promises. It can then be paid twice, and the core can't prevent that.
- The margin that an app leaves for a start on its way, and what tells two jobs apart. After the gap above, both have the same id and the same end here.

They follow each state once. The state is the log, what the service keeps, how often each thing in the table happened, and all that the core was given since it last opened the log. Here the core can't keep anything else, so no state is taken for another. A late start and the time that passes are not given to the core, and count only as what the service and the clock then hold.

### CI

- **Every pull request** runs everything that can block a merge, with fixed random seeds. The same checks run on `main`, so nothing that blocks is first seen after a merge. The core check and the C, Python, web and sample test jobs run in parallel on Linux; the web job uses headless Chrome, and the sample job builds and installs the wheel. Actions are pinned, downloaded tools are hash-checked, and jobs have time limits. The aim is under 5 minutes, including on a slow runner. If it gets slower, the tests are made faster before any are skipped. Blood tests run in release mode, with assertions still active; no test, bound, minimum, crash point or assertion is reduced to save time.
- **Every night,** once there is something to run: new random seeds, deeper model checking and more damaged messages. What fails becomes a case.

Five more programs test that the kit fits into any host. They are listed in [around-the-core.md](around-the-core.md).

## Open

- **Whether a "no" in the middle of a live session can do more** than refuse one function, or close the session when a limit is reached. Both of those worked in an experiment: a refused function gives the model a result that says so, and the talk goes on.
- **World models.** They should fit the live kind, but nobody has tried one here.
- **What each Blood release costs to follow.**

What is open around the core is listed in [around-the-core.md](around-the-core.md).
