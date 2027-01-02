// The cases of the page library. run.py serves this page with the library built, and prints what it reports.
import * as real from "../web/brainshard.js";
import * as faulty from "../faulty/brainshard.js";

const NAMES = ["fault", "ok", "bad input", "no conversation"];
const utf8 = text => new TextEncoder().encode(text);
const read = async name => (await fetch(name)).text();

function same(got, expected, where) {
    got = JSON.stringify(got);
    expected = JSON.stringify(expected);
    if (got !== expected) throw new Error(`${where}\n  expected ${expected}\n  got      ${got}`);
}

/** %C3 is the byte C3. */
function unescape(text) {
    const bytes = [];
    for (const part of text.split(/(%[0-9A-F]{2})/)) {
        bytes.push(...(/^%[0-9A-F]{2}$/.test(part) ? [parseInt(part.slice(1), 16)] : utf8(part)));
    }
    return new Uint8Array(bytes);
}

/** The calls of each case of native/boundary, as its cases.txt says how to read them. */
function cases(text) {
    return text.split(/^case /m).slice(1).map(part => {
        const [name, ...lines] = part.split("\n").filter(line => line && !line.startsWith("#"));
        const calls = [];
        for (let i = 0; i < lines.length; i += 2) {
            const [, verb, letter, rest] = lines[i].match(/^(\w+) ([a-z]) ?(.*)$/);
            calls.push({ line: lines[i], verb, letter, rest, expected: lines[i + 1].slice(2) });
        }
        return { name, calls };
    });
}

/** Makes one call on the conversation with its letter, each in an instance of its own. */
async function call(library, conversations, { verb, letter, rest }) {
    let status;
    if (verb === "new") {
        const [, run, model] = rest.match(/^(\d+) ?(.*)$/);
        conversations[letter] = await library.Conversation.open(Number(run), unescape(model));
        return conversations[letter] ? "ok" : "no conversation";
    }
    const conversation = conversations[letter];
    if (!conversation) return "no conversation";
    if (verb === "step") status = conversation.step(unescape(rest));
    if (verb === "free") status = conversation.free();
    if (verb === "bytes") {
        const [, run, n, bytes] = rest.match(/^(\d+) (\d+) (.*)$/);
        status = conversation.bytes({ run, n }, unescape(bytes));
    }
    const output = conversation.output();
    return NAMES[status] + (output && ` ${output}`);
}

async function boundary(library, file) {
    for (const { name, calls } of cases(await read(file))) {
        const conversations = {};
        for (const one of calls) same(await call(library, conversations, one), one.expected, `${name}: ${one.line}`);
    }
}

/** A service that plays back replies: status, pieces, and why the connection was lost if it was. */
function playing(replies, sent, before = () => {}) {
    return async (path, body) => {
        before();
        same(path, "/v1/responses", "path");
        sent.push(body);
        const [status, pieces, lost] = replies.shift();
        const left = pieces.map(piece => new Uint8Array(piece));
        return new Response(new ReadableStream({
            pull(to) {
                if (left.length) to.enqueue(left.shift());
                else if (lost) to.error(new Error(lost));
                else to.close();
            },
        }), { status });
    };
}

/** The rows that Python's package runs too. Each must lead to the same texts, endings, log and requests. */
async function row({ name, instructions, functions, steps, replies, results, events, log, sent }) {
    const lines = [], got = [], requests = [];
    let failAfter = null;
    const request = () => {
        if (failAfter !== null && --failAfter < 0) {
            failAfter = null;
            throw new Error("disk full");
        }
    };
    const store = {
        push: async line => { request(); lines.push(line); },
        // The entries of one request come one by one. In each row, the first is the instructions.
        slice: async (from, to) => { if (from === 1) request(); return lines.slice(from, to); },
    };
    const agent = await real.Agent.open({
        model: "m", instructions, log: store, service: playing(replies, requests, request), onText: text => got.push(text),
        functions: functions.map(one => ({ ...one, run: async () => results.shift() })),
    });
    for (const step of steps) {
        if (typeof step === "number") { failAfter = step; continue; }
        try {
            await agent.ask(step);
            got.push(["done", ""]);
        } catch (error) {
            if (!(error instanceof real.TurnError)) throw error;
            got.push([error instanceof real.TurnFailed ? "failed" : "unknown", error.message]);
        }
    }
    agent.close();
    same([got, lines, sent && requests, replies, results], [events, log, sent, [], []], name);
}

/** What a page's functions are told of, and what the model hears of their results and errors. */
async function functions() {
    const reply = (...output) => [200, [utf8(`data: ${JSON.stringify({ type: "response.completed", response: { output } })}\n\n`)], null];
    const called = (name, args = "{}") => ({ type: "function_call", call_id: name, name, arguments: args });
    const sent = [], log = [], heard = [];
    const schema = { type: "object", properties: { number: { type: "integer" } } };
    const agent = await real.Agent.open({
        model: "m", instructions: "", log, onFunctionError: (name, error) => heard.push([name, error.message]),
        service: playing([reply(called("find", '{"number":7}'), called("fail"), called("half"), called("nothing")),
                          reply({ type: "message", content: [{ type: "output_text", text: "Done" }] })], sent),
        functions: [{ name: "find", description: "Finds.", schema, safeToRepeat: true, run: ({ number }) => ({ number }) },
                    { name: "fail", run: async () => { throw new RangeError("no such order"); } },
                    { name: "half", run: () => "\ud800" },
                    { name: "nothing", run() {} }],
    });
    await agent.ask("Go");
    same(await real.Agent.open({ model: "", instructions: "", service() {} }).catch(String), "TypeError: the agent needs a model", "no model");
    same(JSON.parse(log[1]).functions.slice(0, 2), [
        { name: "find", description: "Finds.", schema, safe_to_repeat: true },
        { name: "fail", description: "", schema: { type: "object" }, safe_to_repeat: false }], "declared");
    const half = "a function's result has to be a well-formed string";
    same(heard, [["fail", "no such order"], ["half", half]], "errors");
    same(JSON.parse(sent[1]).input.filter(one => one.type === "function_call_output").map(one => one.output), [
        '{"number":7}', "The function failed: RangeError: no such order", `The function failed: TypeError: ${half}`, "null"], "results");
}

