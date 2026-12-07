# Campaign summary

Mean over 3 repetitions per condition; CPU in % of one core, RAM in MiB (means over the run window). Raw per-run files are in `runs/<id>/` (not tracked); charts in `charts/`.

| Backend | Variant | Profile | Stations | p50 ms | p95 ms | p99 ms | max ms | loss % | B/msg | CPU % | RAM MiB |
|---|---|---|---|---|---|---|---|---|---|---|---|
| custom | keepalive | 4g | 1 | 64 | 70 | 198 | 420 | 0.00 | 714 | 4.8 | 82 |
| custom | keepalive | degraded | 1 | 209 | 664 | 865 | 879 | 0.00 | 655 | 3.7 | 83 |
| custom | keepalive | ideal | 1 | 10 | 12 | 26 | 217 | 0.00 | 713 | 4.6 | 80 |
| custom | keepalive | ideal | 10 | 8 | 18 | 25 | 142 | 0.00 | 714 | 19.7 | 95 |
| custom | keepalive | ideal | 50 | 12 | 37 | 99 | 469 | 0.00 | 715 | 59.0 | 133 |
| custom | new_connection | 4g | 1 | 118 | 130 | 364 | 1172 | 0.00 | 1204 | 4.9 | 82 |
| custom | new_connection | degraded | 1 | 413 | 1423 | 1729 | 2359 | 0.00 | 1205 | 3.6 | 83 |
| custom | new_connection | ideal | 1 | 12 | 14 | 16 | 62 | 0.00 | 1205 | 4.8 | 80 |
| custom | qos0 | 4g | 1 | 58 | 68 | 79 | 225 | 0.00 | 259 | 4.2 | 81 |
| custom | qos0 | degraded | 1 | 209 | 414 | 613 | 745 | 0.00 | 259 | 4.5 | 83 |
| custom | qos0 | ideal | 1 | 9 | 13 | 59 | 252 | 0.00 | 259 | 4.4 | 79 |
| custom | qos1 | 4g | 1 | 58 | 68 | 149 | 374 | 0.00 | 331 | 4.5 | 81 |
| custom | qos1 | degraded | 1 | 208 | 477 | 683 | 820 | 0.00 | 345 | 4.5 | 83 |
| custom | qos1 | ideal | 1 | 8 | 11 | 22 | 107 | 0.00 | 331 | 4.5 | 76 |
| custom | qos1 | ideal | 10 | 7 | 16 | 62 | 160 | 0.00 | 331 | 18.0 | 77 |
| custom | qos1 | ideal | 50 | 3632 | 6396 | 6799 | 6945 | 4.06 | 331 | 49.9 | 110 |
| thingsboard | keepalive | 4g | 1 | 150 | 212 | 235 | 366 | 0.00 | 1020 | 26.9 | 1582 |
| thingsboard | keepalive | degraded | 1 | 311 | 774 | 1087 | 1694 | 0.00 | 983 | 19.4 | 1609 |
| thingsboard | keepalive | ideal | 1 | 104 | 169 | 338 | 556 | 0.00 | 1023 | 31.9 | 1572 |
| thingsboard | keepalive | ideal | 10 | 127 | 226 | 412 | 988 | 0.00 | 1021 | 141.8 | 1764 |
| thingsboard | keepalive | ideal | 50 | 179 | 267 | 354 | 622 | 0.00 | 1022 | 435.7 | 1938 |
| thingsboard | new_connection | 4g | 1 | 199 | 272 | 303 | 691 | 0.00 | 1459 | 25.9 | 1582 |
| thingsboard | new_connection | degraded | 1 | 514 | 1462 | 1695 | 2533 | 0.00 | 1458 | 14.6 | 1609 |
| thingsboard | new_connection | ideal | 1 | 94 | 161 | 176 | 198 | 0.00 | 1460 | 27.6 | 1575 |
| thingsboard | qos0 | 4g | 1 | 114 | 184 | 211 | 348 | 0.00 | 248 | 22.9 | 1572 |
| thingsboard | qos0 | degraded | 1 | 267 | 614 | 868 | 943 | 0.00 | 248 | 20.3 | 1605 |
| thingsboard | qos0 | ideal | 1 | 59 | 113 | 140 | 155 | 0.00 | 248 | 27.4 | 1556 |
| thingsboard | qos1 | 4g | 1 | 117 | 174 | 252 | 399 | 0.00 | 320 | 21.2 | 1576 |
| thingsboard | qos1 | degraded | 1 | 269 | 551 | 757 | 1174 | 0.00 | 324 | 21.7 | 1599 |
| thingsboard | qos1 | ideal | 1 | 63 | 127 | 140 | 161 | 0.00 | 320 | 35.3 | 1509 |
| thingsboard | qos1 | ideal | 10 | 86 | 180 | 271 | 892 | 0.00 | 321 | 113.1 | 1660 |
| thingsboard | qos1 | ideal | 50 | 131 | 214 | 277 | 407 | 0.00 | 321 | 289.3 | 1811 |
| tig | keepalive | 4g | 1 | 597 | 1022 | 1051 | 1227 | 0.00 | 694 | 30.8 | 531 |
| tig | keepalive | degraded | 1 | 811 | 1335 | 1686 | 1964 | 0.00 | 638 | 30.7 | 534 |
| tig | keepalive | ideal | 1 | 577 | 1009 | 1035 | 1048 | 0.00 | 694 | 25.6 | 528 |
| tig | keepalive | ideal | 10 | 590 | 1043 | 1109 | 1166 | 0.00 | 695 | 71.5 | 536 |
| tig | keepalive | ideal | 50 | 728 | 1222 | 1354 | 1528 | 0.00 | 695 | 373.2 | 586 |
| tig | new_connection | 4g | 1 | 680 | 1138 | 1195 | 2029 | 0.00 | 1185 | 30.8 | 532 |
| tig | new_connection | degraded | 1 | 1035 | 1827 | 2327 | 3534 | 0.00 | 1185 | 28.3 | 534 |
| tig | new_connection | ideal | 1 | 576 | 1004 | 1037 | 1050 | 0.00 | 1186 | 28.7 | 529 |
| tig | qos0 | 4g | 1 | 627 | 1064 | 1090 | 1107 | 0.00 | 259 | 30.8 | 531 |
| tig | qos0 | degraded | 1 | 798 | 1225 | 1492 | 1702 | 0.00 | 258 | 30.8 | 533 |
| tig | qos0 | ideal | 1 | 616 | 1048 | 1075 | 1095 | 0.00 | 259 | 22.2 | 527 |
| tig | qos1 | 4g | 1 | 682 | 1117 | 1144 | 1154 | 0.00 | 331 | 31.1 | 531 |
| tig | qos1 | degraded | 1 | 814 | 1314 | 1698 | 1939 | 0.00 | 345 | 31.0 | 533 |
| tig | qos1 | ideal | 1 | 603 | 1032 | 1065 | 1078 | 0.00 | 331 | 19.2 | 525 |
| tig | qos1 | ideal | 10 | 591 | 1044 | 1108 | 1174 | 0.00 | 331 | 39.8 | 525 |
| tig | qos1 | ideal | 50 | 689 | 1166 | 1299 | 1452 | 0.00 | 331 | 187.6 | 553 |
