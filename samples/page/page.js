// A sample: an agent that uses a function of the page it is in. It is not part of the library.
import { Agent } from "../../web/brainshard.js";
import { pretend } from "./pretend.js";

const list = document.querySelector("#list"), talk = document.querySelector("#talk");
const form = document.querySelector("form"), message = document.querySelector("#message");

const addItem = {
    name: "add_item",
    description: "Adds one item to the shopping list on the page. Returns the whole list.",
    schema: { type: "object", properties: { item: { type: "string" } }, required: ["item"], additionalProperties: false },
    run({ item }) {
        list.append(Object.assign(document.createElement("li"), { textContent: item }));
        return [...list.children].map(one => one.textContent);
    },
};

// ?service=URL&model=NAME uses a real model, through a server of yours that adds the key.
const options = new URLSearchParams(location.search);
const server = options.get("service");
document.querySelector("#which").textContent = server
    ? `The model is reached through ${server}.`
    : "The model here is made up, and no request leaves the page. It only understands “add” and the name of an item.";

const service = server
    ? (path, body) => fetch(server.replace(/\/$/, "") + path, { method: "POST", headers: { "Content-Type": "application/json" }, body })
    : pretend;

let answer;
const agent = Agent.open({
    model: options.get("model") ?? "made-up",
    instructions: "You help with the shopping list on this page. Be brief.",
    functions: [addItem],
    service,
    onText: text => answer.append(text),
});
agent.catch(error => say("error", error.message));

function say(who, text = "") {
    const line = Object.assign(document.createElement("p"), { className: who, textContent: text });
    talk.append(line);
    return line;
}

form.addEventListener("submit", async event => {
    event.preventDefault();
    const text = message.value, button = form.querySelector("button");
    button.disabled = true;
    say("person", text);
    answer = say("agent");
    try {
        await (await agent).ask(text);
        answer.classList.add("done");
        message.value = "";
    } catch (error) {
        say("error", error.message);
    } finally {
        button.disabled = false;
    }
});
