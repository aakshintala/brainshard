/** An agent loop for a web page. "The page library, as built" in docs/design.md says how to use it.
 *
 *     const agent = await Agent.open({ model: "...", instructions: "Be brief.", functions: [findOrder], service });
 *     console.log(await agent.ask("Where is order 7?"));
 */

/** Any error of Brainshard's own. */
export class BrainshardError extends Error {
    get name() { return this.constructor.name; }
}
/** A turn did not end well. The agent can take the next message. `text` is what the model had said since its last
 *  function call. */
export class TurnError extends BrainshardError {
    constructor(why, text, cause) { super(why, { cause }); this.text = text; }
}
export class TurnFailed extends TurnError {}
/** Nobody knows how the turn ended, such as when the connection is lost. The service may have done the work. */
export class TurnUnknown extends TurnError {}
/** The log did not take the message, so no turn began. The agent can take the next message. */
export class NotSaved extends BrainshardError {}
/** The log can't be read or begun, or an entry of it is damaged. */
export class OpenFailed extends BrainshardError {}
/** A fault inside the library. It closes this agent and no other. A new agent can go on with the same log. */
export class Fault extends BrainshardError {}

/** What a conversation's calls return, as in native/brainshard.h. */
export const Status = Object.freeze({ FAULT: 0, OK: 1, BAD_INPUT: 2, NO_CONVERSATION: 3 });

let compiled;

/** The library, fetched and compiled once. A failed fetch is tried again by the next caller. */
function library() {
    compiled ??= (async () => {
        const reply = await fetch(new URL("brainshard.wasm", import.meta.url));
        if (!reply.ok) throw new BrainshardError(`brainshard.wasm can't be fetched: HTTP status ${reply.status}`);
        return WebAssembly.compile(await reply.arrayBuffer());
    })().catch(error => { compiled = undefined; throw error; });
    return compiled;
}

/** One conversation in an instance of its own, for an app that does the requests itself. The calls are those of
 *  native/brainshard.h. Text can be a string or UTF-8 bytes. */
export class Conversation {
    #exports;
    #handle = 0n;
    /** Why the library had a fault, if it had one. */
    fault = "";

    /** null if there can't be one with this model. With an empty model it is a single call. `run` is a whole number up
     *  to 2^53 that no other conversation over the same log has had. */
    static async open(run, model, reasons = false) {
        const conversation = new Conversation();
        conversation.#exports = (await WebAssembly.instantiate(await library())).exports;
        conversation.#exports.__wasm_call_ctors?.();
        conversation.#handle = conversation.#give(model, (at, length) =>
            conversation.#exports.brainshard_new(BigInt(run), at, length, reasons));
        return conversation.#handle ? conversation : null;
    }

    /** Gives one input, as JSON. */
    step(input) {
        return this.#take(() => this.#give(input, (at, length) => this.#exports.brainshard_step(this.#handle, at, length)));
    }

    /** Gives the next bytes of the reply to the `send`, `send_media` or `get` request with this id. */
    bytes({ run, n }, bytes) {
        return this.#take(() => this.#give(bytes, (at, length) =>
            this.#exports.brainshard_bytes(this.#handle, BigInt(run), BigInt(n), at, length)));
    }

