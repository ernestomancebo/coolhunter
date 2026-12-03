# Presence labels: whole (A) against person_first (B)

The 11 images were chosen where the strategies disagree most, so these numbers compare the strategies on contested cases; they are not an absolute accuracy.

35 detected people scored; 0 flagged "can't tell" and left out of every count. A (person, class) pair is a true positive when the person wears the class and the strategy assigned it to them; garments a strategy left unassigned count for neither side.

Classes worn by people the detector missed (0, none) were missed because the person was not detected: they are false negatives for both strategies and are included in the fn column.

## Per class

| class | labelled pairs | A tp | A fp | A fn | A prec | A rec | A F1 | B tp | B fp | B fn | B prec | B rec | B F1 | fn, not detected |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| headwear (small sample) | 9 | 9 | 2 | 0 | 0.818 | 1.000 | 0.900 | 9 | 1 | 0 | 0.900 | 1.000 | 0.947 | 0 |
| sunglasses | 10 | 5 | 0 | 5 | 1.000 | 0.500 | 0.667 | 4 | 0 | 6 | 1.000 | 0.400 | 0.571 | 0 |
| scarf/tie (small sample) | 2 | 0 | 0 | 2 | - | 0.000 | 0.000 | 1 | 0 | 1 | 1.000 | 0.500 | 0.667 | 0 |
| top | 21 | 8 | 2 | 13 | 0.800 | 0.381 | 0.516 | 15 | 4 | 6 | 0.789 | 0.714 | 0.750 | 0 |
| outer | 30 | 23 | 1 | 7 | 0.958 | 0.767 | 0.852 | 25 | 0 | 5 | 1.000 | 0.833 | 0.909 | 0 |
| dress (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 1 | 0 | 0.000 | - | 0.000 | 0 |
| bag | 11 | 8 | 0 | 3 | 1.000 | 0.727 | 0.842 | 7 | 2 | 4 | 0.778 | 0.636 | 0.700 | 0 |
| belt (small sample) | 2 | 1 | 1 | 1 | 0.500 | 0.500 | 0.500 | 1 | 1 | 1 | 0.500 | 0.500 | 0.500 | 0 |
| pants | 22 | 16 | 2 | 6 | 0.889 | 0.727 | 0.800 | 18 | 2 | 4 | 0.900 | 0.818 | 0.857 | 0 |
| skirt (small sample) | 5 | 3 | 2 | 2 | 0.600 | 0.600 | 0.600 | 4 | 4 | 1 | 0.500 | 0.800 | 0.615 | 0 |
| shorts (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |
| footwear | 25 | 22 | 0 | 3 | 1.000 | 0.880 | 0.936 | 23 | 0 | 2 | 1.000 | 0.920 | 0.958 | 0 |

Small sample: fewer than 10 labelled pairs.

## Overall (micro)

| strategy | tp | fp | fn | precision | recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| A whole | 95 | 10 | 42 | 0.905 | 0.693 | 0.785 |
| B person_first | 107 | 15 | 30 | 0.877 | 0.781 | 0.826 |

## Paired comparison over snaps

| snap | A F1 | B F1 | B minus A | winner |
| --- | --- | --- | --- | --- |
| 12929 | 0.700 | 0.857 | +0.157 | B |
| 12951 | 0.848 | 0.909 | +0.061 | B |
| 12964 | 0.880 | 0.889 | +0.009 | B |
| 12974 | 0.800 | 0.846 | +0.046 | B |
| 12983 | 0.833 | 0.880 | +0.047 | B |
| 12990 | 0.667 | 0.812 | +0.146 | B |
| 13028 | 0.700 | 0.727 | +0.027 | B |
| 13094 | 0.857 | 0.762 | -0.095 | A |
| 13099 | 0.952 | 0.957 | +0.004 | B |
| 13115 | 0.632 | 0.727 | +0.096 | B |
| ern-02 | 0.571 | 0.286 | -0.286 | A |

B wins 9, A wins 2, ties 0; mean F1 difference (B minus A) 0.019.
