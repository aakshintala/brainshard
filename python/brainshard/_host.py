"""What every host of the core does the same way."""

PAGE = 256


def why(error: Exception) -> str:
    return (str(error) or type(error).__name__).encode(errors="replace").decode()


def use_log(log, request: dict) -> dict:
    """The answer to a request about the log. Raises what the log raises."""
    match request["kind"]:
        case "read":
            first = request["from"] - 1
            return {"kind": "lines", "lines": [log[i] for i in range(first, min(first + PAGE, len(log)))]}
        case "fetch":
            return {"kind": "lines", "lines": [log[entry - 1] for entry in request["entries"]]}
        case "save":
            log.append(request["line"])
            return {"kind": "saved"}


# A log that another program wrote can hold a policy's open question, or its yes with a time limit. There is no policy
# here to ask, and no limit is passed over: the core takes the first as a no, and the second as time that is up.
UNSUPPORTED = {
    "ask_policy": "the Python package has no policy",
    "timer": "the Python package has no time limits",
}
