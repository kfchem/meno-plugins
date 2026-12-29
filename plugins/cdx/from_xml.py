"""The XML form of the format (CDXML) into the model (model.py), by Python's own expat.

Nothing is fetched: the document type a file names is not opened, and a file that declares an entity of its own is
refused. A file that breaks off gives what was read before, and says where.
"""

from xml.parsers import expat

import decode
import tables
from model import DEEP_MOST, ITEMS_MOST, LETTERS_MOST, File, NotRead, Obj


class _Reader:
    def __init__(self):
        self.parser = p = expat.ParserCreate()
        p.buffer_text = True
        p.StartElementHandler = self.start
        p.EndElementHandler = self.end
        p.CharacterDataHandler = self.words
        p.EntityDeclHandler = self.entity
        p.SkippedEntityHandler = self.skipped
        self.file = None
        self.open = []
        self.items = 0
        # how deep in an object the published text does not list: it is passed over with all it holds; its name; and whether
        # it, or a thing in it, has a place on the page
        self.passing, self.passed, self.placed = 0, None, False

    def entity(self, *_):
        raise NotRead("The file declares an entity of its own, which is not read.")

    def skipped(self, *_):
        if self.file:
            self.file.damaged += 1

    def start(self, name, attributes):
        self.items += 1 + len(attributes)
        if self.items > ITEMS_MOST:
            raise NotRead(f"The file holds more than {ITEMS_MOST} things, the most that is read.")
        if self.file is None:
            if name != "CDXML":
                raise NotRead("The file is no CDXML document.")
        elif self.passing or name not in tables.OBJECTS:
            if not self.passing:
                self.passed, self.placed = name, False
            self.placed = self.placed or any(tables.attribute(given, name) in tables.PLACES for given in attributes)
            self.passing += 1
            return
        if len(self.open) >= DEEP_MOST:
            raise NotRead(f"The file holds things more than {DEEP_MOST} deep in one another, the most that is read.")
        made = Obj(name, where=f"line {self.parser.CurrentLineNumber}")
        if self.file is None:
            self.file = File(made)
        else:
            self.open[-1].children.append(made)
        self.open.append(made)
        self.properties(made, attributes)
        if name == "s":
            made.props["text"] = ""
        elif name == "color":
            self.colour(made)
        elif name == "font" and made.id is not None and made.get("name"):
            self.file.fonts[made.id] = made.props["name"]

    def properties(self, made, attributes):
        own = tables.ENTRIES.get(made.kind, {})
        for given, text in attributes.items():
            name = tables.attribute(given, made.kind) or given
            # (of one written twice, in letters of another case, the one written as the table has it is meant)
            if name != given and name in attributes:
                continue
            row = tables.PROPERTIES.get(name)
            kind = own.get(name) or (row and row.type)
            if kind is None:
                # (a namespace is XML's own)
                if not name.startswith("xml") and made.kind not in tables.SETTINGS_OF:
                    self.file.unknown_props[name] = self.file.unknown_props.get(name, 0) + 1
                continue
            try:
                value = decode.decode(kind, text)
            except (ValueError, OverflowError):
                self.file.damaged += 1
                made.unread.add(name)
                continue
            if name == "id":
                made.id = value
            else:
                made.props[name] = value

    def colour(self, made):
        rgb = tuple(made.get(c) for c in "rgb")
        # (0 and 1 are black and white, never written: the first written is 2. One that does not read keeps its number)
        n = 2 + sum(1 for c in self.open[-2].children if c.kind == "color") - 1 if len(self.open) > 1 else 2
        if all(v is not None and 0 <= v <= 1 for v in rgb):
            self.file.colours[n] = rgb

    def end(self, name):
        if self.passing:
            self.passing -= 1
            if not self.passing:
                self.say_passed()
        else:
            self.open.pop()

    def say_passed(self):
        """An object the published text does not list, passed over: named, where it has a place on the page."""
        if self.placed:
            self.file.unknown_objects[self.passed] = self.file.unknown_objects.get(self.passed, 0) + 1

    def words(self, text):
        if self.open and not self.passing and self.open[-1].kind == "s":
            self.open[-1].props["text"] += text


def read(text):
    """The file whose text is `text`, as the model has it; NotRead where it is no such file."""
    if len(text) > LETTERS_MOST:
        raise NotRead(f"The file is longer than {LETTERS_MOST} letters, the most that is read.")
    reader = _Reader()
    try:
        reader.parser.Parse(text.lstrip("\ufeff"), True)
    except expat.ExpatError as e:
        if reader.file is None:
            raise NotRead(f"The file is no XML that reads: line {e.lineno}.") from e
        reader.file.broken = f"line {e.lineno}"
        if reader.passing:
            reader.say_passed()
        for thing in reader.open:
            thing.cut = True
    except UnicodeEncodeError as e:
        raise NotRead("The file's text holds letters that are none.") from e
    return reader.file


def is_one(head):
    """Whether a file that starts with `head` is of this form: its first element says."""
    found = []

    def start(name, _):
        found.append(name)

    p = expat.ParserCreate()
    p.StartElementHandler = start
    try:
        p.Parse(head.lstrip("\ufeff"), False)
    except (expat.ExpatError, UnicodeEncodeError):
        pass
    return found[:1] == ["CDXML"]
