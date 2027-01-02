class Error(Exception):
    """Any error of Brainshard's own."""


class TurnError(Error):
    """A turn did not end well. The agent can take the next message."""

    def __init__(self, why: str, text: str = ""):
        super().__init__(why)
        #: What the model had said since its last function call.
        self.text = text


class TurnFailed(TurnError):
    """The turn failed."""


class TurnUnknown(TurnError):
    """Nobody knows how the turn ended, such as when the connection is lost. The service may have done the work."""


class NotSaved(Error):
    """The log did not take the message, so no turn began. The agent can take the next message."""


class OpenFailed(Error):
    """The log can't be read or begun, or an entry of it is damaged."""


class Fault(Error):
    """A fault inside the library. It closes this agent and no other. A new agent can go on with the same log."""
