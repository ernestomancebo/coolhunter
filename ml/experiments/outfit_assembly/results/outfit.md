# Outfit assembly: person association against hand labels

Before dedupe. Percentages are of the labelled garments (n); "unsure" labels are excluded from n.
Garments are detected instances and the pieces of masks split between people (22 pieces in this report); each piece counts as one individual garment, its parent does not, and paired classes are not grouped.

| class | n | correct person | WRONG person | unknown, a person was the truth (missed) | unknown, truth nobody (correct abstain) | assigned, truth nobody (wrong) | unsure (not counted) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| headwear | 17 | 16 (94.1%) | 0 (0.0%) | 1 (5.9%) | 0 (0.0%) | 0 (0.0%) | 0 |
| sunglasses | 4 | 4 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| scarf/tie | 4 | 4 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| top | 15 | 14 (93.3%) | 0 (0.0%) | 0 (0.0%) | 1 (6.7%) | 0 (0.0%) | 0 |
| outer | 27 | 27 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 2 |
| bag | 11 | 2 (18.2%) | 0 (0.0%) | 8 (72.7%) | 1 (9.1%) | 0 (0.0%) | 0 |
| pants | 25 | 22 (88.0%) | 0 (0.0%) | 0 (0.0%) | 3 (12.0%) | 0 (0.0%) | 1 |
| footwear | 43 | 38 (88.4%) | 0 (0.0%) | 1 (2.3%) | 4 (9.3%) | 0 (0.0%) | 0 |
| all | 146 | 127 (87.0%) | 0 (0.0%) | 10 (6.8%) | 9 (6.2%) | 0 (0.0%) | 3 |

Of the garments assigned to some person, 0.0% are wrong (wrong person, or the truth is nobody).

## Duplicates

8 garments flagged duplicate in 8 groups (same class and person, masks that overlap: near-identical, or nested in a larger one). Kept garment against the owner's labels:

- kept is the one the owner assigned to that person: 0
- owner assigned several to that person (the dedupe dropped a real second garment): 8
- owner assigned a dropped one instead of the kept one: 0
- owner assigned none of the group to that person: 0
