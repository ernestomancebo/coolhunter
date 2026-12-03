# Outfit assembly: person association against hand labels

Before dedupe. Percentages are of the labelled garments (n); "unsure" labels are excluded from n.
Garments are detected instances and the pieces of masks split between people (36 pieces in this report); each piece counts as one individual garment, its parent does not, and paired classes are not grouped.

| class | n | correct person | WRONG person | unknown, a person was the truth (missed) | unknown, truth nobody (correct abstain) | assigned, truth nobody (wrong) | unsure (not counted) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| headwear | 25 | 24 (96.0%) | 0 (0.0%) | 1 (4.0%) | 0 (0.0%) | 0 (0.0%) | 1 |
| sunglasses | 7 | 7 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| scarf/tie | 5 | 5 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 |
| top | 24 | 22 (91.7%) | 0 (0.0%) | 1 (4.2%) | 1 (4.2%) | 0 (0.0%) | 0 |
| outer | 58 | 58 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 2 |
| bag | 20 | 12 (60.0%) | 0 (0.0%) | 7 (35.0%) | 1 (5.0%) | 0 (0.0%) | 0 |
| belt | 2 | 2 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 1 |
| pants | 40 | 37 (92.5%) | 0 (0.0%) | 0 (0.0%) | 3 (7.5%) | 0 (0.0%) | 1 |
| skirt | 3 | 3 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 2 |
| footwear | 77 | 69 (89.6%) | 0 (0.0%) | 4 (5.2%) | 4 (5.2%) | 0 (0.0%) | 0 |
| all | 261 | 239 (91.6%) | 0 (0.0%) | 13 (5.0%) | 9 (3.4%) | 0 (0.0%) | 7 |

Of the garments assigned to some person, 0.0% are wrong (wrong person, or the truth is nobody).

## Duplicates

16 garments flagged duplicate in 16 groups (same class and person, masks that overlap: near-identical, or nested in a larger one). Kept garment against the owner's labels:

- kept is the one the owner assigned to that person: 0
- owner assigned several to that person (the dedupe dropped a real second garment): 16
- owner assigned a dropped one instead of the kept one: 0
- owner assigned none of the group to that person: 0
