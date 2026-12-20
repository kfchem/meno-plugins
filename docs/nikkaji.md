# Nikkaji: what the plugin relies on of the NikkajiRDF service

The Nikkaji plugin finds a structure by its Japanese name in Nikkaji, the
Japan Chemical Substance Dictionary of the Japan Science and Technology
Agency (JST), for Meno's role *A structure found by its name, in a
database outside Meno*: Quick Add's field looks a name up there only when
the person chooses that row, and the first time Meno asks whether names
may go to its hosts. It says in its manifest which names it takes
(`accepts`): names with kana or kanji, which may hold Latin letters, Greek
letters and digits besides - 2-ブタノール, L-アスコルビン酸, ビタミンC. A
name in Latin letters alone is never asked of it; the PubChem plugin
takes those.

What goes out is the name looked up, in the body of one request to
rdfportal.org, and nothing else: no header says who asks or from where
(`User-Agent: Python-urllib/<Python's version>`, the name Python's own
library gives any script; `Accept: application/sparql-results+json`; and
what HTTP itself needs). Where an entry the name matches holds no
structure in Nikkaji, that entry's English name, as Nikkaji writes it,
goes to PubChem (pubchem.ncbi.nlm.nih.gov) in the same way (`Accept:
application/json`). Those are the manifest's two hosts. It uses Python
alone.

The plugin does no chemistry and chooses nothing. Each record it gives is
a structure alone - Nikkaji's SMILES as Nikkaji writes it, or PubChem's -
with the entry's number, its page and its title; Meno works out the
formula, charge, parts and stereo itself from the structure (Meno's
PLUGINS.md, the `find_name` contract). Every entry the name matches is
given, in one stated order, and an answer that does not fit is refused,
in words.

Every fact about the services it relies on is listed here with where it
was read or measured. A fact changed at the source is a change to
`plugins/nikkaji/worker.py` and this page together. Its tests
(`tests/test_plugin_nikkaji.py`) run against stand-ins on the test's own
computer, with answers written by hand; they reach no live service.

