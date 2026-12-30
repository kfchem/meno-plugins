# CDX and CDXML drawings: what the plugin reads, and what it does not

The CDX plugin gives Meno the drawing in a CDX file, or in a CDXML file, the
same format written in XML. Both forms of a drawing give the same: its
structures, words, arrows, curves, shapes and pictures, where the file puts
them.
Opened, dropped or pasted as a file, the drawing is put down in the workspace's
own style, its usual bond as long as the workspace's, and Clean-up is not run.
It writes no such file.

It is an independent implementation, written from the format's published
specification (*CDX Format Specification*, published by CambridgeSoft),
and tested with files written by hand
(`tests/test_reader_cdx.py`, `tests/test_reader_cdx_bytes.py`). It uses Python
alone, reads nothing but the text or the bytes it is sent, and reaches no
network: the document type a file names is not fetched, and a file that declares
an entity of its own is refused.

The plugin converts and says what it left; it reads no chemistry into
anything. A label is given as its words, for Meno to read as a typed one.

## The two forms

A CDX file is told by its first eight bytes, a CDXML file by its document type
or its first element. Each has a front end of its own (`from_bytes.py`,
`from_xml.py`); both fill one model, and one walk (`to_record.py`) turns that
into the drawing, so what is read, and what is said, does not depend on the
form.

Of a CDX file:

- What follows the first 28 bytes is in the document, whether or not the
  document's own tag comes first there: the specification's text has it there, its
  examples do not.
- Every item says how long it is, so one the specification does not list, a
  user's own among them, is passed over whole; a thing is named by its number
  ("thing named 0xC001").
- A thing is an arrow by what it holds, whatever its number: where that is not
  listed, or is that of a kind not read here, and the thing holds both the place of
  an arrow's head and that of its tail, it is read as an arrow, and all else it
  holds as an arrow's. That is so wherever an arrow is read: on a page, and in a
  group, a structure, a scheme or a step of one, a graphic or a group of
  alternatives.
- A whole number is read at the length the file gives it, and every length is
  held to the file's end.
- A file that breaks off gives what stands before that, and says from which byte
  the rest is missing (the first is byte 0). An atom, bond, text or graphic it
  breaks off in is left out with the rest: without its last properties it could
  be another one.
- Words are read by the character set of their typeface.

## What becomes of what

