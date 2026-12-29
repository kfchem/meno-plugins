# CDXML drawings: what the plugin reads, and what it does not

The CDX plugin gives Meno the drawing in a CDXML file: its structures, words,
arrows and shapes, where the file puts them. Opened, dropped or pasted as a
file, the drawing is put down in the workspace's own style, its usual bond as
long as the workspace's, and Clean-up is not run. It writes no such file. CDX,
the same format in bytes, is not read yet.

It is an independent implementation, written from the format's published
specification alone (*CDX Format Specification*, published by CambridgeSoft),
and tested with files written by hand
(`tests/test_reader_cdx.py`). It uses Python alone, reads nothing but the text
it is sent, and reaches no network: the document type a file names is not
fetched, and a file that declares an entity of its own is refused.

The plugin converts and says what it left; it reads no chemistry into
anything. A label is given as its words, for Meno to read as a typed one.

## What becomes of what

| In the file | In Meno |
| --- | --- |
| The scale | one for the whole file: the median length of the bonds between unlabelled atoms, three of them at least; else the file's own bond length; else 14.4 points |
| An atom | its element, charge, isotope and radical; a list of elements as a list |
| An atom with a label | the label's words, which win over the atom's properties. A charge, isotope or radical that the words do not show is said |
| A bond | orders 1 to 4, dative, hydrogen, four kinds of query; wedges with the end they are narrow at; bold, hashed, dashed and wavy; the side of a double bond's second line; which of two crossing bonds is behind |
| A bond to several atoms | a bond to all of them, or to any one of them |
| Words | at the middle of their box, with bold, italic, raised and lowered letters, colours, typefaces, size and alignment |
| A line; a line with a head | a line; an arrow of its kind |
| Rectangles, ovals, pairs of brackets | the same shapes |
| "+" that a reaction step names | a plus sign |

**Said as read nearly:** aromatic, ionic and three-centre bonds and orders Meno
does not have (single bonds), hollow and wavy wedges, dotted lines, half and
hollow arrow heads, curly brackets, turned, underlined and outlined words,
words of several sizes.

**Said as left out:** curves, arcs, orbitals, symbols, single brackets, arrows of
the newer kind, pictures, spectra, tables, TLC plates, groups in brackets, the
structures behind abbreviations, alternative groups, enhanced stereo groups,
atom maps, atom numbers, query limits, and every page after the first. Things
and properties the specification does not list are passed over and named.

A structure with an atom that has no place is left out whole: without that atom
it would be another compound.

## Where the specification leaves something open

| What is not told | What the plugin does |
| --- | --- |
| Which of a line's two points its arrow head is at | takes it from the head and the tail where the file gives them, else from a reaction step, from what goes in to what comes out. Where neither tells, the arrow is drawn as a line, and it is said |
| How values that go together are written (a bond of either of two orders, a crossed-out arrow of another kind) | takes names apart by spaces, or the number |
| What an oval's two points are | draws the ellipse in the box between them, and says so |
| Where words stand whose box is not given | puts them about their place, a letter taken as half as wide as its size, and says so |
| What a later version of the format added | passes it over, and names it |
