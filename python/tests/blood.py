"""Reads rows out of the core's test files, which are Blood code: constants, functions that are one expression, and
struct literals. It knows only as much of the language as the rows in test_core.py use, and refuses the rest."""
import json
from pathlib import Path
import re

CORE = Path(__file__).resolve().parent.parent.parent / "core"
TOKEN = re.compile(r'\s+|//[^\n]*|(?P<raw>r(?P<hashes>#*)"(?P<text>.*?)"(?P=hashes))|(?P<string>")|(?P<number>\d+)'
                   r'|(?P<name>[A-Za-z_]\w*)|(?P<sign>\.\.|==|->|.)', re.S)


def with_usage(reply: dict, usage: str) -> dict:
    body = re.sub(r'(\{"type":"response\.(?:completed|incomplete|failed)","response":\{)', lambda found: f'{found[1]}"usage":{usage},', reply["body"])
    return {**reply, "body": body}


#: Functions of the tests that have a loop or change what they are given.
BUILT_IN = {
    "join": lambda first, second: first + second,
    "join_events": lambda first, second: first + second,
    "flat": lambda parts: [item for part in parts for item in part],
    "with_usage": with_usage,
    "std.json.encode": lambda value: json.dumps(value, ensure_ascii=False),
    "std.text.join": lambda parts, between: between.join(parts),
}
METHODS = {"clone": lambda value: value, "replace": str.replace, "len": len, "is_empty": lambda value: not value}


def _string(source: str, at: int) -> tuple[list, int]:
    """The parts of a string whose text begins at `at`: text, and expressions as syntax trees."""
    parts = [""]
    while source[at] != '"':
        if source[at] == "\\":
            parts[-1] += {"n": "\n", "r": "\r", "t": "\t"}.get(source[at + 1], source[at + 1])
            at += 2
        elif source.startswith("$$", at):
            parts[-1] += "$"
            at += 2
        elif source.startswith("${", at):
            reader = Reader(source, at + 2)
            parts += [reader.expression(), ""]
            at = reader.start + 1
            assert reader.token == "}"
        elif found := re.compile(r"\$([A-Za-z_]\w*)").match(source, at):
            parts += [("name", found[1]), ""]
            at = found.end()
        else:
            parts[-1] += source[at]
            at += 1
    return parts, at + 1


class Reader:
    """A recursive-descent parser. `token` is the next one, and `start` is where it begins."""

    def __init__(self, source: str, at: int):
        self.source, self.end = source, at
        self.next()

    def next(self):
        """Steps over a token and returns it."""
        last = getattr(self, "token", None)
        self.token = None
        while self.token is None and self.end < len(self.source):
            self.start = self.end
            found = TOKEN.match(self.source, self.start)
            self.end = found.end()
            if found["raw"]:
                self.token = ("text", [found["text"]])
            elif found["string"]:
                parts, self.end = _string(self.source, self.end)
                self.token = ("text", parts)
            elif found["number"]:
                self.token = ("number", int(found["number"]))
            else:
                self.token = found["name"] or found["sign"]
        return last

    def take(self, token) -> bool:
        if self.token == token:
            self.next()
            return True
        return False

    def need(self, token):
        assert self.take(token), f"{token!r} expected, not {self.token!r}: {self.source[self.start:self.start + 60]!r}"

    def list(self, end, item):
        items = []
        while not self.take(end):
            items.append(item())
            if not self.take(","):
                self.need(end)
                break
        return items

    def name(self) -> str:
        assert isinstance(self.token, str) and re.match(r"\w", self.token), self.token
        return self.next()

    def expression(self):
        left = self.product()
        while self.take("+"):
            left = ("call", "+", [left, self.product()])
        return left

    def product(self):
        left = self.value()
        while self.take("*"):
            left = ("call", "*", [left, self.value()])
        return left

    def value(self):
        value = self.plain()
        while self.take("."):
            name = self.next()
            if isinstance(name, tuple):
                value = ("field", value, name[1])
            elif self.take("("):
                value = ("method", value, name, self.list(")", self.expression))
            else:
                value = ("field", value, name)
        return value

    def plain(self):
        if isinstance(self.token, tuple):
            return self.next()
        if self.take("["):
            return "list", self.list("]", self.expression)
        if self.take("("):
            items = self.list(")", self.expression)
            return items[0] if len(items) == 1 else ("list", items)
        if self.take("if"):
            condition = self.expression()
            self.need("{")
            yes = self.expression()
            self.need("}")
            self.need("else")
            self.need("{")
            no = self.expression()
            self.need("}")
            return "if", condition, yes, no
        if self.take("."):
            return self.variant(self.name())
        name = self.name()
        if name in ("true", "false"):
            return "number", name == "true"
        if name[0].isupper() and name != name.upper():
            return self.variant(self.name()) if self.take(".") else ("struct", name, self.fields())
        if name == "std":
            while self.take("."):
                name += "." + self.name()
        return ("call", name, self.list(")", self.expression)) if self.take("(") else ("name", name)

    def variant(self, name: str):
        if self.take("("):
            return "call", name, self.list(")", self.expression)
        return "variant", name, self.fields() if self.token == "{" else None

    def fields(self) -> list:
        self.need("{")
        return self.list("}", self.one_field)

    def one_field(self):
        if self.take(".."):
            return None, self.expression()
        name = self.name()
        return name, self.expression() if self.take(":") else ("name", name)

    def skip_to(self, token):
        """Past a type, which has no brackets that matter."""
        while not self.take(token):
            self.next()

    def body(self) -> tuple[dict, tuple]:
        """What a function names with `let`, and what it returns."""
        names = {}
        self.need("{")
        while self.take("let"):
            name = self.name()
            self.skip_to("=")
            names[name] = self.expression()
        result = self.expression()
        self.need("}")
        return names, result


