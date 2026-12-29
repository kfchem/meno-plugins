"""What a drawing file holds, whichever form it was written in: objects, each with its properties and the objects in it.

The front end of each form (from_xml.py, from_bytes.py) fills this model; to_record.py reads it, and never the file.
"""

from dataclasses import dataclass, field

# How much a file may hold: more, and it is not read.
DEEP_MOST = 64
ITEMS_MOST = 2_000_000
LETTERS_MOST = 64 * 1024 * 1024


class NotRead(Exception):
    """The file cannot be read, in words for the person who opened it."""


@dataclass
class Obj:
    """One object: its kind, by its CDXML name; its id, none where it has none; its properties, by their CDXML names,
    decoded; the objects in it, in the file's order; and where it starts in the file, in words."""

    kind: str
    id: int | None = None
    props: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    where: str = ""
    # whether the file breaks off in it
    cut: bool = False
    # the names of its properties that do not read as their type: not told, and not to be taken for not there
    unread: set = field(default_factory=set)

    def get(self, name, default=None):
        return self.props.get(name, default)

    def of(self, *kinds):
        """The objects right in it of these kinds."""
        return [c for c in self.children if c.kind in kinds]

    def walk(self):
        """It and every object in it, at any depth."""
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class File:
    """A file as read: its document; its colours and typefaces; and what of it could not be read."""

    document: Obj
    # each colour's red, green and blue, 0 to 1, by the number a thing names it by
    colours: dict = field(default_factory=dict)
    # each typeface's name, by its id
    fonts: dict = field(default_factory=dict)
    # words for a file that breaks off ("line 12", "byte 340"), none for one read to its end
    broken: str | None = None
    # how many properties do not read as their type
    damaged: int = 0
    # how often each property the published text does not list is met, by its name; and each object it does not list that has
    # a place on the page, or holds a thing that has
    unknown_props: dict = field(default_factory=dict)
    unknown_objects: dict = field(default_factory=dict)
