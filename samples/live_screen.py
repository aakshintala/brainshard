"""A live conversation operates a made-up one-screen interface without a network."""
import json
import queue

import brainshard


class Screen:
    def __init__(self):
        self.selected = False
        self.confirmed = False
        self.clicks = []

    def click(self, button: str):
        """Click 'select' then 'confirm' on the screen."""
        if button == "select":
            self.selected = True
        elif button == "confirm" and self.selected:
            self.confirmed = True
        else:
            return "That button is not available."
        self.clicks.append(button)
        return "Clicked " + button


class LiveService:
    """A scripted WebSocket: wait for each saved function result before the next reply."""
    def __init__(self):
        self.messages = queue.Queue()
        self.stage = 0
        self.results = []

    def connect(self, model):
        return self

    def send(self, text):
        message = json.loads(text)
        if message["type"] == "session.update":
            self.messages.put(json.dumps({"type": "session.updated"}))
        elif message["type"] == "response.create":
            self.reply()
        elif message["type"] == "conversation.item.create" and message["item"].get("type") == "function_call_output":
            self.results.append(message["item"]["output"])

    def reply(self):
        if self.stage >= 2:
            self.messages.put(json.dumps({"type": "response.created", "response": {"id": "done"}}))
            self.messages.put(json.dumps({"type": "response.output_audio_transcript.delta", "response_id": "done",
                                          "item_id": "message", "delta": "The selection is confirmed."}))
            self.messages.put(json.dumps({"type": "response.done", "response": {"id": "done", "status": "completed"}}))
            return
        button = ("select", "confirm")[self.stage]
        self.stage += 1
        call = {"type": "function_call", "call_id": f"click-{self.stage}", "name": "click",
                "arguments": json.dumps({"button": button})}
        self.messages.put(json.dumps({"type": "response.created", "response": {"id": f"reply-{self.stage}"}}))
        self.messages.put(json.dumps({"type": "response.done", "response": {
            "id": f"reply-{self.stage}", "status": "completed", "output": [call]}}))

    def recv(self):
        return self.messages.get(timeout=10)

    def close(self):
        self.messages.put("")


def run():
    screen, service = Screen(), LiveService()
    said = []

    def no_ordinary_turn(path, body):
        raise RuntimeError("Unexpected ordinary turn")
    with brainshard.Agent(model="made-up", instructions="Help with this screen.", functions=[screen.click],
                          service=no_ordinary_turn) as agent:
        with agent.talk(model="made-up-live", voice="made-up", connect=service.connect) as talk:
            for event in talk:
                if event.kind == "live_ready":
                    talk.news("Please select the item and confirm it.")
                elif event.kind == "live_reply_finished" and event.reply == "done":
                    said.append(event.text)
                    talk.stop()
    return screen.clicks, screen.confirmed, service.results, said


if __name__ == "__main__":
    clicks, confirmed, results, said = run()
    print("Clicks:", " -> ".join(clicks))
    print("Confirmed:", confirmed)
    print("Results:", results)
    print("Assistant:", *said)
