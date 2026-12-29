"""The data types of the format, read from the text of an XML attribute.

Each decoder takes the attribute's text and gives its value, or raises ValueError where it is none. Numbers are read
as any form of the same number ("255", "255.0"). The other form of the file, in bytes, will have its decoders here
beside these.

(Not named types.py: Python's own module of that name is imported by the standard library, and a worker's folder
comes first where Python looks.)
"""

import math

import tables


def number(text):
    v = float(text)
    if not math.isfinite(v):
        raise ValueError("not a number")
    return v


def integer(text):
    v = number(text)
    if v != int(v):
        raise ValueError("not a whole number")
    return int(v)


def numbers(count):
    def read(text):
        out = [number(p) for p in text.split()]
        if len(out) != count:
            raise ValueError(f"not {count} numbers")
        return out

    return read


def object_id(text):
    v = integer(text)
    if v < 0:
        raise ValueError("not an id")
    # (an id of 0 is no id)
    return v or None


def ids(text):
    return [v for v in map(object_id, text.split()) if v is not None]


def yes_no(text):
    if text not in ("yes", "no"):
        raise ValueError("neither yes nor no")
    return text == "yes"


def elements(text):
    """A list of elements: whether it is of those not meant, and each one's symbol."""
    parts = text.split()
    refused = bool(parts) and parts[0] == "NOT"
    symbols = [tables.symbol(integer(p)) for p in parts[1 if refused else 0:]]
    if not symbols:
        raise ValueError("no element")
    return {"not": refused, "symbols": symbols}


def one_of(names):
    """A named value, given as its name, or as its number."""
    by_number = {n: name for name, n in names.items()}

    def read(text):
        if text in names:
            return text
        return by_number[integer(text)] if integer(text) in by_number else _no(text)

    return read


def some_of(names):
    """Named values that go together, each a bit of a number: the names given, apart by spaces, or the number."""

    def read(text):
        out = set()
        for part in text.split():
            if part in names:
                out.add(part)
                continue
            left = integer(part)
            for name, bit in names.items():
                if bit and left & bit:
                    out.add(name)
                    left &= ~bit
            if left:
                _no(text)
        return frozenset(n for n in out if names[n])

    return read


def orders(text):
    """A bond's order: the names in it, more than one where the bond may be any of them."""
    out = frozenset(p if p in tables.BOND_ORDERS else f"{number(p):g}" for p in text.split())
    if not out or not out <= tables.BOND_ORDERS:
        _no(text)
    return out


def _no(text):
    raise ValueError(f"not a value of it: {text[:40]}")


DECODERS = {
    "string": str,
    "number": number,
    "integer": integer,
    "id": object_id,
    "ids": ids,
    "point": numbers(2),
    "point3": numbers(3),
    "rectangle": numbers(4),
    "yes-no": yes_no,
    "elements": elements,
    "orders": orders,
    **{f"one:{name}": one_of(values) for name, values in tables.ONE_OF.items()},
    **{f"some:{name}": some_of(values) for name, values in tables.SOME_OF.items()},
}


def decode(kind, text):
    """`text` as a value of the type `kind`."""
    return DECODERS[kind](text)