| In the file | In Meno |
| --- | --- |
| Pages | all of them, one under another: each as the file has it, its left edge kept, three usual bonds below what is on the one before. A page with nothing on it takes no room |
| The scale | one for the whole file: the median length of the bonds between unlabelled atoms, three of them at least; else the file's own bond length; else 14.4 points |
| An atom | its element, charge, isotope, radical and the number of hydrogens the file states for it; a list of elements as a list |
| An atom's group of enhanced stereo | the same group: absolute, or one of the numbered *or* and *and* groups (none given is the first). A letter for the configuration is neither read nor shown |
| An atom with a label | the label's words, which win over the atom's properties. A charge, isotope or radical that the words do not show is said; not a charge that the atoms of the structure behind the label have between them |
| A label that holds R and a number beside other letters | the label, with `^` before the number where the file raises it straight after the R: `R^2N`, as Meno writes the number of an R atom there, and draws it raised (Meno's docs/PLUGINS.md, *An R atom's number in a label*). A figure that is not raised is a count, and stays as it is; one raised with a sign after it is a charge. Raised figures with lowered ones straight behind them stay as they are too, and that is said |
| A point with no label that is no atom of an element | a question mark, or `*` where it stands for several atoms or is where an alternative is joined to the rest. A charge, isotope or radical the file gives it is said |
| The structure behind a label (*Labels that stand for a structure*, below) | the label, with that structure behind it |
| An atom that stands for a named group of alternatives (*Groups of alternatives*, below) | Meno's R atom where the name is the letter R and a number from 1 to 999; else its label |
| A named group of alternatives (R1 is one of these) | its name in words, and its structures, each where the file has it |
| A bond | orders 1 to 4, aromatic (Meno gives the ring its single and double bonds, and says so where it cannot), dative, hydrogen, four kinds of query; wedges with the end they are narrow at; bold, hashed, dashed and wavy; the side of a double bond's second line where it was put there by hand; which of two crossing bonds is behind, by the depths the file gives them (none given is 0) |
| A bond to several atoms | a bond to all of them, or to any one of them |
| The side a label runs to, where the file gives it | the label's side: one aligned at its left end runs to the right, one aligned at its right end to the left; above and below as they are. One aligned automatically, in the middle or as is best gives none. Meno draws a side only where it can (Meno's docs/EDITOR-2D.md, *A label's side, set by hand*) |
| Words | set to the left, or automatically: beginning where the file begins them, at the left end of their first line's baseline. Set another way, or turned: at the middle of their box. With bold, italic, raised and lowered letters (in letters the file says are a formula, the digits after a letter or a closing bracket), colours, typefaces, size and alignment |
| A line; a line with a head | a line; an arrow of its kind, with its head at the first of the line's two points, or as the head and tail say that the file gives besides |
| An arrow of the newer kind, an object of its own | by the heads it is given: an arrow from its tail to its head, one the other way where the head is at its tail alone, one with two heads, or a line where it has none; dashed or heavy as its line is, or a dipole's. Half a head is a whole one, and said. What else it may be is said (*Where the specification leaves something open*, below). One the file gives as a line with a head as well is drawn once, of the kind the line tells; where the line tells no head, with the heads of the newer form. The two are one where the line names the arrow as its newer form, or where they have the same two ends, either way round and each within a hundredth of a point: one line is then one arrow's, and where that line tells no head it stays a line, unless the arrow tells one, or is a dipole's, or may have a cross or a shaft of two lines. Lines with the same ends and no arrow there stay as many as they are |
| A curve with no head (*Curves*, below) | a stroke of a pen, Meno's handwriting, along it |
| A curve with a head; an arc with one, where the file gives both its ends | a curved arrow, given to Meno as a line with its heads: Meno ties its ends to the atoms and bonds under them, or leaves it out and says so |
| Rectangles, circles, pairs of brackets | the same shapes |
| Pairs of atoms a reaction step says are one | one atom-map number for each such atom, the same from step to step |
| A group in brackets (*Groups in brackets*, below) | what the file says of it - a repeat unit, a part there three times, a component of a mixture - with its count; and its brackets, a pair or two single ones that make one, round the atoms the group holds |
| "+" that a reaction step names | a plus sign; where the file gives words no box, at about its place, and said |
| A symbol that is a letter: a dagger, a double dagger, a plus or a minus sign (*Symbols*, below) | words of that one letter, their middle at the symbol's |
| A picture held as PNG or JPEG (*Pictures*, below) | that picture, its middle and its size those of its box |

**Said as read nearly:** ionic and three-centre bonds and orders Meno does not
have (single bonds), wedges and wavy lines on aromatic bonds (plain bonds),
hollow and wavy wedges, dotted lines, half and hollow arrow heads, arrows of the
newer kind (plain arrows), curves with no head (handwriting), bold curved arrows (of the usual width), curly brackets,
coloured brackets of a group (of the usual colour), its hidden brackets (seen), groups whose count
the file does not give (with no count), groups in brackets that cannot be handed over (plain
brackets: the count, the label and the use are not kept),
turned, underlined and outlined words, words of several sizes, words of several
lines, or wrapped to a width, that are set above, below or as is best (set to the
left), words and plus signs whose place is estimated for want of a box, a number
raised behind an R with lowered figures behind it (lowered), symbols that are a letter, groups of
alternatives (separate structures), and in a CDX file
words that hold a letter beyond the basic Latin ones in a character set the
specification gives no number for.

