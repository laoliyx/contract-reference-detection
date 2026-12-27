# How a detector request is assembled, and how it may change

## Five axes

Everything that changed between prompt versions in the past is one of five
axes. Each axis lives in exactly one place and changes in exactly one way.

| Axis | Lives in | To change it |
|---|---|---|
| Wording | `prompts/<profile>/prompt.md` | new profile directory |
| Marking and composition | a renderer registered in `detection/layout.py`, chosen in `profile.json` | new renderer function + one registry line + new profile |
| Answer format | a reader registered in `detection/answer.py`, chosen in `profile.json` | new reader + one registry line + new profile |
| Channel (system or user) | `profile.json` | new profile |
| Which code is shown | the batch input record (which items, why) | new input version, not a profile |

Model and parameters belong to the batch plan. Which reference is chosen belongs to `retrieval.py`.

## A profile

```
prompts/<name>/
  prompt.md     the words; slots written as {target}, {reference}, ...
  profile.json  {"channel": "user", "layout": "numbered", "options": {"labels": false}, "answer": "verdict"}
  README.md     what changed and when the owner approved it
  golden.json   optional: a synthetic case and the digest its rendering must produce
```

The directory is the complete specification of how to ask. The same directory
and the same code items always render the same bytes.

## Assembly

`detection.request.build(profile, slots)` reads the profile, renders every
item of every slot with the registered renderer and the profile's options,
joins the blocks, fills the placeholders in one pass (inserted text is never
rescanned), and returns the text, the channel, and the SHA-256 of every
profile file it read. The template's placeholders and the supplied slots must
correspond exactly.

## Three rules

1. A frozen profile directory is never edited. Any change to wording, labels,
   channel or answer format is a new directory.
2. A renderer or reader whose output changes gets a new registered name. Old
   profiles keep rendering the same bytes on every commit.
3. Every packaged profile may pin a golden digest in `golden.json`.
   `tests/test_golden_profiles.py` fails when the rendering drifts, so a
   change has to be made consciously.

## Readability and tally outcomes

`Answer.valid` means YES or NO. It is not the delivery gate's readability rule.
Each reader sets `Answer.readable` under its own frozen rule: the old `verdict`
reader reads every parsed verdict, including UNKNOWN; `verdict_lines` reads
only YES or NO. The runner stores a parsed UNKNOWN even when the gate rejects
it, so evaluation must not use the gate status to decide whether UNKNOWN exists.

For calls that reached the channel, the tally keeps four disjoint outcomes:
accepted YES/NO (`valid`), stored UNKNOWN (`unknown`), other delivered answers
not accepted as valid (`invalid`), and calls that returned no answer
(`failed_calls`). They sum to `sent`. `cells.csv` records `answer_delivered`
from whether the receipt has an `answer_text_sha256`; this distinguishes a
returned empty or malformed reply from a call that returned no text. Planned
cells, reached calls and retries are separate units; a failed call is not an
invalid answer.

## Adding a new method

1. Add the renderer (`layout.py`) and, if the answer shape is new, the reader
   (`answer.py`); register each with one line.
2. Create `prompts/<new>/` with `prompt.md`, `profile.json`, `README.md`.
3. Add `golden.json` with a synthetic case and the digest of its first
   rendering.
4. One pull request. `request.py`, `resources.py` and every old profile stay
   untouched.
