# Presence labels: whole (A) against person_first (B)

The 44 images are the multi-person photos we have (if any) and a random draw of single-person photos, reported separately below; none is selected by disagreement.

99 detected people scored; 0 flagged "can't tell" and left out of every count. A (person, class) pair is a true positive when the person wears the class and the strategy assigned it to them; garments a strategy left unassigned count for neither side.

Classes worn by people the detector missed (1, footwear 1) were missed because the person was not detected: they are false negatives for both strategies and are included in the fn column.

## Per class

| class | labelled pairs | A tp | A fp | A fn | A prec | A rec | A F1 | B tp | B fp | B fn | B prec | B rec | B F1 | fn, not detected |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| headwear | 35 | 33 | 3 | 2 | 0.917 | 0.943 | 0.930 | 32 | 2 | 3 | 0.941 | 0.914 | 0.928 | 0 |
| sunglasses | 30 | 9 | 1 | 21 | 0.900 | 0.300 | 0.450 | 8 | 1 | 22 | 0.889 | 0.267 | 0.410 | 0 |
| scarf/tie (small sample) | 8 | 5 | 1 | 3 | 0.833 | 0.625 | 0.714 | 6 | 1 | 2 | 0.857 | 0.750 | 0.800 | 0 |
| top | 49 | 32 | 8 | 17 | 0.800 | 0.653 | 0.719 | 39 | 10 | 10 | 0.796 | 0.796 | 0.796 | 0 |
| outer | 77 | 63 | 1 | 14 | 0.984 | 0.818 | 0.894 | 65 | 0 | 12 | 1.000 | 0.844 | 0.915 | 0 |
| dress (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 1 | 0 | 0.000 | - | 0.000 | 0 |
| bag | 27 | 19 | 0 | 8 | 1.000 | 0.704 | 0.826 | 18 | 3 | 9 | 0.857 | 0.667 | 0.750 | 0 |
| belt (small sample) | 4 | 1 | 1 | 3 | 0.500 | 0.250 | 0.333 | 1 | 2 | 3 | 0.333 | 0.250 | 0.286 | 0 |
| pants | 66 | 57 | 2 | 9 | 0.966 | 0.864 | 0.912 | 59 | 2 | 7 | 0.967 | 0.894 | 0.929 | 0 |
| skirt (small sample) | 6 | 3 | 2 | 3 | 0.600 | 0.500 | 0.545 | 4 | 4 | 2 | 0.500 | 0.667 | 0.571 | 0 |
| shorts (small sample) | 0 | 0 | 0 | 0 | - | - | - | 0 | 0 | 0 | - | - | - | 0 |
| footwear | 70 | 60 | 0 | 10 | 1.000 | 0.857 | 0.923 | 62 | 0 | 8 | 1.000 | 0.886 | 0.939 | 1 |

Small sample: fewer than 10 labelled pairs.

## Overall (micro)

| strategy | tp | fp | fn | precision | recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| A whole | 282 | 19 | 90 | 0.937 | 0.758 | 0.838 |
| B person_first | 294 | 26 | 78 | 0.919 | 0.790 | 0.850 |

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
| 12987 | 0.952 | 0.909 | -0.043 | A |
| 13032 | 0.909 | 0.857 | -0.052 | A |
| 13075 | 0.500 | 0.500 | +0.000 | tie |
| 13090 | 0.900 | 0.900 | +0.000 | tie |
| 13091 | 0.783 | 0.783 | +0.000 | tie |
| 13092 | 0.941 | 0.941 | +0.000 | tie |
| 13100 | 1.000 | 1.000 | +0.000 | tie |
| 13101 | 0.941 | 0.941 | +0.000 | tie |
| 13102 | 0.952 | 0.952 | +0.000 | tie |
| 13111 | 0.800 | 0.800 | +0.000 | tie |
| ern-01 | 0.750 | 0.750 | +0.000 | tie |
| 12931 | 0.889 | 0.889 | +0.000 | tie |
| 12945 | 1.000 | 1.000 | +0.000 | tie |
| 12957 | 0.889 | 0.889 | +0.000 | tie |
| 12959 | 0.857 | 0.857 | +0.000 | tie |
| 12979 | 0.909 | 0.909 | +0.000 | tie |
| 12991 | 1.000 | 1.000 | +0.000 | tie |
| 12993 | 0.727 | 0.727 | +0.000 | tie |
| 12999 | 1.000 | 1.000 | +0.000 | tie |
| 13004 | 0.909 | 0.909 | +0.000 | tie |
| 13018 | 0.889 | 0.889 | +0.000 | tie |
| 13025 | 0.857 | 0.857 | +0.000 | tie |
| 13031 | 0.571 | 0.571 | +0.000 | tie |
| 13036 | 0.909 | 0.909 | +0.000 | tie |
| 13051 | 0.923 | 0.923 | +0.000 | tie |
| 13053 | 1.000 | 1.000 | +0.000 | tie |
| 13058 | 0.588 | 0.667 | +0.078 | B |
| 13059 | 0.857 | 0.857 | +0.000 | tie |
| 13065 | 1.000 | 1.000 | +0.000 | tie |
| 13080 | 1.000 | 0.909 | -0.091 | A |
| 13085 | 0.727 | 0.727 | +0.000 | tie |
| 13089 | 0.889 | 1.000 | +0.111 | B |
| 13105 | 0.889 | 0.800 | -0.089 | A |

B wins 11, A wins 6, ties 27; mean F1 difference (B minus A) 0.003.

Bootstrap over snaps (10,000 resamples, seed 20261203): mean F1 difference (B minus A) 0.003, 95% interval [-0.018, +0.021].

## Stratified: multi-person and single-person snaps

The strata are reported separately and no weighting between them is applied: the union row is the plain pooled count over all snaps, so it depends on how many snaps each stratum holds.

Subset of each snap: 20 inferred from people.jsonl; 2 inferred from the snap id pattern (the older folders hold only multi-person snaps: numeric OCEANS ids and ern-* extras); 22 recorded by presence-build.

### Multi-person snaps (22)

| strategy | tp | fp | fn | precision | recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| A whole | 182 | 13 | 66 | 0.933 | 0.734 | 0.822 |
| B person_first | 193 | 19 | 55 | 0.910 | 0.778 | 0.839 |

B wins 9, A wins 4, ties 9; mean F1 difference (B minus A) 0.005.
Bootstrap 95% interval [-0.033, +0.038] (10,000 resamples, seed 20261203).

### Single-person snaps (22)

| strategy | tp | fp | fn | precision | recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| A whole | 100 | 6 | 24 | 0.943 | 0.806 | 0.870 |
| B person_first | 101 | 7 | 23 | 0.935 | 0.815 | 0.871 |

B wins 2, A wins 2, ties 18; mean F1 difference (B minus A) 0.000.
Bootstrap 95% interval [-0.016, +0.017] (10,000 resamples, seed 20261203).

### Union (44 snaps)

| strategy | tp | fp | fn | precision | recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| A whole | 282 | 19 | 90 | 0.937 | 0.758 | 0.838 |
| B person_first | 294 | 26 | 78 | 0.919 | 0.790 | 0.850 |

## Per batch

| batch | snaps | A precision | A recall | A F1 | B precision | B recall | B F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ml/datasets/embedder-eval-presence | 11 | 0.905 | 0.693 | 0.785 | 0.877 | 0.781 | 0.826 |
| ml/datasets/embedder-eval-presence-2 | 11 | 0.967 | 0.784 | 0.866 | 0.956 | 0.775 | 0.856 |
| ml/datasets/embedder-eval-presence-3 | 22 | 0.943 | 0.806 | 0.870 | 0.935 | 0.815 | 0.871 |
