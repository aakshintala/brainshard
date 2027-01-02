"""An agent loop you put inside your own program.

    def find_order(number: int) -> str:
        "Finds an order by its number."
        return orders[number]

    agent = brainshard.Agent(model="...", instructions="Be brief.", functions=[find_order])
    print(agent.ask("Where is order 7?"))

`Agent.talk` opens a live session in the same conversation. A Call is one call to one model, which can also make an image,
speech, a transcript or a video.
"""
from ._agent import Agent
from ._call import Call, Cost, Figures, JobRules, Result
from ._errors import (
    CallCancelled, CallError, CallFailed, CallLost, CallUnknown, Error, Fault, NotSaved, OpenFailed, TalkError, TurnError, TurnFailed,
    TurnUnknown,
)
from ._functions import function
from ._media import Form, Media
from ._openai import OpenAI
from ._talk import Talk

__all__ = [
    "Agent", "Call", "CallCancelled", "CallError", "CallFailed", "CallLost", "CallUnknown", "Cost", "Error", "Fault", "Figures", "Form",
    "JobRules", "Media", "NotSaved", "OpenAI", "OpenFailed", "Result", "Talk", "TalkError", "TurnError", "TurnFailed", "TurnUnknown",
    "function",
]
