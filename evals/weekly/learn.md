# Learn from this version

A robot was designed from the ground up by an agent with Scotty and graded. You did not design it. In this folder:
`grade.json` (every check, its value from 0 to 1 and why), `timing.json` (where the minutes went, which tool calls
failed), `progress.json` (the score against the clock while it was being designed), `speed.json` (solver times; a case marked `busy` was timed beside other work: learn nothing from its times), `history.json` (every version's scores), `robot/` (what it made, with its own
REPORT.md) and `LESSONS.md` (what the next designer is told today). `versus.json`, when it is there, is the second exam: the robot
measured against the best real ones (1 is their best published number). Its open lines matter as much as `grade.json`'s.

Write two files and nothing else.

`LESSONS.md`, rewritten: what the next designer reads before starting from nothing. At most 90 lines. Each lesson is one
thing to do, the number that shows it, and the version it came from, such as "Knee: 130 N m continuous was enough at
68 kg with 5 kg a hand (v003)". Open with the three changes worth most to the score. Keep a lesson that still holds, fix
one this version proved wrong, drop one that no longer matters. Put what was slow or failed in it too, with what to do
instead. Only what the files show: where you are guessing at a cause, say "maybe". Never advise anything that raises the
score without making a better robot.

`FIXES.md`: what to change in Scotty itself, at most eight, the one worth most first. Each: what happened (the check or
the tool call, with its error), what to change and in which tool, and how to tell it worked. Only faults in Scotty or
things it lacks, never faults of this one design.
