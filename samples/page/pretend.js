// A made-up model, so that the sample works without a key or a network. It answers as OpenAI's Responses API does.
export async function pretend(path, body) {
    const last = JSON.parse(body).input.at(-1);
    if (last.type === "function_call_output") {
        const items = JSON.parse(last.output);
        return says(`Added ${items.at(-1)}. The list has ${items.length} items.`);
    }
    const [, item] = last.content.match(/^\s*add\s+(.*\S)/i) ?? [];
    if (!item) return says("I am a made-up model. Try “add oat milk”.");
    return stream(completed({ type: "function_call", call_id: crypto.randomUUID(), name: "add_item", arguments: JSON.stringify({ item }) }));
}

const completed = item => ({ type: "response.completed", response: { output: [item] } });

const says = text => stream(
    ...text.split(/(?<= )/).map(delta => ({ type: "response.output_text.delta", delta })),
    completed({ type: "message", role: "assistant", content: [{ type: "output_text", text }] }));

const stream = (...events) => new Response(events.map(event => `data: ${JSON.stringify(event)}\n\n`).join(""));
