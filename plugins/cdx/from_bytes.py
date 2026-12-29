"""The form of the format in bytes (CDX) into the model (model.py).

A file is a header and then items, each told by a tag of two bytes: an object, with an id and the items in it up to an
end mark, or a property, with its length and its bytes. Lengths are the file's own, so an item that is not listed is
passed over whole, unless what it holds says that it is an arrow; none is trusted past the file's end. A file that
breaks off gives what was read before, and says where: at which byte, the first of the file being byte 0.
"""

import decode
import tables
from model import DEEP_MOST, ITEMS_MOST, LETTERS_MOST, File, NotRead, Obj

SIGNATURE = b"VjCD0100"
# (the signature, and 20 bytes that are passed over, but for the tag and the id of the document where the last six are those)
HEADER = 28
DOCUMENT_TAG = 0x8000
END = b"\0\0"
# what is kept of a file that breaks off in it: what it held by then. Of any other object the part that is missing may
# be what it is - an atom's element, a bond's order - so it is left with the rest of the file
HOLDERS = ("CDXML", "page", "group", "fragment", "scheme", "step")
# what an object holds, a bit each: an arrow's head place and its tail place, and any place on the page, its own or that of
# a thing in it
HEAD, TAIL, PLACED = 1, 2, 4


class _Reader:
    def __init__(self, data):
        self.data = data
        self.file = None
        # the objects not ended yet, each with the byte it starts at
        self.open = []
        self.items = 0
        # how deep in an object the published text does not list: it is passed over with all it holds
        self.passing = 0
        # words and typefaces wait for the end: a table may stand after what names its entries
        self.words = []
        self.charsets = {}
        # the styles that hold several settings in one value, by the object they are on
        self.styles = []
        # what each object that was looked into holds, by the byte it starts at
        self.held = {}

    def number(self, at, length):
        """The whole number of `length` bytes at `at`; none where the file ends before it does."""
        held = self.data[at:at + length]
        return int.from_bytes(held, "little") if len(held) == length else None

    def begin(self):
        """The document, where its own tag is not what follows the header: its tag stands in the header's last six bytes,
        or nowhere, and what follows is in it. (With no tag at all, what follows must be a thing the format lists.)"""
        tag = self.number(HEADER, 2)
        if tag is None or tag == DOCUMENT_TAG:
            return
        start = HEADER - 6
        if self.number(start, 2) != DOCUMENT_TAG:
            start = HEADER
            if not tables.is_listed(tag):
                raise NotRead("The file is no CDX document.")
        self.object(DOCUMENT_TAG, self.number(start + 2, 4) if start < HEADER else 0, start)

    def read(self):
        at = HEADER
        self.begin()
        # (after the end of a document whose own tag is the first item there is the file's; else the one may be the other)
        both = self.file is None
        while at is not None and (self.file is None or self.open):
            at = self.item(at)
        if at is not None and (rest := self.data[at:at + 2]) != END and (both or rest):
            self.broken(at)
        self.finish()
        return self.file

    def item(self, start):
        """Reads the item at `start`, and gives where the next one is; none where the file breaks off in it."""
        tag, at = self.number(start, 2), start + 2
        if tag is None:
            return self.broken(start)
        if self.file is None and tag != DOCUMENT_TAG:
            raise NotRead("The file is no CDX document.")
        if tag == 0:
            if self.passing:
                self.passing -= 1
            else:
                self.open.pop()
            return at
        self.items += 1
        if self.items > ITEMS_MOST:
            raise NotRead(f"The file holds more than {ITEMS_MOST} things, the most that is read.")
        if tag & 0x8000:
            i = self.number(at, 4)
            if i is None:
                return self.broken(start)
            self.object(tag, i, start)
            return at + 4
        begin, end = self.span(start)
        if end is None:
            return self.broken(start)
        if not self.passing:
            # (a picture's bytes stay where they are: they are not held twice)
            held = memoryview(self.data) if tables.PROPERTY_TAGS.get(tag) in tables.PICTURES else self.data
            self.property(tag, held[begin:end])
        return end

    def span(self, start):
        """Where the bytes of the property at `start` begin and end; no end where the file ends before they do."""
        length, begin = self.number(start + 2, 2), start + 4
        if length == 0xFFFF:
            length, begin = self.number(begin, 4), begin + 4
        return begin, None if length is None or begin + length > len(self.data) else begin + length

    def look(self, start):
        """What the object at `start` holds (HEAD, TAIL, PLACED). One look finds it for every object in it too; of one the
        file breaks off in, it is what it held by then."""
        if start not in self.held:
            open, at = [start], start + 6
            self.held[start] = 0
            # (a file of more items than these is not read)
            for _ in range(ITEMS_MOST):
                tag, more = self.number(at, 2), at + 6
                if tag == 0:
                    self.shut(open)
                    more = at + 2
                elif tag is not None and tag & 0x8000:
                    open.append(at)
                    self.held[at] = 0
                elif tag is not None:
                    begin, more = self.span(at)
                    if more is not None:
                        self.held[open[-1]] |= self.place_in(tag, begin, more)
                if tag is None or more is None or not open:
                    break
                at = more
            while open:
                self.shut(open)
        return self.held[start]

    def shut(self, open):
        """The last of the objects not ended yet, ended: what has a place in it has one in the object round it."""
        placed = self.held[open.pop()] & PLACED
        if open:
            self.held[open[-1]] |= placed

    def place_in(self, tag, begin, end):
        """What a property says of a place. (An arrow's end is one only where it reads.)"""
        name = tables.PROPERTY_TAGS.get(tag)
        if name not in tables.PLACES:
            return 0
        end_of = {"Head3D": HEAD, "Tail3D": TAIL}.get(name, 0)
        if end_of:
            try:
                decode.decode_bytes(tables.PROPERTIES[name].type, self.data[begin:end])
            except ValueError:
                end_of = 0
        return PLACED | end_of

    def broken(self, at):
        if self.file is None:
            raise NotRead(f"The file breaks off at byte {at}, before a page of it.")
        for n, (thing, start) in enumerate(self.open):
            if thing.kind not in HOLDERS:
                self.open[n - 1][0].children.pop()
                at = start
                break
        self.file.broken = f"byte {at}"

    def object(self, tag, i, start):
        name = tables.OBJECT_TAGS.get(tag)
        if not self.passing and (name is None or name in tables.NOT_READ):
            held = self.look(start)
            # (where an arrow is not read, it is not taken for one: nothing would be said of it)
            if held & HEAD and held & TAIL and self.open[-1][0].kind in tables.OPENED:
                name = "arrow"
            elif name is None and held & PLACED:
                self.unknown(self.file.unknown_objects, tag)
        if self.passing or name is None:
            self.passing += 1
            return
        if len(self.open) >= DEEP_MOST:
            raise NotRead(f"The file holds things more than {DEEP_MOST} deep in one another, the most that is read.")
        made = Obj(name, i or None, where=f"byte {start}")
        if self.file is None:
            self.file = File(made)
        else:
            self.open[-1][0].children.append(made)
        self.open.append((made, start))

    def unknown(self, met, tag):
        name = f"0x{tag:04X}"
        met[name] = met.get(name, 0) + 1

    def property(self, tag, data):
        made = self.open[-1][0]
        try:
            if tag == tables.WORDS_TAG:
                self.words.append((made, data))
            elif tag in (tables.LABEL_STYLE_TAG, tables.CAPTION_STYLE_TAG):
                self.style(made, "Label" if tag == tables.LABEL_STYLE_TAG else "Caption", data)
            elif tag == tables.COLOURS_TAG:
                self.colours(data)
            elif tag == tables.FONTS_TAG:
                self.typefaces(data)
            elif tag != tables.POINTS_TAG:
                self.value(made, tag, data)
        except ValueError:
            self.file.damaged += 1

    def value(self, made, tag, data):
        name = tables.PROPERTY_TAGS.get(tag)
        if name is None:
            if made.kind not in tables.SETTINGS_OF:
                self.unknown(self.file.unknown_props, tag)
            return
        row = tables.PROPERTIES[name]
        # (what nothing is said of is not looked into)
        if row.then == "quiet":
            return
        value = decode.decode_bytes(tables.IN_BYTES.get(name, row.type), data)
        if value is not None:
            made.props[name] = value

    def style(self, made, whose, data):
        if len(data) != 8:
            raise ValueError("not a style")
        held = [int.from_bytes(data[n:n + 2], "little") for n in range(0, 8, 2)]
        # (one with every bit set is not told here; and the colour is the drawing's style, of which nothing is said)
        style = decode.style_of(held)
        told = {f"{whose}{key.capitalize()}": style[key] for key, v in zip(("font", "face", "size"), held) if v != 0xFFFF}
        self.styles.append((made, told))

    def colours(self, data):
        held, right = decode.colours(data)
        self.file.damaged += not right
        # (0 and 1 are black and white, never written: the first written is 2)
        self.file.colours.update(enumerate(held, 2))

    def typefaces(self, data):
        held, right = decode.typefaces(data)
        self.file.damaged += not right
        for i, charset, name in held:
            self.charsets[i] = charset
            words, sure = decode.letters(name, charset)
            # (a name is asked for by its letters, so one of letters not known is none)
            self.file.fonts[i] = words if sure or name.isascii() else "\ufffd"

    def finish(self):
        for made, told in self.styles:
            # (a setting written by itself is the one that is meant)
            made.props.update({name: v for name, v in told.items() if name not in made.props})
        for made, data in self.words:
            try:
                pieces, right = decode.styled(data)
            except ValueError:
                self.file.damaged += 1
                continue
            self.file.damaged += not right
            for style, piece in pieces:
                words, sure = decode.letters(piece, self.charsets.get(style["font"]) if style else None)
                made.children.append(Obj("s", props={**(style or {}), "text": words, **({} if sure or not words.strip() else {"unsure": True})}, where=made.where))


def read(data):
    """The file whose bytes are `data`, as the model has it; NotRead where it is no such file."""
    if len(data) > LETTERS_MOST:
        raise NotRead(f"The file is longer than {LETTERS_MOST} bytes, the most that is read.")
    if not is_one(data):
        raise NotRead("The file is no CDX document.")
    return _Reader(data).read()


def is_one(head):
    """Whether a file that starts with `head` is of this form: its signature says."""
    return head.startswith(SIGNATURE)
