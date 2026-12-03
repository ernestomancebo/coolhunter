# Strategy benchmark: whole (A) against person_first (B)

Parameters: person_conf 0.3, seg_conf 0.25, proximity True, pad 0.1, min side 64, max people 8. Rule (docs/superpowers/plans/2026-12-03-person-first.md): B better when recall gain >= 0.05 and unlisted rise <= 0.1; small sample under 20 labelled.

## Single-person recall (180 snaps)

| class | labelled | A detected | A recall | A unlisted | B detected | B recall | B unlisted | recall gain | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| footwear | 180 | 179 | 0.994 | 0 | 178 | 0.989 | 0 | -0.006 | no clear difference |
| pants | 176 | 171 | 0.972 | 2 | 169 | 0.960 | 2 | -0.011 | no clear difference |
| top | 159 | 122 | 0.767 | 14 | 125 | 0.786 | 13 | 0.019 | no clear difference |
| outer | 156 | 152 | 0.974 | 17 | 150 | 0.962 | 17 | -0.013 | no clear difference |
| headwear | 84 | 82 | 0.976 | 7 | 81 | 0.964 | 6 | -0.012 | no clear difference |
| sunglasses | 110 | 49 | 0.445 | 0 | 50 | 0.455 | 0 | 0.009 | no clear difference |
| bag | 78 | 52 | 0.667 | 6 | 53 | 0.679 | 9 | 0.013 | no clear difference |
| belt | 49 | 7 | 0.143 | 6 | 8 | 0.163 | 8 | 0.020 | no clear difference |

Median seconds per photo: A 0.143, B 0.112.

## Multi-person agreement (22 snaps, 2 extra photos)

Garment classes assigned by A and not B: 6; by B and not A: 23; total disagreement 29. Median seconds per photo: A 0.188, B 0.234. No labels: this is not an accuracy.

| snap | disagreement (top 15) |
| --- | --- |
| 12990 | 5 |
| 12951 | 4 |
| 12929 | 3 |
| 13115 | 3 |
| 12964 | 2 |
| 13028 | 2 |
| 13094 | 2 |
| 13099 | 2 |
| ern-02 | 2 |
| 12974 | 1 |
| 12983 | 1 |
| 12987 | 1 |
| 13032 | 1 |
| 13075 | 0 |
| 13090 | 0 |