**Said as left out:** curves that are filled, shaded or doubled, or whose points
do not make whole pieces, arcs, curved arrows that are an arc whose ends the file
does not give or an arrow of the newer kind, curves behind a label, orbitals,
ovals that are no circles, symbols that are no letter, single brackets of no group that is handed over, arrows whose ends
the file does not give, pictures that are not PNG or JPEG, spectra, tables,
TLC plates, how the units of a ladder polymer are turned, groups in brackets that say no more and
whose brackets are not drawn, the alternatives that
an atom holds behind its label, groups of alternatives of which no structure is
drawn, a molecule's marks as racemic,
absolute or relative, enhanced stereo groups with a number that is not 1 to 9999,
hydrogens shown as a dot or a dash, a stated number of hydrogens over 20, atom
numbers and query limits. Things the specification does not list are passed over,
and named where they have a place on the page, or hold a thing that has: a point, a
box or its corners, the places of an arrow or a curve, a frame, or how far a tag
stands from its thing. One with none of these shows nothing, and nothing is said.
Properties it does not list are settings: they are said together, as one, for how
many kinds of them there are, beside something else that is said and never alone,
and those of the document, a page and the tables of colours and typefaces not at all. What is left out or damaged is said first, then
what is there in another look, and the settings last.

An atom has one map number in Meno. Where the pairs a file states cannot be told by
one - two atoms become a third, and one of them a fourth as well - or one of a
pair is no atom of the drawing, the pairs are left out, counted and said.

A number of hydrogens stated on an atom whose label is more than an element's
symbol, or on a query atom, is passed over without a word: the label writes its
own, and nothing of the drawing is lacking.

A file of more than 20000 atoms, 40000 bonds or 10000 of another kind of thing is
refused: a drawing in Meno holds no more. A curve that would take the drawing's
handwriting past 200000 points, or needs more than 100000 itself, is left out
and said.

A structure with an atom that has no place is left out whole: without that atom
it would be another compound.

A drawing in Meno goes 5000 units from its middle and no further, some 2800 usual
bonds. Where a page is larger, what is too far from the thing in the midst of the
others is left out, a structure whole, and said; the rest is kept. A structure with
one atom that far from its others is left out so too, for without that atom it would
be another compound, and is said as one with atoms too far apart. A page that
would end lower than a drawing goes is left out and said too. Where nothing is
left, the file is refused in words.

## Labels that stand for a structure

A label may hold the structure it stands for: atoms, bonds, and points that say
where the bonds to the label go. That is what the file says, not what the
label's letters are read as, and it is passed on as it is: each atom at its
place from the label, and for each bond to the label the atom it goes to.

- With one way out, that is where the bond goes. With several, to different
  atoms, the file gives two orders, of the label's bonds and of the ways out,
  and they go together one by one.
- A label inside such a structure that holds a structure of its own is replaced
  by it, to eight deep.
- What is said of an atom or a bond in there is said on the label. Colours, the
  weight of letters, a label's side and the side of a double bond's second line are
  the look of what is not drawn, and are passed over; a hashed bond is a plain one, and
  said.

The label is kept alone, and its structure said as left out, where the file does
not tell the structure whole or a drawing in Meno has no place for it: no way
out at all, several without both orders, another number of them than of bonds,
a way out drawn as a wedge, wavy or dashed where the bond to the label is not
drawn so (a plain, bold or hashed line says nothing of either end: the bond on
the page counts), or with an order that is not the bond's, a dative bond, a bond to several atoms at once, an atom with no place, several
structures behind one label, or more than 500 atoms.

## Groups of alternatives

A file may name a group of alternatives - R1, say - in two places: on an atom that
stands for it, and on a box that holds the name and the structures it may be. Meno
has an atom for the first, and no place for the second: which structures R1 may be
is not kept, and the group is said as separate structures, with the mark on its
name.

| In the file | What becomes of it |
| --- | --- |
| an atom the file says stands for a named group | R and a number from 1 to 999, and nothing else: Meno's R atom of that number. Any other name (R', Ra, G, R01): a label |
| an atom the file says is the generic group R | the same: with a number from 1 to 999 after it, Meno's R atom of that number |
| an atom of another type whose label is R1 | a label: what a label means is not worked out here |
| the name of a box | words, where the file has them; those with no place of their own in the middle of the frame the file gives for the name; with no such frame half a usual bond above the topmost of the structures, and said as words at about their place |
| each structure of a box, those in groups in it too | a structure, where the file has it |
| the points where such a structure is joined to the rest, one or more | an atom `*`, of no element, where the file has the point, with its bond: Meno's open end |
| which box an atom names, how many ways out a box says its structures have, in which order the file has those, and the lines of the box | nothing: the drawing is the same with and without them, and a number that is not that of the structures is not put right |
| a box with no name | its structures, and said |
| a box with no structure that is drawn | its name, and the group said as left out |
| an atom that holds its alternatives itself, behind its label | its label; the alternatives, which have no place on the page, are left out and counted |

