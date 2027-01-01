# How model services run long jobs, and how image, speech and video calls differ from text

Every linked page was read on **2027-01-01**. "No key documented" means I found none in the pages or schema I read; it does not prove the server ignores one.

## Summary

1. Video is normally a job: start it, get an id, poll or take a webhook, then download. Google's Omni model also offers video as one blocking call.
2. None of the five live video services I checked in detail (Runway, fal, Replicate, Luma, Gemini) documents "same key, same job". Rule 5 will usually end at "outcome unknown".
3. Two patterns do help: Amazon Bedrock's `clientRequestToken`, and ids chosen by the caller (Kling, Amazon Transcribe). With caller-chosen ids you look the job up rather than resend.
4. Some official clients resend a start request by themselves, below the core's sight.
5. Cancelling is a request, not a fact. It may be refused, lose a race, still cost money, or not exist.
6. Failed is not always free. Runway keeps the charge for `SAFETY.INPUT.*`.
7. Results disappear after anything from 1 hour to 55 days, and download links often expire before the job record.
8. Speech to text can also take minutes and run as a job, sometimes with no documented way to poll.
9. Images, speech and transcripts can arrive in pieces, but the pieces differ by kind.
10. OpenAI's Videos API and Veo in the Gemini API have both shut down. Do not model the experiment on them.

## What is live

