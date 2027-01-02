"""What the model is told about a Python function, and how it is called."""
from decimal import Decimal, InvalidOperation
import inspect
import json
import types
import typing

_TYPES = {str: "string", bool: "boolean", int: "integer", float: "number", type(None): "null", list: "array", dict: "object"}

#: As many as Python reads in an integer that is written out. A short exponent could ask for gigabytes.
_MAX_DIGITS = 4300


def function(*, safe_to_repeat: bool = False):
    """Sets options on a function. One without options needs no decorator.

    `safe_to_repeat` lets the function run again if the program stopped before its result was saved.
    """

    def mark(call):
        call.__brainshard__ = {"safe_to_repeat": safe_to_repeat}
        return call

    return mark


def declare(call) -> dict:
    """The function as the core takes it. TypeError if the model could not call it."""
    if not (inspect.isfunction(call) or inspect.ismethod(call)):
        raise TypeError(f"{call!r} is not a plain function")
    name = call.__name__
    if inspect.iscoroutinefunction(call) or inspect.isgeneratorfunction(call) or inspect.isasyncgenfunction(call):
        raise TypeError(f"{name}: async functions and generators can't be used yet")
    hints = typing.get_type_hints(call)
    schema = {"type": "object"}
    properties, required, closed = {}, [], True
    for key, parameter in inspect.signature(call).parameters.items():
        if parameter.kind is parameter.VAR_KEYWORD:
            closed = False
            continue
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.POSITIONAL_ONLY):
            raise TypeError(f"{name}: the model gives arguments by name, so {key} can't be positional only")
        try:
            properties[key] = _schema(hints.get(key, typing.Any))
        except TypeError as error:
            raise TypeError(f"{name}: {key}: {error}") from None
        if parameter.default is parameter.empty:
            required.append(key)
    if properties:
        schema["properties"] = properties
    if required:
        schema["required"] = required
    if closed:
        schema["additionalProperties"] = False
    options = getattr(call, "__brainshard__", {})
    return {"name": name, "description": inspect.getdoc(call) or "", "schema": schema, **options}


def _schema(hint) -> dict:
    if hint is typing.Any:
        return {}
    if hint is None:
        return {"type": "null"}
    origin, inner = typing.get_origin(hint), typing.get_args(hint)
    if origin in (typing.Union, types.UnionType):
        return _either([_schema(one) for one in inner])
    if origin is typing.Literal and all(isinstance(one, (str, int, type(None))) for one in inner):
        return {"enum": list(inner)}
    if origin is list:
        return {"type": "array", "items": _schema(inner[0])}
    if origin is dict and inner == (str, typing.Any):
        return {"type": "object"}
    if isinstance(hint, type) and hint in _TYPES:
        return {"type": _TYPES[hint]}
    raise TypeError(f"the model can't be told about the type {hint!r}; use str, int, float, bool, None, list, dict, Literal or a union of them")


def _either(schemas: list) -> dict:
    """One schema for a union. The core has no `anyOf`, but each keyword besides `type` and `enum` is about one type only."""
    if {} in schemas:
        return {}
    if any("enum" in one for one in schemas):
        if any(one.keys() != {"enum"} and one != {"type": "null"} for one in schemas):
            raise TypeError("a Literal can be in a union only with None or another Literal")
        return {"enum": [value for one in schemas for value in one.get("enum", [None])]}
    if sum(one["type"] == "array" for one in schemas) > 1:
        raise TypeError("a union can hold only one kind of list")
    merged = {}
    for one in schemas:
        merged.update(one)
    return {**merged, "type": list(dict.fromkeys(one["type"] for one in schemas))}


def _number(text: str):
    """`1.0` is an integer to JSON Schema, so an `int` parameter can get it. It has to stay exact, as a float does not."""
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError("a number in the arguments is out of range") from None
    if number != number.to_integral_value():
        return float(text)
    if not number:
        return 0
    if number.adjusted() >= _MAX_DIGITS:
        raise ValueError("a number in the arguments is out of range")
    return int(number)


def run(call, arguments: str) -> str:
    """Calls the function with the model's arguments, and gives its result as text."""
    result = call(**json.loads(arguments, parse_float=_number))
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    text.encode()  # Half a surrogate pair can't be saved. It counts as an error of the function.
    return text