/** Every reply of the first case, cut at each byte and with wrong bytes at each place, and a few that are damaged on
 *  purpose. None may cause a fault, which would end the instance. */
async function damaged() {
    const [{ calls }] = cases(await read("cases.txt"));
    const nested = (open, close) => utf8(`data: {"type":"response.completed","response":{"output":[${open.repeat(100000)}1${close.repeat(100000)}]}}\n\n`);
    const extra = [nested("[", "]"), nested('{"a":', "}"),
                   utf8('data: {"type":"response.completed","response":{"output":[],"usage":{"input_tokens":1e999,"output_tokens":-99999999999999999999}}}\n\n')];
    let tried = 0;
    for (let at = 0; at < calls.length; at++) {
        if (calls[at].verb !== "bytes" || calls[at - 1].verb === "bytes") continue;
        const [, run, n] = calls[at].rest.match(/^(\d+) (\d+) /);
        const pieces = [];
        for (let i = at; calls[i].verb === "bytes"; i++) pieces.push(...unescape(calls[i].rest.replace(/^\d+ \d+ /, "")));
        const whole = new Uint8Array(pieces), bad = [...extra];
        for (let i = 0; i < whole.length; i++) {
            bad.push(whole.slice(0, i));
            for (const byte of [0x00, 0x22, 0xff]) bad.push(whole.with(i, byte));
        }
        for (const bytes of bad) {
            const conversations = {};
            for (const one of calls.slice(0, at)) await call(real, conversations, one);
            const { a } = conversations;
            const statuses = [a.bytes({ run, n }, bytes), a.step(JSON.stringify({ kind: "end", id: { run: Number(run), n: Number(n) } }))];
            same([...statuses, a.fault], [1, 1, ""], `reply ${n} damaged: ${new TextDecoder().decode(bytes.slice(0, 200))}`);
            tried++;
        }
    }
    if (tried < 1000) throw new Error(`only ${tried} damaged replies were tried`);
}

/** An app can keep a conversation that is over. Its instance, at least 192 KiB, must not stay with it. */
async function freed() {
    const kept = await real.Conversation.open(1, "m");
    same([kept.step('{"kind":"open"}'), kept.memorySize >= 192 * 1024], [1, true], "before free");
    same([kept.free(), kept.memorySize], [1, 0], "free");
    same([kept.free(), kept.step('{"kind":"open"}'), kept.output()], [3, 3, ""], "calls after free");
}

/** An agent made with the log of a page that closed after `length` entries says how the turn in it ended. */
async function resumed() {
    const { log, functions, replies } = (JSON.parse(await read("rows.json"))).find(one => one.functions.length);
    for (const [length, left, expected] of [
        [4, [], "TurnUnknown: the log was opened again before the reply was saved"], // The model may have been asked.
        [7, replies.slice(1), "Jürgen"], // The function's result is saved, so the model is asked again.
        [log.length, [], null], // The turn is over.
    ]) {
        const agent = await real.Agent.open({
            model: "m", instructions: "Be brief.", log: log.slice(0, length), service: playing(left, []),
            functions: functions.map(one => ({ ...one, run() { throw new Error("it ran again"); } })),
        });
        same([agent.resumed && String(agent.resumed), left], [expected, []], `after ${length} entries`);
        agent.close();
    }
}

/** The sample page, used as a person would. */
async function sample() {
    const frame = document.createElement("iframe");
    frame.src = "../samples/page/index.html";
    const loaded = new Promise(done => frame.onload = done);
    document.body.append(frame);
    await loaded;
    const page = frame.contentDocument;
    page.querySelector("#message").value = "add oat milk";
    page.querySelector("form").requestSubmit();
    const end = Date.now() + 10000;
    while (!page.querySelector("#talk .agent.done")) {
        if (Date.now() > end) throw new Error(`the sample did not answer: ${page.body.innerText}`);
        await new Promise(done => setTimeout(done, 20));
    }
    same([...page.querySelectorAll("#list li")].map(one => one.textContent), ["bread", "oat milk"], "the page's list");
    same(page.querySelector("#talk .agent").textContent, "Added oat milk. The list has 2 items.", "the answer");
}

const tests = {
    "cases.txt, an instance for each conversation": () => boundary(real, "cases.txt"),
    "faults.txt, with a library that has a fault": () => boundary(faulty, "faults.txt"),
    "the page's functions": functions,
    "damaged replies": damaged,
    "a freed conversation that is kept": freed,
    "a turn that the log held unfinished": resumed,
    "the sample page": sample,
};
const lines = [];
let passed = true;
try {
    for (const one of JSON.parse(await read("rows.json"))) tests[`row: ${one.name}${one.instructions && `, ${one.instructions}`}`] = () => row(one);
} catch (error) {
    tests["rows.json"] = () => { throw error; };
}
for (const [name, test] of Object.entries(tests)) {
    try {
        await test();
        lines.push(`ok    ${name}`);
    } catch (error) {
        passed = false;
        lines.push(`WRONG ${name}: ${error?.stack ?? error}`);
    }
}
await fetch("report", { method: "POST", body: JSON.stringify({ passed, lines }) });
