"""An agent loop you put inside your own program.

    def find_order(number: int) -> str:
        "Finds an order by its number."
        return orders[number]

    agent = brainshard.Agent(model="...", instructions="Be brief.", functions=[find_order])
    print(agent.ask("Where is order 7?"))
"""
from ._agent import Agent
from ._errors import Error, Fault, NotSaved, OpenFailed, TurnError, TurnFailed, TurnUnknown
from ._functions import function
from ._openai import OpenAI

__all__ = ["Agent", "Error", "Fault", "NotSaved", "OpenAI", "OpenFailed", "TurnError", "TurnFailed", "TurnUnknown", "function"]