- OpenAI shut down the Videos API and Sora 2 on 2026-09-24, with [no one-to-one replacement](https://developers.openai.com/api/docs/deprecations.md).
- Veo 3.1 Preview left the Gemini API on 2026-10-22. Google points to [Gemini Omni Flash, or Veo on its enterprise platform](https://ai.google.dev/gemini-api/docs/video.md.txt).
- Amazon Nova Reel reached [end of life on 2026-09-30](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-reel.html). The Bedrock job API is still documented. Whether another video model on it is still active is not confirmed; its model lifecycle page or a test account would settle it.

## Video jobs

### Start, check, cancel, collect

| Service | Start | Check | Cancel | Result kept |
|---|---|---|---|---|
| **Runway** | POST returns a task `id` | [`GET /v1/tasks/{id}`](https://docs.dev.runwayml.com/api.md), at most every 5 s. `PENDING`, `THROTTLED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED` | [`DELETE /v1/tasks/{id}`](https://docs.dev.runwayml.com/api.md). On a finished task, the same call deletes it | Links last [24–48 h; fetching the task gives fresh ones](https://docs.dev.runwayml.com/api.md). Task lifetime not confirmed |
| **fal** | [POST to `queue.fal.run`](https://docs.fal.ai/model-apis/model-endpoints/queue.md) returns `request_id` and status, result and cancel URLs | Poll, status stream or webhook. [`IN_QUEUE`, `IN_PROGRESS`, `COMPLETED`](https://docs.fal.ai/model-apis/model-endpoints/queue.md) | [`PUT …/cancel`](https://docs.fal.ai/model-apis/model-endpoints/queue.md): 200 removed, 202 `CANCELLATION_REQUESTED`, 400 `ALREADY_COMPLETED` | [Payloads 90 days; media lifetime is configurable](https://fal.ai/docs/documentation/model-apis/media-expiration.md) |
| **Replicate** | [POST returns an id; `Prefer: wait` holds the call open, 60 s by default](https://replicate.com/docs/topics/predictions/create-a-prediction.md) | Poll or webhook. [`starting`, `processing`, `succeeded`, `failed`, `canceled`, `aborted`](https://replicate.com/docs/topics/predictions/lifecycle.md) | [`POST …/cancel`](https://api.replicate.com/openapi.json), or a deadline set at the start | [Inputs, outputs and logs removed after 1 hour](https://replicate.com/docs/topics/predictions/data-retention.md) |
| **Luma** | [`POST /v1/generations`](https://docs.agents.lumalabs.ai/guides/faq/) returns 201 and `state: "queued"` | [Poll until `completed` or `failed`](https://docs.agents.lumalabs.ai/guides/faq/) | [No cancel endpoint; one-hour limit on an active job](https://docs.agents.lumalabs.ai/guides/faq/) | [Links last 1 hour; each GET makes a new one](https://docs.agents.lumalabs.ai/guides/faq/) |
| **Gemini Interactions API** | [`background: true`](https://ai.google.dev/gemini-api/docs/background-execution.md.txt) returns an id at once | [Poll, or stream and resume with `last_event_id`](https://ai.google.dev/gemini-api/docs/background-execution.md.txt) | [`POST …/{id}/cancel`](https://ai.google.dev/gemini-api/docs/background-execution.md.txt); status may lag | [55 days paid, 1 day free](https://ai.google.dev/gemini-api/docs/background-execution.md.txt) |

Points that change the design:

- **fal's `COMPLETED` can mean failed.** Failure shows only as an [`error` or `error_type` field](https://docs.fal.ai/model-apis/model-endpoints/queue.md) on a `COMPLETED` status.
- **A successful start can hide a rate limit.** A Gemini background create can return 200 `in_progress`, then become [`failed` with `RESOURCE_EXHAUSTED`](https://ai.google.dev/gemini-api/docs/background-execution.md.txt).
- **Omni background support depends on the page.** The Gemini background page does not name Omni among its examples. Google's enterprise page does offer [`background: true` for video](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/generate-videos-from-text.md), with retention of up to 7 days. A test call would settle the Gemini API case.
- **Kling** uses `submitted`, `processing`, `succeeded` and `failed`, and [keeps results for 30 days](https://kling.ai/document-api/api/video/4-0/text-to-video.md). I found no cancel call on that page.

### Does the same key give the same job?

| Service | What is documented | After a crash before the id was saved |
|---|---|---|
| Runway | No key in the [API reference](https://docs.dev.runwayml.com/api.md) | Unknown |
| fal | No key among the [submit headers](https://fal.ai/docs/api-reference/inference-api/queue/submit.md) | Unknown |
| Replicate | No key in the [schema](https://api.replicate.com/openapi.json) | Unknown, but [recent predictions can be listed](https://api.replicate.com/openapi.json) with their inputs |
| Luma | No key in the [create reference](https://docs.agents.lumalabs.ai/api/resources/generations/methods/create/index.md) | Unknown. One 500 means "start not confirmed", with the instruction [do not resubmit](https://docs.agents.lumalabs.ai/guides/error-handling/) |
| Gemini | No key in the [Interactions reference](https://ai.google.dev/api/interactions-api.md.txt) | Unknown |
| Kling | [`external_task_id`](https://kling.ai/document-api/api/video/4-0/text-to-video.md), unique per account and usable in queries | **Look it up** with `GET /tasks?external_task_ids=…` |
| Bedrock async | [`clientRequestToken`](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_StartAsyncInvoke.html), "to ensure that requests are not duplicated" | **Resend with the same token**. How long a token is remembered is not confirmed |
| Amazon Transcribe | [Caller-chosen job name](https://docs.aws.amazon.com/transcribe/latest/APIReference/API_StartTranscriptionJob.html); reuse gives `ConflictException` | **Look it up** by name |

What Kling returns when an `external_task_id` is reused is not confirmed. One repeated call on a test account would settle it.

Keys can also expire. OpenAI documents `Idempotency-Key` on two agent endpoints only, with a [24-hour window](https://raw.githubusercontent.com/openai/openai-openapi/master/openapi.yaml). After that, the same key may create a new environment. I found no such key on its image, speech or transcription calls.

**Official clients may resend for you:**

- Runway's Node client [retries twice by default](https://raw.githubusercontent.com/runwayml/sdk-node/main/src/client.ts), including after timeouts and 5xx errors. It has a slot for an idempotency header but never sets one.
- fal's Python client [retries the submit POST](https://raw.githubusercontent.com/fal-ai/fal/main/projects/fal_client/src/fal_client/client.py) after most timeouts and connection errors, and may [try a backup domain](https://fal.ai/docs/documentation/model-apis/inference/reliability.md).
- Replicate's JavaScript client is safer: it [retries non-GET calls only on 429](https://raw.githubusercontent.com/replicate/replicate-javascript/main/lib/util.js).

My inference is that a timeout in the first two can start two paid jobs while the host sees one.

### What is charged

| Service | Failed | Cancelled |
|---|---|---|
| Runway | Refunded, [except `SAFETY.INPUT.*`](https://docs.dev.runwayml.com/errors/task-failures/) | [No refund if the server sees `RUNNING`](https://docs.dev.runwayml.com/api.md). Neither a refund nor a successful cancel guarantees that generation stops |
| fal | [5xx never billed](https://fal.ai/docs/documentation/model-apis/pricing.md); [422 may be, if a runner did work](https://fal.ai/docs/documentation/model-apis/faq.md) | Queued jobs never run. Charge for a running job not confirmed |
| Replicate | [Not charged on public models](https://replicate.com/docs/topics/billing.md); private models and deployments are | [Time used is charged; official models may charge](https://replicate.com/docs/topics/billing.md). [`aborted` before starting is free](https://replicate.com/docs/topics/predictions/lifecycle.md) |
| Luma | [Refunded for three named codes; `budget_exhausted` may be partly charged](https://docs.agents.lumalabs.ai/guides/pricing/) | Cannot cancel |
| Gemini | [4xx and 5xx not billed; a `SAFETY` finish bills input](https://ai.google.dev/gemini-api/docs/billing.md.txt) | [A stream cancelled after its first chunk may be billed](https://ai.google.dev/gemini-api/docs/billing.md.txt). Background cancel not confirmed |
| Kling | Not confirmed in the pages I read | No cancel found |

The final cost can arrive after the result. Luma's `usage.credits_charged` can [stay `null` after the job finishes](https://docs.agents.lumalabs.ai/guides/faq/). Runway's task carries both [`estimatedCost` and `cost`](https://docs.dev.runwayml.com/api.md).

### Large files

**In**

- Runway: [200 MB per upload; the `runway://` address lasts 24 hours](https://docs.dev.runwayml.com/assets/uploads.md).
- Gemini: [2 GB per file, deleted after 48 hours](https://ai.google.dev/gemini-api/docs/files.md.txt).
- Luma: inline for small files, or a three-step presigned upload [up to 5 GiB](https://docs.agents.lumalabs.ai/guides/files/).
- fal: the client [uploads large files in 10 MB parts](https://fal.ai/docs/documentation/model-apis/fal-cdn.md).
- Replicate: [100 MB through the client library](https://replicate.com/docs/topics/predictions/input-files.md).

**Out**

- Usually a link, not bytes. fal's links are [publicly accessible](https://docs.fal.ai/model-apis/model-endpoints/queue.md) by default, so they should be treated as secrets in logs.
- Gemini returns base64 by default. Above 4 MB it says to ask for [`delivery: "uri"`](https://ai.google.dev/gemini-api/docs/omni.md.txt), then wait until the file is `ACTIVE`. That is a second wait after the job ends.
- A later GET of that interaction [returns inline base64 even if a link was requested](https://ai.google.dev/gemini-api/docs/omni.md.txt). A restart can therefore receive a different shape from the first reply.
- Bedrock writes to the [caller's own storage bucket](https://docs.aws.amazon.com/nova/latest/userguide/video-gen-access.html).

**In pieces:** I found no service that documents sending a finished clip in playable parts. Google's enterprise page streams the model's thoughts, then the video in [one `step.delta` event](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/generate-videos-from-text.md). Runway gives a [`progress` number from 0 to 1](https://docs.dev.runwayml.com/api.md).

## Images

- **OpenAI:** one call, up to [2 minutes for complex prompts](https://developers.openai.com/api/docs/guides/image-generation.md).
- **Pieces:** `partial_images` asks for 0–3 previews, and [fewer may arrive](https://developers.openai.com/api/docs/guides/image-generation.md). In the Responses API the event is `response.image_generation_call.partial_image`, with `partial_image_index` and `partial_image_b64`. Each preview is a picture, not a fragment to join.
- **Cost:** each partial adds [100 image output tokens](https://developers.openai.com/api/docs/guides/image-generation.md).
- **As jobs:** Luma uses the [same job endpoint for images and video](https://docs.agents.lumalabs.ai/guides/faq/). Whether something is a job depends on the service, not the kind of output.

## Speech to text

| Service | Shape | Limits and retention |
|---|---|---|
| OpenAI | One call. Can stream [`transcript.text.delta`, then `transcript.text.done`](https://developers.openai.com/api/docs/guides/speech-to-text.md) | [25 MB per file](https://developers.openai.com/api/docs/guides/speech-to-text.md) |
| ElevenLabs | One call, or [`webhook: true`](https://elevenlabs.io/docs/api-reference/speech-to-text/convert.md) for a job. The reply has a `request_id` and sometimes a `transcription_id`, which allows a [later fetch](https://elevenlabs.io/docs/api-reference/speech-to-text/get.md) | [Under 5 GB](https://elevenlabs.io/docs/api-reference/speech-to-text/convert.md) |
| Deepgram | One call, or [`callback=URL`](https://developers.deepgram.com/docs/callback.md), which returns a `request_id` at once | [2 GB; a 504 after 10 minutes, or 20 for Whisper](https://developers.deepgram.com/docs/pre-recorded-audio.md) |
| AssemblyAI | Job: upload, submit, then poll or webhook | [2.2 GB upload, 10 hours of audio](https://www.assemblyai.com/docs/errors.md); moving to [30-day retention](https://www.assemblyai.com/docs/data-retention-and-model-training.md) |

- ElevenLabs webhooks are [delivered once by default](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/batch/webhooks.md), and transcripts are not stored when `enable_logging` is `false`.
- Deepgram's callback page describes [up to 10 delivery retries](https://developers.deepgram.com/docs/callback.md) but no way to poll for the result. Whether one exists elsewhere is not confirmed.
- AssemblyAI [does not charge for failed transcripts](https://www.assemblyai.com/docs/billing-and-pricing.md). It also suggests [listing transcripts](https://www.assemblyai.com/docs/data-retention-and-model-training.md) if you did not store the id.

## Text to speech

- **Usually one call with raw audio back.** ElevenLabs sends [audio bytes by chunked transfer](https://elevenlabs.io/docs/api-reference/streaming.md), not JSON events.
- **Streaming can change the format.** Gemini returns a complete WAV normally, but [headerless 16-bit audio when streaming](https://ai.google.dev/gemini-api/docs/speech-generation.md.txt).
- **OpenAI is moving this to a live session.** The `tts-1` and `gpt-4o-mini-tts` models [shut down on 2027-01-06](https://raw.githubusercontent.com/openai/openai-openapi/master/openapi.yaml), five days after this reading. The replacement uses the Realtime API: collect [`response.output_audio.delta`, then check `response.done`](https://developers.openai.com/api/docs/guides/text-to-speech.md).
- **Input is short.** OpenAI's Speech API takes [4,096 characters](https://raw.githubusercontent.com/openai/openai-openapi/master/openapi.yaml), so long text needs several calls.
- **An error can still cost money.** AssemblyAI bills [some streaming speech requests that end in an error](https://www.assemblyai.com/docs/billing-and-pricing.md).

## Where the design does not match

### The one-call section

1. **"A model that takes minutes" is the wrong test.** The same model can be a blocking call or a job, and images and transcripts can be jobs too. The adapter should declare the mode per call.
2. **"One request" is often several.** Upload, finalise, start, poll, wait for the file and download can all be separate, and each can fail alone.
3. **"Checks on it later" assumes polling works.** Some jobs are documented only as a push to a URL. The host needs an input for "a result arrived", and must accept repeats: OpenAI and Gemini both tell receivers to [remove duplicates by `webhook-id`](https://developers.openai.com/api/docs/guides/webhooks.md).
4. **There is no deadline for collecting.** With Replicate, a host asleep for over an hour loses paid output. The core needs a "collect by" time and a separate "result expired" outcome.
5. **Finished is not collected.** Links expire before jobs do, so save the job id, not only the link, and refetch the link when needed.
6. **Cancel needs more than one outcome:** confirmed, requested, too late, and not supported.
7. **Pieces are not all text.** The core needs to tell apart text to append, audio bytes to append, a preview that replaces the last one, and progress only.
8. **One-shot speech may need a session.** OpenAI's replacement path is a socket, not a request and reply.

### Rule 5

1. **The "same key" branch will rarely run.** Of the services checked, only Bedrock documents it for starting a model job.
2. **A third branch is missing: look it up.** For Kling and Transcribe, a caller-chosen id saved with the intent lets the core ask whether the job exists. This costs nothing and should come before any resend.
3. **Listing is a weaker fallback.** Replicate and AssemblyAI can list recent jobs, but matching by input and time is a guess. Report it to the host; do not act on it automatically.
4. **Keys need an expiry.** After a provider's window closes, a resend can start a new job. Save when the key was first used.
5. **The rule must cover the transport.** Automatic client retries on a start request have to be off unless the provider honours a key.
6. **Unknown outcomes also happen without a restart.** A timeout or Luma's "start not confirmed" 500 leaves the same doubt in a running process.
7. **"Paid" is not the same as "succeeded".** Record cost as known, estimated or unknown, and allow it to arrive late.
8. **One-shot calls have the same gap.** I found no same-key promise for OpenAI image, speech or transcription calls, so a lost reply there is also unknown.

Suggested wording:

> Save the intent, and any id we choose, before starting. If the provider's id was never saved: look the job up by our id if the provider allows it; otherwise resend only if the provider treats the same key as the same job and the key is still valid; otherwise the outcome is unknown. Never let the transport resend a start by itself.

## What the throwaway experiment should imitate

Use a fake provider with these switches:

- **Start:** the reply is lost after the job was created. Run it with no key, a key that expires, and a caller-chosen id that can be looked up.
- **Check:** `COMPLETED` carrying an error; a late rate-limit failure; the same webhook twice; a push-only job.
- **Cancel:** accepted but the job still finishes and is charged; too late; unsupported.
- **Collect:** link expired but job alive; job gone; file not ready yet; a different shape on refetch.
- **Cost:** missing at completion, arriving later; charged on failure.
- **Pieces:** text deltas, raw audio, replacing previews, and progress only.

Runway, fal and Kling together cover most of these behaviours.

## Still not confirmed

| Question | What would settle it |
|---|---|
| Do Runway, fal, Replicate, Luma or Gemini honour an undocumented key? | Two identical starts on a test account, or a support answer |
| How long Bedrock remembers a `clientRequestToken` | AWS support, or a timed test |
| Charge for a cancelled Gemini background job or running fal job | One cancelled job, then the usage report |
| Kling's charge for failed jobs | Its deduction-detail API after a forced failure |
| Veo's charge for blocked or failed jobs on Google's enterprise platform | Google billing support, or a blocked test job |

I made no paid or signed-in calls, so everything here is documented behaviour, not observed behaviour.


---
*Written by an AI agent, the Fiber role, for [the ticket](https://github.com/brainshards/brainshard/issues/9). The main claims about repeated starts, lookups, refunds and retention were checked against the sources a second time.*
