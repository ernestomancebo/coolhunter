# Outfit assembly: person association against hand labels

Before dedupe. Percentages are of the labelled garments (n); "unsure" labels are excluded from n.
Garments are detected instances and the pieces of masks split between people (20 pieces in this report); each piece counts as one individual garment, its parent does not, and paired classes are not grouped.

| class | n | correct person | WRONG person | unknown, a person was the truth (missed) | unknown, truth nobody (correct abstain) | assigned, truth nobody (wrong) | unsure (not counted) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| headwear | 17 | 16 (94.1%) | 0 (0.0%) | 1 (5.9%) | 0 (0.0%) | 0 (0.0%) | 0 |
| sunglasses | 4 | 4 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| scarf/tie | 4 | 4 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| top | 14 | 14 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| outer | 25 | 25 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 2 |
| bag | 10 | 2 (20.0%) | 0 (0.0%) | 8 (80.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| pants | 24 | 22 (91.7%) | 0 (0.0%) | 0 (0.0%) | 2 (8.3%) | 0 (0.0%) | 1 |
| footwear | 43 | 38 (88.4%) | 0 (0.0%) | 1 (2.3%) | 4 (9.3%) | 0 (0.0%) | 0 |
| all | 141 | 125 (88.7%) | 0 (0.0%) | 10 (7.1%) | 6 (4.3%) | 0 (0.0%) | 3 |

Of the garments assigned to some person, 0.0% are wrong (wrong person, or the truth is nobody).

## Duplicates

9 garments flagged duplicate in 9 groups (class and person already held by a more confident garment). Kept garment against the owner's labels:

- kept is the one the owner assigned to that person: 0
- owner assigned several to that person (the dedupe dropped a real second garment): 9
- owner assigned a dropped one instead of the kept one: 0
- owner assigned none of the group to that person: 0