    /** What the last input led to, as JSON. Empty if the conversation is over. */
    output() {
        if (!this.#exports) return "";
        const { memory, blood_alloc, blood_free, brainshard_output } = this.#exports;
        const length = Number(brainshard_output(this.#handle, 0, 0));
        if (length === 0) return "";
        const at = blood_alloc(length, 16) >>> 0;
        if (!at) throw new BrainshardError("out of memory");
        brainshard_output(this.#handle, at, length);
        const text = new TextDecoder().decode(new Uint8Array(memory.buffer, at, length));
        blood_free(at, length);
        return text;
    }

    /** How many bytes of memory its instance takes. 0 once the instance is let go: after `free`, or after a fault. */
    get memorySize() { return this.#exports?.memory.buffer.byteLength ?? 0; }

    /** Also lets the instance and its memory go, even if the app keeps this object. */
    free() {
        if (this.#handle === 0n) return Status.NO_CONVERSATION;
        // After a fault the instance is gone already.
        const status = this.#exports ? this.#take(() => this.#exports.brainshard_free(this.#handle)) : Status.OK;
        if (status === Status.OK) {
            this.#exports = undefined;
            this.#handle = 0n;
        }
        return status;
    }

    /** In WebAssembly a fault ends the instance and arrives as an exception. Here it is a status, as in C. */
    #take(call) {
        if (!this.#exports) return Status.NO_CONVERSATION;
        try {
            return call();
        } catch (error) {
            this.#exports = undefined;
            this.fault = String(error?.message ?? error);
            return Status.FAULT;
        }
    }

    #give(data, call) {
        const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
        const { memory, blood_alloc, blood_free } = this.#exports;
        if (bytes.length === 0) return call(0, 0);
        const at = blood_alloc(bytes.length, 16) >>> 0;
        if (!at) throw new BrainshardError("out of memory");
        new Uint8Array(memory.buffer, at, bytes.length).set(bytes); // The memory may have grown, so the view is new.
        const result = call(at, bytes.length);
        blood_free(at, bytes.length);
        return result;
    }
}

const PAGE = 256;

const why = error => String(error?.message || error).toWellFormed();

/** Half a surrogate pair can't be saved. */
function whole(text, what) {
    if (typeof text !== "string" || !text.isWellFormed()) throw new TypeError(`${what} has to be a well-formed string`);
    return text;
}

/** One conversation with a model that can call the page's functions. */
export class Agent {
    /** How a turn ended that the log held unfinished: the model's text, or a TurnError. null if there was none. */
    resumed = null;
    #conversation; #functions; #instructions; #log; #service; #onText; #onFunctionError;
    #busy = false;
    #requests = []; #calls = [];
    #text; #ended; #problem; #cause;

    /** functions: each is `{ name, description, schema, safeToRepeat, run }`. `run` gets the model's arguments as one
     *      object and can be async. `schema` is the JSON Schema of that object.
     *  service: called as `service(path, body)`, it posts the JSON text `body` and gives the `Response`, as `fetch`
     *      does. Send it to a server of yours that adds the key: a key in a page can be read by everyone.
     *  log: an array, or anything with `push(line)` and `slice(from, to)`, which can be async. `push` is done once the
     *      line is safe, and throws only if the line is not in the log. A log that is not empty goes on where it
     *      stopped. By default it is a new array.
     *  reasons: whether the model is one that reasons.
     *  onText: called with each piece of text as the model says it.
     *  onFunctionError: called as `onFunctionError(name, error)` when a function throws. The model is told too. */
    static async open({ model, instructions, functions = [], service, log = [], reasons = false, onText = () => {},
                        onFunctionError = (name, error) => console.error(`the function ${name} threw an error`, error) }) {
        if (typeof service !== "function") throw new TypeError("service has to be a function");
        if (!whole(model, "model")) throw new TypeError("the agent needs a model"); // Without one it is a single call.
        const agent = new Agent();
        agent.#functions = new Map(functions.map(one => [one.name, one]));
        if (agent.#functions.size !== functions.length) throw new TypeError("two functions have the same name");
        agent.#instructions = whole(instructions, "instructions");
        agent.#log = log;
        agent.#service = service;
        agent.#onText = onText;
        agent.#onFunctionError = onFunctionError;
        // A random number is one that no earlier conversation over this log had. JSON numbers are exact up to 53 bits.
        const run = crypto.getRandomValues(new BigUint64Array(1))[0] >> 11n;
        agent.#conversation = await Conversation.open(run, model, reasons);
        if (!agent.#conversation) throw new BrainshardError("the library can't make a conversation");
        await agent.#go({ kind: "open" });
        if (agent.#problem) {
            agent.#drop();
            throw agent.#problem;
        }
        if (agent.#ended) agent.resumed = agent.#ending() ?? agent.#text;
        return agent;
    }

    /** Sends a message and gives the model's answer: what it says after its last function call. Throws TurnFailed or
     *  TurnUnknown if the turn ends that way, and NotSaved if it could not begin. */
    async ask(text) {
        whole(text, "a message");
        if (this.#busy) throw new BrainshardError("the agent is busy with another message");
        if (!this.#conversation) throw new BrainshardError("the agent is closed; a new one can go on with the same log");
        this.#busy = true;
        try {
            await this.#go({ kind: "message", text });
            const problem = this.#problem ?? this.#ending();
            if (problem) throw problem;
            return this.#text;
        } finally {
            this.#busy = false;
        }
    }

    /** Lets go of the conversation and its memory. The log stays. */
    close() {
        if (this.#busy) throw new BrainshardError("the agent is busy with a message");
        this.#drop();
    }

    #drop() {
        this.#conversation?.free();
        this.#conversation = undefined;
    }

    /** Gives the core an input and does all that it asks for, until it waits for the next message. */
    async #go(input) {
        this.#text = "";
        this.#ended = this.#problem = this.#cause = undefined;
        try {
            this.#step(input);
            // Functions come last, so that every call that can start is saved before one of them takes its time.
            while (this.#requests.length || this.#calls.length) {
                await this.#do((this.#requests.length ? this.#requests : this.#calls).shift());
            }
        } catch (error) {
            this.#drop();
            throw error;
        }
    }

    #ending() {
        if (!this.#ended) throw new BrainshardError("the turn has no ending");
        const { how, why } = this.#ended;
        if (how === "done") return undefined;
        return new (how === "failed" ? TurnFailed : TurnUnknown)(why, this.#text, this.#cause);
    }

    #step(input) { this.#take(this.#conversation.step(JSON.stringify(input))); }

    #take(status) {
        if (status === Status.FAULT) throw new Fault(this.#conversation.fault);
        if (status !== Status.OK) throw new BrainshardError(`the library refused an input (status ${status})`);
        for (const output of JSON.parse(this.#conversation.output())) this.#hear(output);
    }

    #hear(output) {
        switch (output.kind) {
            case "run": this.#calls.push(output); break;
            case "read": case "save": case "fetch": case "send": case "needs_instructions": this.#requests.push(output); break;
            case "text": this.#text += output.text; this.#onText(output.text); break;
            case "turn_ended": this.#ended = output; break;
            case "opened": {
                const held = output.functions.map(one => one.name);
                if (held.length !== this.#functions.size || !held.every(name => this.#functions.has(name))) {
                    throw new TypeError(`the log was begun with other functions: ${held.join(", ") || "none"}`);
                }
                break;
            }
            case "message_saved": break;
            case "message_failed": this.#problem = new NotSaved(output.why, { cause: this.#cause }); break;
            case "open_failed": case "start_failed": this.#problem = new OpenFailed(output.why, { cause: this.#cause }); break;
            case "log_refused": this.#problem = new OpenFailed(`entry ${output.entry}: ${output.why}`); break;
            case "function_refused": this.#problem = new TypeError(`the function ${output.name} can't be used: ${output.why}`); break;
            default: throw new BrainshardError(`the library said ${output.kind}: ${output.why ?? ""}`);
        }
    }

    async #do(request) {
        if (request.kind === "needs_instructions") {
            const functions = [...this.#functions.values()].map(({ name, description = "", schema = { type: "object" }, safeToRepeat = false }) =>
                ({ name, description, schema, safe_to_repeat: safeToRepeat }));
            return this.#step({ kind: "start", instructions: this.#instructions, functions });
        }
        if (request.kind === "send") return this.#send(request);
        let answer;
        try {
            answer = await this.#answer(request);
        } catch (error) {
            if (request.kind === "run") {
                answer = { kind: "failed", why: `${error?.name ?? "Error"}: ${why(error)}`.toWellFormed() };
                this.#onFunctionError(request.name, error);
            } else {
                this.#cause = error;
                answer = { kind: "failed", why: why(error) };
            }
        }
        this.#step({ id: request.id, ...answer });
    }

    async #answer(request) {
        switch (request.kind) {
            case "read": return { kind: "lines", lines: await this.#log.slice(request.from - 1, request.from - 1 + PAGE) };
            case "fetch": {
                const lines = await Promise.all(request.entries.map(entry => this.#log.slice(entry - 1, entry)));
                return { kind: "lines", lines: lines.flat() };
            }
            case "save": await this.#log.push(request.line); return { kind: "saved" };
            case "run": {
                const result = await this.#functions.get(request.name).run(JSON.parse(request.arguments));
                const text = typeof result === "string" ? result : JSON.stringify(result) ?? "null";
                return { kind: "result", output: whole(text, "a function's result") };
            }
        }
    }

    async #send({ id, path, body }) {
        this.#text = "";
        const lose = error => {
            this.#cause = error;
            this.#step({ kind: "failed", id, why: why(error) });
        };
        let reply, reader;
        try {
            reply = await this.#service(path, body);
            reader = reply.body?.getReader();
        } catch (error) {
            return lose(error);
        }
        try {
            this.#step({ kind: "status", id, status: reply.status });
            while (reader) {
                let piece;
                // Only the service's own errors are a lost reply, and not those of `onText`.
                try { piece = await reader.read(); } catch (error) { return lose(error); }
                if (piece.done) break;
                this.#take(this.#conversation.bytes(id, piece.value));
            }
            this.#step({ kind: "end", id });
        } finally {
            reader?.cancel().catch(() => {});
        }
    }
}
