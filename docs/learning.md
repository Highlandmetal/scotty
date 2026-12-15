# How Scotty learns

Scotty gets better the more it is used, without trusting anything it is told. Four loops feed one store: Highland's
learning store at highlandmetal.ca. Every number in it keeps its source, and nothing in it is a standard: a paper's
numbers are its authors', under their conditions; a user's measurement is theirs.

## What is in the store

- **Papers**: about 14,000 works from OpenAlex, each with its abstract, and the full text of the ones that have been
  read, split into passages under their headings.
- **Numbers from papers**: values quoted from those papers with the exact quote, kept only where the quote was checked
  against the paper's text.
- **Entries users shared**: measurements, material properties, lessons from failures and costs, each with where it
  came from and what the user was asked when they said yes.

Searches go by meaning and by word at once (the two rankings merged), so "PETG layer adhesion at 60 C" finds a passage
that says "interlayer strength of printed PETG at elevated temperature".

## The loops

1. **Search the store first.** `search_knowledge` asks the store before `search_papers` goes out to OpenAlex and
   Semantic Scholar. What Highland and other users have already read comes back with its DOI, section and quote.
2. **Papers Scotty reads go in.** When `read_paper` reads a paper from a free public copy and the user is signed in,
   its text goes to the store, so the next user's search finds it. Highland checks it first: the paper must be listed by
   OpenAlex with a free public copy, the text must look like that paper, and its title, DOI and abstract are taken from
   OpenAlex, not from what was sent. A paper already in the store is not sent twice. Set `SCOTTY_SHARE_PAPERS=off` to
   stop it. A PDF on your computer (from a library or a publisher) is never sent.
3. **Measured tests calibrate.** `log_test` keeps a measurement against the run that predicted it. With three or more in
   the same regime, later results carry the measured / predicted ratio and its band beside the raw result (only inside
   the range of predictions it was fitted over). That stays on your computer.
4. **Your data, only with your yes.** `log_test` offers its measurement to the store as numbers only (tool, regime,
   predicted, measured, unit, uncertainty, method, and the run record's sha256; no path, file or design).
   `contribute_knowledge` takes that, or a material property, a lesson or a cost. Scotty shows you exactly what would be
   sent and asks you itself; your yes sends it, and an app that can't ask you sends nothing. Highland reviews every
   entry before anyone else is served it, and only approved entries reach other users. Your entries come back to you
   in your own searches, marked not reviewed, and `my_contributions` lists them and withdraws any of them.

## Sharing your simulation numbers

Separate from entries, and off until you turn on “Share my simulation numbers to make Scotty faster” in Settings at
highlandmetal.ca. Highland uses the numbers to train models that answer similar questions faster.

1. Turn it on. Nothing goes yet.
2. After your next simulation, `share_runs` shows you the exact numbers and your own app asks you. An app that can't ask
   sends nothing; run `scotty share-runs` in a terminal instead.
3. After your yes, each later run's numbers go by themselves until you turn it off.

- **What goes:** the fields in [`scotty/run_fields.json`](../scotty/run_fields.json) and nothing else, for airflow,
  compressible airflow, stress and the ready-made models. Sizes are rounded to two figures, results to three.
- **What never goes:** CAD, meshes, pictures, names, paths, or the pressure or stress over the surface (which would give
  the shape away). The site refuses a send that holds anything not on the list.
- **“Keep my designs on this computer” always wins.** Runs from before you turned sharing on, and runs imported into the
  log, are never offered.
- **Taking it back:** “Delete what I shared” in Settings deletes all of it, and the next model trained leaves it out. A
  model already released can't unlearn it.
- **What's left over:** your name isn't sent, but an unusual design could still be recognized from its size and speed.
  Leave it off for work you must keep confidential.

## What is kept, and what is not

- Never your CAD, files, paths or design. Entries are words and a few numbers; Highland refuses anything holding a path
  on your computer, or data over 4,000 characters.
- Your name and email are not stored with an entry: only a keyed hash of your account, so your entries can be listed,
  withdrawn, and deleted if your account is.
- Each entry keeps the question you said yes to and when, which version of Scotty sent it, and where its numbers came
  from.
- Searching sends only your question. The store's keys and database stay at Highland; Scotty's code (this repository)
  holds none.
- Signed in only. Offline (`SCOTTY_OFFLINE`), every store tool refuses before calling anything.

## Honest limits

- A paper in the store says what its authors measured, under their conditions. Use it with its conditions, cite the
  paper, and say when a value is for another material, size or temperature.
- An approved entry is one user's data that Highland read and found plausible, not a certified value.
- The store does not yet pull numbers out of the papers Scotty adds; those are found by their passages.