## Symbols

| The symbol | What becomes of it |
| --- | --- |
| dagger, double dagger, plus, minus | words of one letter (U+2020, U+2021, "+", U+2212) in the symbol's colour, and said as nearly |
| plus or minus in a circle | left out, and said: the typefaces that come with Meno do not have these letters (U+2295, U+2296) |
| electron, lone pair (as two dots or as a bar, and a symbol of no type given), radical cation, radical anion | left out, and said: the file does not say here which atom it belongs to, and the nearest one would be a guess |
| racemic, absolute, relative | left out, and said: a drawing in Meno has no such mark |
| any that the file says stands for a property of another thing | left out, and said: an atom's charge is read from the atom, and its sign would be there twice |
| a plus that a reaction step names | a plus sign |

The letter has the size of words that are given none. The file tells a symbol's
size by a second point, and not how a letter's size follows from it, so that size
is not kept. A plus or a minus that is an atom's charge, but that the file does
not mark as one, is put down as a letter beside the atom's own charge.

## Curves

A curve's points are read as a chain of cubic pieces, each given by four of them:
where it begins, two that say which way it leaves and comes in, and where it ends,
which is where the next one begins. So a curve of n pieces has 3n + 1 points.
Points in threes, 3n of them for n at least 2, are the n places the curve goes
through, each between the point it comes in by and the one it leaves by. That is the
same chain, of n - 1 pieces, with a point more at each end, which no piece takes; a
closed curve goes back to its first place by those two. One with any other number is
left out and said, not drawn some other way.

| The curve | What becomes of it |
| --- | --- |
| has no head | a stroke of a pen along it, in its colour, and said as nearly: Meno has no curve, and a stroke's ends are tapered |
| is bold | the same, in the pen's second width, 1.5 points (`width` 1); any other is as wide as the drawing's bonds (`width` 0) |
| is dashed | the same, unbroken, and said as a dashed curve |
| is closed | the same, back to its first point: straight, or, its points being in threes, by the two at the ends |
| is filled, shaded or doubled | left out, and said: a stroke would be another thing |
| has no head by its type, but a value in one of the newer properties of a head or a fill | a stroke, and said as a curve that may have a head or a fill |
| has a head at its end, at its start or at both, whole or half | a curved arrow, from its tail to its head |
| has a head and is closed, filled, shaded or doubled; or has a whole and a half head at one end | left out, and said: the specification has these exclude each other |
| has a whole head at one end and half a one at the other | left out, and said: a drawing has no such arrow |
| has no points | left out, and said as having no place |
| stands behind a label | left out, and said |

A stroke's points are laid so that no part of the curve is further than 0.0005
units, a 3600th of a usual bond, from the lines between them, so that no corner is
seen on a page looked at closely. A piece is followed in n even steps, n the root of
3/4 of its bend by that distance, rounded up: the bend is the larger of the two
lengths |a - 2b + c| and |b - 2c + d| of its four points. So a straight piece has its
two ends alone, and a wide one more points than a small one.

A curved arrow is given to Meno as a look and no more (`curvedArrows`, in Meno's
docs/PLUGINS.md, *Curved arrows*): its two ends, which of them have a head, whether
that is half a head, dashes, its colour, and a point it passes about halfway. That
is the middle of its middle piece, or, of an even number of pieces, where the two
in the middle meet. The plugin names no atom and does not say what the arrow
means: Meno ties it, by the rule a person's pointer ties one by. A file of curved
arrows alone, with nothing to tie them to, is refused in words.

An arc's own two points are its middle and one end, and which way round it goes from
there is not told. So an arc with a head is a curved arrow only where the file gives
its head and its tail besides, on it or on its newer form; halfway is then found
from its angle, where that is given and is not half a turn. An arc that is wavy or
of another kind of arrow is left out and said.