| What the worker relies on | As it stands | Read on, or measured |
| --- | --- | --- |
| The service | NikkajiRDF on the RDF Portal, its SPARQL endpoint `https://rdfportal.org/primary/sparql`; no sign-in, no key | the dataset's page, `https://rdfportal.github.io/website/dataset/nikkaji` (its *SPARQL endpoint*); answered when measured |
| A name, to its entries | `POST /primary/sparql`, the body `query=<the query, form-encoded>`, `Content-Type: application/x-www-form-urlencoded`: the name is never in the address | SPARQL 1.1 Protocol, *query via POST with URL-encoded parameters* |
| The query | the core graph (`http://rdfportal.org/dataset/nikkaji/core`), where an entry's own id (`http://stirdf.jst.go.jp/id/<digits>`) carries its number (`dct:identifier`), its names (`rdfs:label`, each with its language) and its structure's node (`owl:sameAs`); joined to the SMILES graph (`http://rdfportal.org/dataset/nikkaji/smiles`), where that node carries its SMILES (`sio:CHEMINF_000200` to a node of type `sio:CHEMINF_000007`, `sio:SIO_000300` its value) | measured on the service: the triples of an entry, aspirin's among them |
| Which entries match | those whose Japanese name (`rdfs:label` in `ja`) is the name exactly, as typed or in its compatibility form (NFKC: half-width katakana as full-width, full-width Latin letters and digits as plain ones); no word search, no fuzzy search, no other language's names | the plugin's own rule |
| The structure | the SMILES, as Nikkaji writes it, configurations included where the entry has them: given to Meno as written | measured: 3,505,279 entries hold a SMILES, a MOL block and an InChI alike, and none an InChI without a SMILES; 3,684,242 entries in all |
| An entry with no structure | its first English name without markup (no `<sup>` and the like) goes to PubChem: `POST /rest/pug/compound/name/property/Title,SMILES/JSON`, the body `name=<the name, form-encoded>`; each compound PubChem holds under it is given, its title PubChem's, its id the entry's number with PubChem's CID (`J220.718D / PubChem CID 7844`), its page PubChem's. At most 3 entries a lookup; one request at least 0.2 s after the one before | PUG REST, *Compound Property Tables* and *By Name*; Programmatic Access, its usage policy (5 requests a second); measured |
| An entry's page | its own id described by the service: `https://rdfportal.org/primary/sparql?query=DESCRIBE <the id>`, a page on the manifest's host | measured: answered with an HTML page |
| The answer's shape | SPARQL 1.1 Query Results JSON: `results.bindings`, each with `num`, `label` and, where held, `smiles` and `en` literals, and `n` a URI; PubChem's `PropertyTable.Properties`, each with `CID`, `Title` and `SMILES`, and a fault's `Fault.Code` | SPARQL 1.1 Query Results JSON Format; PUG REST; measured |
| A Nikkaji number | `J`, digits in groups split by dots, a check letter (`J2.300K`, `J2.246.037D`); an answer with anything else as a number is refused | measured |
| How long | 20 s for an answer; a whole lookup, its retries, the waits before them and any PubChem requests, within 50 s | the plugin's own bounds: neither service publishes one for this |
| The statuses | 200: read. 502, 503 or 504: asked once more after 3 s (the plugin's own wait), then "Nikkaji could not be reached" (or "PubChem could not be reached"). No answer in time: "... did not answer in time". PubChem's 404 with the fault `PUGREST.NotFound`: no compound for that entry. Anything else: "... answered what this plugin does not read (HTTP n)" | measured: a 502 came once, and the same query answered a little later; PUG REST, *Status Codes* |
| An HTML answer | no answer not said to be JSON is read as JSON | the plugin's own rule |
| The size of an answer | at most 1 MiB read, and at most 500 rows asked for; a larger answer is refused; a title over 300 characters or a SMILES over 4000 is refused, never cut | the plugin's own bounds |

A connection that cannot be made - offline, or not allowed by Meno's
network gate - is "could not be reached". A redirect is not followed. The
records the worker has found are kept in memory while it runs (at most
512 names), so that a name asked again does not go out again; an error is
never kept, and nothing is kept on disk. Where PubChem fails for an entry
and something else was found, that entry is left out; where nothing else
was found, PubChem's failure is said.

## Several entries for one name

One Japanese name can be the name of several Nikkaji entries. The plugin
gives them all, none chosen for the person, by their Nikkaji numbers:
those of fewer digit groups first, then group by group, each read as a
number - `J2.300K`, `J9.168E`, `J2.246.037D`. It is an order, not a
judgement of which is right. Meno is given the first it asks for, and how
many more there are.

## Licence

The structures and names are NikkajiRDF's, given under its licence, which
asks for attribution alone. The credit, in the plugin's terms
(which Meno puts to the person before setting it up), is the one the dataset's archive README asks for:

> NBDC NikkajiRDF © Japan Science and Technology Agency licensed under CC
> Attribution 4.0 International

The archive's README (`https://dbarchive.biosciencedbc.jp/data/nikkaji/LATEST/README_e.html`,
*License*) states CC BY 4.0; the RDF Portal's dataset page states CC BY
2.1 JP. Both ask for attribution alone; which one holds is the licensor's
to say.

## What it does not do

- Japanese names as Nikkaji writes them, matched whole; an entry is found
  by its one Japanese name, never by another name for the same compound.
- An entry that holds no structure in Nikkaji is given only where PubChem
  holds a compound under its English name, and the structure is then
  PubChem's reading of that name: for a name Nikkaji keeps for an
  unspecified isomer, PubChem may give one isomer (Nikkaji's ブテン,
  Butene in English, is PubChem's 1-Butene). Its title is PubChem's, so
  that what is drawn is said.
- Meno draws the structure given and names its id; the plugin does not
  compare it with any other source.
- It needs a Meno that knows the role *A structure found by its name* and
  reads `accepts`: an older Meno that knows the role asks it every name;
  one that does not shows the plugin as for a newer Meno (the catalogue's
  two lists, README).
