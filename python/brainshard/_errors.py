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


class CallError(Error):
    """A single call did not end well."""

    def __init__(self, why: str, media: tuple = (), saved: bool = True):
        super().__init__(why)
        #: What was stored before that.
        self.media = media
        #: Whether the log has this ending. If not, opening it again can tell another.
        self.saved = saved


class CallFailed(CallError):
    """The service reported a failure, or the request could not be sent."""


class CallCancelled(CallError):
    """You cancelled it. If it had been sent, it can still cost money."""


class CallLost(CallError):
    """The service made the reply, and it can't be used or can no longer be had."""


class CallUnknown(CallError):
    """The request was sent, and nobody knows what became of it. The service may have done the work."""


class TalkError(Error):
    """A live session ended by itself. The agent goes on."""

    def __init__(self, how: str, why: str):
        super().__init__(why)
        #: "refused", "failed", "lost" or "unknown".
        self.how = how
