# Sessions outside Meno: a session of another program, in one conversation

This plugin lets a session of a program you use on this computer - a
coding agent, say, in a terminal or an editor - work in one conversation
on Meno's page, as a model does there: it works with what that
conversation reaches - its frame, or the whole page - as far as that
conversation's rights let it, and what it changes waits for you to
*Keep* or *Discard*. A session is joined to a conversation by a code
you give it there; it reaches nothing before, and nothing of any other
conversation.

The plugin is one small program that Meno copies and that the session's
program starts. It speaks to that program in the Model Context Protocol
(tools, over standard input and output) and to Meno on this computer
alone. It reaches nothing beyond this computer, keeps nothing on disk,
and needs Python alone. It runs no worker: Meno itself listens for a
session, and only while a conversation waits with a code or holds a
session.

## Add the plugin, and copy the command

Add the plugin in Meno as any other. Then, in Settings, Conversations,
press *Copy the command*. It copies one line:

```
"<python>" -I "<the plugin's program>" "<Meno's place>"
```

with this computer's paths in place of the words in angle brackets.

## Register it once in the program

In the program whose sessions you want to join, add a server of tools
that the program starts by a command - a local server, "stdio" in the
protocol's words - and paste the line as its command. Any name will do;
`meno` is short. Where the program asks for the command and its
arguments apart, the first quoted part is the command, and `-I` and the
two other quoted parts are its arguments, in that order, without their
quotes. The program's own documentation says where this setting is. It
is done once, not for each session.

Programs start the command in one of two ways, and both work:

- A program that opens one connection per chat starts it for each of its
  sessions.
- A program whose chats share one connection starts it once; that one
  carries each chat's join, up to 16 at once.

## Join a session to a conversation

1. Double-click the conversation's card on the page: the conversation
   opens in the column at the right. Press *Join a session* there. Meno
   shows a code, such as `K7Q2-M9XD`, and says what it gives: the
   conversation's frame, or the whole page.
2. Press *Copy*, and paste it into the session you choose.
3. The session joins with the code. Meno answers it with what it
   joined - a conversation in a frame, or one over the whole page - and
   a key to put on each of its calls from then on.

A code is good once, for 5 minutes. Give it to that one session alone.

A session joined can read what the conversation reaches. To let it draw
and change things too, turn on *May propose changes there* in the same
column: it is off at first. What the session changes then waits for you
to *Keep* or *Discard*.

## Two sessions, or two chats of one program

Each conversation is joined by a code of its own. Two sessions, of one
program or of two, may each work in a conversation of its own at once;
so may two chats of a program whose chats share one connection: chat 1
on one conversation, chat 2 on another. One session is joined to one
conversation, and a conversation holds one session.

## Which is on which

The conversation's row, the tip of its card's mark, and Settings,
Conversations, *Sessions joined now* each show the program's name, the
folder it was started in, since when, and the code it joined with. Two chats of one
program started in one folder show the same name and folder: the code
tells them apart. Ask the session which conversation it is joined to: it
answers with the same code.

## End, and after a break

*End* on the conversation ends that one join; every other stays as it
was. What the session changed still waits for *Keep* or *Discard*.

Closing the program ends every join it held. Nothing joins a session
again by itself: after a break - the program closed, or Meno quit -
press *Join a session* again and give the session the new code.

## What it cannot do

- One session works in one conversation, and one conversation holds one
  session.
- A program whose chats share one connection holds at most 16 joins at
  once over it.
- A helper the session starts, working for it with its key, works in
  that conversation as that session, on it alone.
- A long session may lose its key from what it remembers: it then needs
  a new code (*End*, then *Join a session*).
- A program that copies what one chat was told into its other chats - a
  memory its chats share, or a search over past chats - carries a chat's
  key to them, and Meno cannot tell those chats apart. Such a program
  cannot be used one chat at a time.
- What a session reads in Meno, its program may send on, and Meno cannot
  see where.
- The joins are kept apart inside Meno. It is not a wall between your
  own programs: any program you run as yourself could read your files
  without Meno.
- On Windows, Meno's place is a named pipe. Before the plugin sends
  anything there it checks what it can: that the pipe is on this
  computer, that you own it, and that it lets in you alone. It cannot
  check that the program holding the pipe is Meno - any program you run
  as yourself could make one - nor that the pipe refuses programs on
  other computers: Meno asks Windows for both as it makes the pipe, and
  checks who each program is before it reads a line of it.
