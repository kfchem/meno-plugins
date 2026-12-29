"""The data types of the format, read from the text of an XML attribute, and from the bytes of a property.

Each decoder takes the text, or the bytes, and gives the value, the same from both, or raises ValueError where it is
none. In text, numbers are read as any form of the same number ("255", "255.0"); in bytes, whole ones are read at the
length they are given in, whatever length their type has.

(Not named types.py: Python's own module of that name is imported by the standard library, and a worker's folder
comes first where Python looks.)
"""

import math
import re
import struct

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


def points(text):
    """Places one after another, each its x and its y."""
    held = [number(p) for p in text.split()]
    if len(held) % 2:
        raise ValueError("a number without its other")
    return [list(p) for p in zip(held[::2], held[1::2])]


def object_id(text):
    v = integer(text)
    if v < 0:
        raise ValueError("not an id")
    # (an id of 0 is no id)
    return v or None


def ids(text):
    return [v for v in map(object_id, text.split()) if v is not None]


def pairs(text):
    """Ids two by two; none for an id of 0, so that the others keep their places."""
    return _two_by_two([object_id(p) for p in text.split()])


def _two_by_two(held):
    if len(held) % 2:
        raise ValueError("an id without its other")
    return list(zip(held[::2], held[1::2]))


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


def one_of(names, by_number):
    """A named value, given as its name, or as its number."""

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
            out |= _bits(integer(part), names)
        return frozenset(n for n in out if names[n])

    return read


def _bits(number, names):
    """The names whose bits are set in a number; ValueError where another bit is."""
    out = frozenset(name for name, bit in names.items() if number & bit)
    if number & ~sum(names.values()):
        _no(str(number))
    return out


def orders(text):
    """A bond's order: the names in it, more than one where the bond may be any of them."""
    out = frozenset(p if p in tables.BOND_ORDERS else f"{number(p):g}" for p in text.split())
    if not out or not out <= tables.BOND_ORDERS:
        _no(text)
    return out


def picture(text):
    """A picture's bytes, two hexadecimal digits each; none where the text is not that. (It is no value of the drawing
    that does not read, but a picture: it is said as one.)"""
    try:
        return bytes.fromhex(text)
    except ValueError:
        return None


def _no(text):
    raise ValueError(f"not a value of it: {text[:40]}")


DECODERS = {
    "string": str,
    "number": number,
    "integer": integer,
    "id": object_id,
    "ids": ids,
    "pairs": pairs,
    "point": numbers(2),
    "point3": numbers(3),
    "rectangle": numbers(4),
    "points": points,
    "yes-no": yes_no,
    "elements": elements,
    "orders": orders,
    "picture": picture,
    # (whether there is any of it is all that is asked)
    "held": lambda text: bool(text.strip()),
    **{f"one:{name}": one_of(values, tables.NAMED[name]) for name, values in tables.ONE_OF.items()},
    **{f"some:{name}": some_of(values) for name, values in tables.SOME_OF.items()},
}


def decode(kind, text):
    """`text` as a value of the type `kind`."""
    return DECODERS[kind](text)


# The form in bytes, its lowest byte first.


def whole(signed):
    def read(data):
        if len(data) not in (1, 2, 4):
            raise ValueError("not the length of a whole number")
        return int.from_bytes(data, "little", signed=signed)

    return read


signed, unsigned = whole(True), whole(False)


def double(data):
    v = struct.unpack("<d", data)[0] if len(data) == 8 else math.nan
    return v if math.isfinite(v) else _no("a number")


def coordinates(*order):
    """Numbers held in 65536ths, four bytes each: `order` says which of them comes where in the value."""

    def read(data):
        if len(data) != 4 * len(order):
            raise ValueError(f"not {len(order)} numbers")
        held = [v / 65536 for v in struct.unpack(f"<{len(order)}i", data)]
        return [held[n] for n in order]

    return read


def id_list(data):
    if len(data) % 4:
        raise ValueError("not ids")
    return [v for (v,) in struct.iter_unpack("<I", data) if v]


def counted(data):
    """What follows a count of two bytes, and the count, below 0 for a list of what is not meant."""
    if len(data) < 2:
        raise ValueError("no count")
    return int.from_bytes(data[:2], "little", signed=True), data[2:]


def counted_points(data):
    count, rest = counted(data)
    # (a count of these is never below 0; each is held as a point is, down the page first)
    if len(rest) != 8 * (count & 0xFFFF):
        raise ValueError("not as many points as it says")
    return [[x / 65536, y / 65536] for y, x in struct.iter_unpack("<2i", rest)]


def counted_ids(data):
    count, rest = counted(data)
    # (a count of these is never below 0)
    if len(rest) != 4 * (count & 0xFFFF):
        raise ValueError("not as many ids as it says")
    return id_list(rest)


