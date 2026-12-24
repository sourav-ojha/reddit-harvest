# Labelling instructions (steps A and E)

**Label first, read [VALIDATION-RESULTS.md](VALIDATION-RESULTS.md) afterwards.** The results describe how the engine judged these topics.

## Files

Open each in a browser. They work offline and load nothing.

| Order | File | Items | Question |
|---|---|---|---|
| 1 | `private/label-statements.html` | 138 | Who speaks, is it a real problem, their stance, is it promotion |
| 2 | `private/label-pairs.html` | 150 | Are these two statements about the same problem |
| 3 | `private/label-matching.html` | 23 | Which problems of run 2 are the same as this problem of run 1 |

Open them in your normal browser (Chrome or Safari), not the app preview, and use the same browser until you finish: answers are saved
in that browser as you go. When a page shows all items done, press **Export answers**. The file lands in your downloads folder. When all
three are exported, say "labels are in". They are then checked for completeness, copied to `data/phase1.5/labels/`, made read-only and
checksummed. **Do not open any other file in this folder before that.**

Do the matching page last: its problem titles were written by the model and could steer the first two.

## Statements

Judge what the text says, not whether it is a good business idea. The highlighted words are what you judge; open the full post or
comment for context.

**Who is speaking?**
- *About their own experience*: the writer, or their own business, has lived it.
- *About others*: reports what clients, friends or "people" do.
- *Selling or promoting*: offers a product or service, or steers readers to one.
- *Can't tell*: use it rather than guess.

**Real problem or unmet need?** *Yes* if something costs them time, money or results, or something they want is missing. A question
asked out of curiosity, praise, or general advice is *No*.

**Stance.** *Has it or confirms it* / *says it is solved or not a problem* / *neither*.

**Promotion or market research?** *Yes* for product plugs, referral links, and "how do you all handle X?" posts that look written to
collect answers for someone building something. *Unsure* if it could be either.

## Pairs

**Same** means: one product feature, for the same kind of user, would solve both. Sharing a topic, a platform or a community is not
enough. Example: "my carrier charged me for a heavier weight" and "I cannot tell which orders had a shipping surcharge" are the same
only if one feature would fix both. If it depends on details that are not there, choose *Unsure*.

## Matching

Use the same rule. Tick every run 2 problem that is the same, or "None of them". One run 1 problem may match several.
Both runs read many of the same posts, so identical sentences will appear. That shows the same evidence was read twice, **not** that the
problem was found independently.

## Pre-filled review pages (assisted labelling)

`private/label-{statements,pairs,matching}-suggested.html` start with answers suggested by a Claude model that saw only the page content.
Change what you disagree with, then export as above (same file names). The blank pages are unchanged.

Exports from these pages carry `"assisted": true` with the original suggestions. Results from them measure the engine against
**Claude suggestions reviewed by a human**, not against independent human labels. The engine's labels also come from Claude, so shared
mistakes will look like agreement: report these figures as optimistic.