## Pictures

An embedded object may hold one picture in several forms. A PNG or a JPEG is
handed to Meno as it is, its bytes before the drawing, in parts, as Meno asks
for them (`takes`, in Meno's docs/PLUGINS.md, *Pictures*); where an object has
both, the PNG. The plugin looks at how long it is and not into it: whether it is
the picture it is called, Meno checks.

| The object | What becomes of it |
| --- | --- |
| holds a PNG or a JPEG | a picture |
| is turned | the picture, upright, and said as nearly |
| holds other forms alone: PICT, a Windows or enhanced metafile, an OLE object, GIF, TIFF, BMP | left out, and said as a picture that is not PNG or JPEG |
| holds none of these: nothing at all, or only the records of a link to another document | left out, and said as an embedded object with no picture in it |
| holds, in a CDXML file, a PNG or a JPEG that is not written in hexadecimal digits | said as a picture that does not read; where its other form reads, that is the picture, and one value is said not to read |
| holds more bytes than Meno takes of one picture, or than are left of what it takes of all | left out, and said as too large; a later one that fits is taken |
| has no box, or one of no width or no height | left out, and said |
| is past the 200th picture | left out, and said: a drawing in Meno holds no more |
| stands behind a label | left out, and said |

A Meno that does not say what it takes of pictures gets none: every embedded
object is then said as left out. Which picture is in front of which is not kept.
What is left out takes no room on the page, but for a picture of no size.

## Groups in brackets

A group in brackets is handed to Meno as what the file says it is, with its atoms.
Meno makes it its own repeat unit, or another of its marks of the kind, and draws
the brackets and the count itself: so the formula is that of the whole compound,
and a unit there "n" times has none.

| In the file | In the answer |
| --- | --- |
| A structural repeating unit | `unit`, its count the label the file gives it; "n" where it gives none, which is what the specification says of one with no label |
| A group there a number of times | `times`, its count that number, with no fraction where it has none: "3", "1.5" |
| A monomer, a mer, a copolymer, an alternating, random or block one, a crosslink, a graft, a modification | `monomer`, `mer`, `copolymer`, `alternating`, `random`, `block`, `crosslink`, `graft`, `modification` |
| A component; an unordered and an ordered mixture | `component`, with its place among the others where the file gives one from 1 to 999; `mixture` and `formulation` |
| A generic polymer; any polymer | `generic`; `anyPolymer` |
| No use given, or one of the two the specification keeps unused | no group: its brackets alone |
| Copies joined head to head, or either way | `joined`; head to tail is not said |

- **What a group is for, how its copies are joined and how a ladder's units are
  turned** can stand on its brackets and on the group. The specification reads
  them from the brackets, and so does the plugin; where the brackets say nothing, or
  are not in the file, it takes what the group itself says. A group of two
  brackets that say different things is its brackets alone, and that is said.
- **A count is never made up.** Where the file does not say how many times a group is
  there, or gives a number that is not above 0, none is given, and that is said. So is
  a count of more than 20 letters, or of more than one line.
- **Words.** The specification does not say where a count is drawn, nor of any
  words that they are one. It lets a thing carry words in a tag, to show one of
  its properties: words in a tag on a group's brackets that are its count, letter for
  letter, are not said as left out, as Meno draws the count. Words that only stand
  beside the brackets stay words, and so do those a group lists among the things in it.
- **What is in a group**: the atoms it lists, those of the structures and groups it
  lists, and those of the groups in it. Bonds are passed over; words and shapes
  are said, which groups in Meno do not hold. A label is in it where it is listed itself,
  or all the atoms behind it are.
- **A group in another** names the innermost it lies in. One in two that do
  not lie in each other, two that lie in each other, and one more than 16 deep
  name none, and that is said.
- **Brackets alone, and said**: a group that lists an atom the drawing does not
  have, no atom at all, or some of the atoms behind a label and not all; one whose use,
  joining or list does not read, or that the file breaks off in; and every
  group of a file that has more than 500, or more than 100000 atoms in them, one in
  several counted in each. A drawing in Meno holds no more of them, and would be
  refused with them.
- **A group with no brackets drawn** is handed over as any other. Meno draws them
  for it, hidden ones too, and says of those that they are seen.

## Where the specification leaves something open

| What is not told | What the plugin does |
| --- | --- |
| Which end of a line its arrow head is at: the two points are called its start and its end, and no sentence says more | puts the head at the first of the two points. Where the file gives a head and a tail besides, those win |
| Which of a curve's points lie on it, and of what degree its pieces are: only that it is a Bezier curve, with the places of its control points | reads 3n + 1 points as a chain of cubic pieces, and 3n points as n places, each between the two points it is come to and left by; leaves out a curve of any other number, and says so. This is Meno's reading |
| Which of the two numbers of a curve's point comes first in a CDX file: a point's page gives how far down first, and the example of a curve's points has the numbers in one order in both forms, and not to scale | takes how far down first, as of every other point |
| Which of a curve's points its start and its end are | takes the first and the last |
| How a closed curve goes back to its start | by a straight line, where its last point is not its first |
| What the newer properties of a head, a tail and a fill say: no page gives their values | reads a head's word or number as none, a whole one or half a one, and says any other. Of a curve it goes by the curve's type; where that has no head, says that the curve may have a head or a fill |
| What kind an arrow of the newer kind is, but for its heads and for a dipole's: its shaft and its cross have properties, and no page gives their values | draws a plain arrow, and says so where its shaft is given as two lines apart or its heads are not told; one whose cross is given a value is said as an arrow that may be crossed out |
| How values that go together are written (a bond of either of two orders, a crossed-out arrow of another kind) | takes names apart by spaces, or the number |
| Whether a side of a double bond's second line that is given by its name was put there by hand: the numbers tell the two apart, and both have one name | takes a name as put there by hand, and a number as it says |
| How wide an oval is: its two points are its middle and the end of its longer axis | draws a circle, which needs no more, and leaves out any other oval, and says so |
| What a pair of brackets' two points are: they are called the two ends of the bracket | takes them as opposite corners of the box the pair stands around |
| Whether two single brackets of one group are a pair: each is given by its two ends, and nothing says which way it faces | takes two of one kind that stand upright side by side, about as high as each other, as a pair |
| How the lines of words are aligned that are set above, below or as is best: the first two are said to be stacked, and the last to be set, when it is made, whichever way suits | sets them to the left, and says so where there are several lines or a width they are wrapped to; one line looks the same whichever way it is set |
| How words are set that are said to be set automatically: that is said to be for the labels of atoms alone | sets them as words that say nothing are set, to the left, from their place |
| In which measure the angle of turned words is | keeps such words upright, and says so |
| Which way a turned picture is turned | keeps it upright, and says so |
| How a picture's hexadecimal digits are set out in a CDXML file: that bytes are written so is all that is told | takes letters of either case, and passes over spaces and line ends between bytes |
| Which point of words their place is, but for words set to the left | puts such words at the middle of their box; where no box is given, about their place, a letter taken as half as wide as its size, and says so |
| Where the name of a group of alternatives stands when the file gives neither its place nor its frame: only that the frame is then worked out | puts it half a usual bond above the topmost of the group's structures, and says so |
| Which number in a CDX file stands for which character set: only that of ISO 8859-1 is given (1252) | takes the basic Latin letters (bytes below 128) as they are in every set, and says nothing of them; reads any other byte of another set as ISO 8859-1 too, and says so; a byte that is no letter in it is shown as one that does not read |
| In which measure the sizes of a CDX file's label and caption settings are | takes them in twentieths of a point, as a run's size is |
| A run's size in a CDX file: the text gives twentieths of a point, and an example beside it whole points | takes twentieths |
| The order of a head's and a tail's three numbers in a CDX file: one page gives the first to the last, another the last to the first | takes the first to the last, along the page, down it and out of it, as the pages of a head and a tail say |
| One number of the CDX form that is given to two properties of different types (0x0A38) | reads it as neither, a setting that is not known |
| What a thing or a property is that the specification does not list | passes it over, and says so where it has a place on the page; in a CDX file one with an arrow's two places is an arrow |