class Scope:
    """Names and their syntax trees. Each is worked out when it is used."""

    def __init__(self, tests, trees=(), values=()):
        self.tests, self.trees, self.values = tests, dict(trees), dict(values)

    def find(self, name):
        if name not in self.values:
            self.values[name] = self.work_out(self.trees[name]) if name in self.trees else self.tests.constant(name)
        return self.values[name]

    def work_out(self, tree):
        match tree:
            case "text", parts:
                return "".join(part if isinstance(part, str) else str(self.work_out(part)) for part in parts)
            case "number", value:
                return value
            case "name", name:
                return self.find(name)
            case "list", items:
                return [self.work_out(item) for item in items]
            case "if", condition, yes, no:
                return self.work_out(yes if self.work_out(condition) else no)
            case "field", value, name:
                return self.work_out(value)[name]
            case "method", value, name, given:
                return METHODS[name](self.work_out(value), *map(self.work_out, given))
            case "struct", _, fields:
                return self.fields(fields)
            case "variant", name, fields:
                if name == "None":
                    return None
                kind = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
                return kind if fields is None else {"kind": kind, **self.fields(fields)}
            case "call", "Some" | "Ok", [value]:
                return self.work_out(value)
            case "call", "+", [left, right]:
                return self.work_out(left) + self.work_out(right)
            case "call", "*", [left, right]:
                return self.work_out(left) * self.work_out(right)
            case "call", name, given:
                return self.tests.call(name, list(map(self.work_out, given)))
        raise AssertionError(tree)

    def fields(self, fields) -> dict:
        """A field that is written wins over the base, wherever the base stands. Then the base's own is not worked out."""
        written = {name: tree for name, tree in fields if name}
        base = {}
        for tree in (tree for name, tree in fields if name is None):
            match tree:
                case "method", ("name", name), "clone", [] if name in self.trees and self.trees[name][0] == "struct":
                    base = self.fields([(key, value) for key, value in self.trees[name][2] if key not in written])
                case _:
                    base = self.work_out(tree)
        return {**base, **{name: self.work_out(tree) for name, tree in written.items()}}


class Tests:
    """The files of the core's tests, as one namespace."""

    def __init__(self, *files: str):
        self.sources = [(CORE / file).read_text() for file in files]
        self.globals = {}

    def _find(self, pattern: str) -> Reader:
        for source in self.sources:
            if found := re.search(pattern, source, re.M):
                return Reader(source, found.end())
        raise LookupError(pattern)

    def constant(self, name: str):
        if name not in self.globals:
            self.globals[name] = Scope(self).work_out(self._find(rf"^const {name}: [^=]* = ").expression())
        return self.globals[name]

    def call(self, name: str, given: list):
        if name in BUILT_IN:
            return BUILT_IN[name](*given)
        reader = self._find(rf"^fn {name}\(")
        names = []
        while not reader.take(")"):
            reader.take("move")
            names.append(reader.name())
            while reader.token not in (",", ")"):
                reader.next()
            reader.take(",")
        while reader.token != "{":
            reader.next()
        trees, result = reader.body()
        return Scope(self, trees, zip(names, given, strict=True)).work_out(result)

    def row(self, name: str) -> dict:
        """The one case of this name, as a dict of the fields that it sets."""
        written = f"name: {json.dumps(name)}"
        source, = (source for source in self.sources if written in source)
        assert source.count(written) == 1, name
        start = source.rindex("\nfn ", 0, source.index(written))
        trees, result = Reader(source, source.index("{\n", start)).body()
        case, = (tree for tree in _structs([*trees.values(), result]) if ("name", ("text", [name])) in tree[2])
        return Scope(self, trees).work_out(case)


def _structs(tree):
    if isinstance(tree, (list, tuple)):
        if len(tree) == 3 and tree[0] == "struct":
            yield tree
        for part in tree:
            yield from _structs(part)
