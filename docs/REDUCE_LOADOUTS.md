# reduce_loadouts (C++ loadout reducer)

`reduce_loadouts` merges loadouts the simulator plays identically and keeps the
cheapest one of each bucket. It is the C++ version of
`docs/reduce_loadouts_by_bucket.py`: same bucket key, same `[BKT:]` tags, same
`.reduced.json` / `.reduced.txt` output and the same `<output>.members.tsv`,
byte for byte (ctest `reduce_loadouts_cpp` checks this). The Python script stays
as the reference.

## Why

The Python script loads the whole merged file into memory as Python objects.
For the full 48-book set (about 10M loadouts) that took David 10 minutes just to
load and more than 35 GB of RAM. The C++ tool reads the input twice instead of
holding it: the first pass keeps a few numbers per bucket, the second writes the
representatives and the member list.

Measured on a 4-core cloud container (Dec 21 2026, before `opr_pipeline` stopped writing
loadouts that can't be built; 48 books are now 2.36M loadouts and take 24 s):

| Input | Python | C++ |
|---|---|---|
| 6 books, 3.07M loadouts | 380 s, 12.6 GB | 36 s, 1.2 GB |
| 48 books, 10.56M loadouts | not run (35+ GB) | 128 s, 2.6 GB |

## Usage

```
reduce_loadouts <input> [-o <output>] [--merge-units | --merge-identical] [--no-members]
```

`<input>` can be:

- `all_factions_merged.json` from `scripts/merge_all_factions.py`;
- a `.txt` loadout file such as `faction.final.merged.txt`;
- the `opr_pipeline` output folder. Its `*/*.final.merged.txt` files are read and
  tagged with `[FID:]` exactly as `merge_all_factions.py` does, so the merge step
  and its multi-GB JSON file can be skipped. The default output is then
  `<folder>/all_factions_merged.reduced.json`.

Scopes (same as the Python script):

- default: identical loadouts of the same unit in the same faction;
- `--merge-units`: also across units of one faction;
- `--merge-identical`: across units and factions; casters stay split by faction
  because each faction has its own spells.

Every run writes `<output>.members.tsv` (columns `bkt, rep, faction, faction_id,
unit, uid, points`, one row per original loadout in input order) unless
`--no-members` is given.

In the GUI this is **Unit data > Reduce identical loadouts**; the Python script is
still there as "Reduce identical loadouts (Python, slow)".

## Memory

About 60 bytes per bucket and 4 bytes per loadout in pass 1. In pass 2 the
representatives of one faction are held so they can be written in the same order
as the Python script, so peak memory depends on the largest faction.