def element_list(data):
    count, rest = counted(data)
    if not count or len(rest) != 2 * abs(count):
        raise ValueError("not as many elements as it says")
    return {"not": count < 0, "symbols": [tables.symbol(n) for (n,) in struct.iter_unpack("<H", rest)]}


def order_bits(data):
    """A bond's order; none, where every bit is set, which says that it is not told."""
    number = unsigned(data)
    if len(data) > 1 and number == (1 << 8 * len(data)) - 1:
        return None
    if not number:
        _no("0")
    return _bits(number, {name: 1 << n for n, name in enumerate(tables.BOND_ORDER_BITS)})


def styled(data):
    """A text's pieces, each `(style, bytes)`: the style a dict of its font, face, size and color, none where it has
    none; and whether its styles read. Where they do not, its words are one piece without a style."""
    if len(data) < 2:
        raise ValueError("no count of its styles")
    count = int.from_bytes(data[:2], "little")
    words = data[2 + 10 * count:]
    if len(data) < 2 + 10 * count:
        raise ValueError("fewer styles than it says")
    held = list(struct.iter_unpack("<5H", data[2:2 + 10 * count]))
    starts = [h[0] for h in held]
    if starts != sorted(starts) or starts and starts[-1] > len(words):
        return [(None, words)], False
    out = [(None, words[:starts[0] if starts else len(words)])]
    for (start, *style), end in zip(held, [*starts[1:], len(words)]):
        out.append((style_of(style), words[start:end]))
    return [(style, piece) for style, piece in out if piece], True


def style_of(held):
    font, face, size, color = held
    return {"font": font, "face": face, "size": size / 20, "color": color}


def letters(data, charset=None):
    """The words of these bytes, and whether they are surely those: they are read as ISO 8859-1, the one character set
    whose number is told, and which a text without a typeface is in. A byte that is no letter there is shown as one
    that does not read. Bytes below 128 alone are taken to read the same in every set: words of them are sure,
    whatever the set of their typeface."""
    words = re.sub("[\x80-\x9f]", "\ufffd", data.decode("latin-1"))
    return words, data.isascii() or (charset in (None, tables.LATIN) and "\ufffd" not in words)


def colours(data):
    """The colours of a table, each its red, green and blue from 0 to 1, and whether there are as many as it says."""
    count, rest = counted(data)
    held = [tuple(v / 65535 for v in c) for c in struct.iter_unpack("<3H", rest[: len(rest) // 6 * 6])]
    return held[: count & 0xFFFF], len(rest) == 6 * (count & 0xFFFF)


def typefaces(data):
    """The typefaces of a table, each its id, character set and name in bytes, and whether they are as many as it
    says."""
    if len(data) < 4:
        raise ValueError("no count of its typefaces")
    out, at = [], 4
    for _ in range(int.from_bytes(data[2:4], "little")):
        if at + 6 > len(data):
            return out, False
        i, charset, length = struct.unpack_from("<3H", data, at)
        at += 6 + length
        if at > len(data):
            return out, False
        out.append((i, charset, data[at - length:at]))
    return out, at == len(data)


def _named_by(names):
    return lambda data: names[n] if (n := signed(data)) in names else _no(str(n))


BYTES = {
    "words": lambda data: letters(b"".join(piece for _, piece in styled(data)[0]))[0],
    "integer": signed,
    "unsigned": unsigned,
    "integer-text": lambda data: str(signed(data)),
    "unsigned-text": lambda data: str(unsigned(data)),
    "twentieths": lambda data: signed(data) / 20,
    "tenths": lambda data: signed(data) / 10,
    "double": double,
    "coordinate": lambda data: coordinates(0)(data)[0],
    # (down the page first, then along it; of three, along it, down it and out of it; top, left, bottom, right)
    "point": coordinates(1, 0),
    "point3": coordinates(0, 1, 2),
    "rectangle": coordinates(1, 0, 3, 2),
    "points": counted_points,
    # (one whose presence is all it says has no bytes, whatever it holds)
    "present": lambda _: True,
    "yes-no": lambda data: signed(data) != 0,
    "id": lambda data: unsigned(data) or None,
    "ids": id_list,
    "pairs": lambda data: _two_by_two([v or None for (v,) in struct.iter_unpack("<I", data)]) if len(data) % 4 == 0 else _no("ids"),
    "counted-ids": counted_ids,
    "elements": element_list,
    # (how many names: that there are any is all that is asked)
    "names": lambda data: str(abs(counted(data)[0])),
    "orders": order_bits,
    "picture": lambda data: data,
    "held": lambda data: len(data) > 0,
    **{f"one:{name}": _named_by(names) for name, names in tables.NAMED.items()},
    **{f"some:{name}": lambda data, names=names: _bits(unsigned(data), names) for name, names in tables.SOME_OF.items()},
}


def decode_bytes(kind, data):
    """`data` as a value of the type `kind`; none where it says that nothing is told."""
    return BYTES[kind](data)
