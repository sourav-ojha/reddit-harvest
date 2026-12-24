# How the sample was drawn

**Read after labelling.**


Script: `scripts/make_labelling.py`, seed **20261224**. Which item came from which group is stored in
`data/phase1.5/labelling_key.json`. Do not open it before labelling.

- Statements: every distinct supporting statement of the eight researched problems (38), plus 100 drawn at random from the other 591
  distinct statements of both runs. Shuffled together. Original statement ids are kept in the key and in the export.
- Pairs: from the statements of run 2 that were attached to a problem. Three equal groups of 50, mixed and not marked: pairs the model
  grouped, look-alike pairs it kept apart (chosen by word similarity), and random pairs it kept apart.
- Posts belonging to the evaluation set are excluded.
