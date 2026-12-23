# Assignment verification

Abdul Mohiz (534658) | Alyan Khan (534664) | Ammar Hassan (534672)

The supplied instructor generator produced city `79d1e83c` in both OEL and semester modes. The city has four stops on a 35 by 35 grid. It assigns Wind Drift, Teleport Tunnels, an Interceptor with depth five, and a slip probability of 0.25. The group confirmed instructor approval of the protected fragile crossing rule.

| Area | Verified result |
| --- | --- |
| OEL modelling and search | The full run measured the canonical city and 20 additional seeded scenarios. It compared six from-scratch algorithms, two baseline heuristics and an ablation, checked consistency, and generated route plots and a four-page report. A* and UCS agreed on cost 276. The heuristic consistency check found violations and the report records them. DLS and IDS reached the experiment's configured node budget on the canonical city. |
| Live parameter changes | The CLI accepted terrain and stop overrides. The dashboard exposes terrain costs, stop coordinates, twist toggles, slip probability and rival depth. The zero-slip UI followed the planned 81-step A* trajectory exactly. |
| Rival game | The full run used 30 seeded games and compared Minimax with Alpha-Beta at depths one through five. It recorded outcomes, confidence intervals and replans. The browser rendered the assigned Interceptor moving in the 3D dispatcher. |
| Fleet and disruptions | MRV with forward checking and min-conflicts each solved the 50-parcel daily instance and the 125-parcel stress instance. The dashboard ran a normal day and a day with all three events. Depot outage reduced bay availability, the rush event added six parcels, and the swarm increased rival moves. |
| Bayesian risk | The six-node network used 6,000 seeded traffic episodes. Exact inference and rejection sampling at 1,000 and 100,000 draws covered explaining away. Risk-adjusted A* produced a route change on the same origin and destination. |
| Integrated comparison | The full run evaluated C0, C1 and C2 across ten paired days. The eight-page report includes the three metrics with 95% confidence intervals and the ethics discussion. |
| Dispatcher | All ten offline requests matched their expected outcomes. The validator blocked two injected faults. Four live requests matched their expected results before OpenRouter returned HTTP 429 for its daily free quota. Six requests still need a live response after the quota resets. |

Run `python run_all.py` to reproduce the OEL report and `python run_all.py --project` to reproduce the semester report offline. Add `--llm-mode live` to the semester command to record a separate provider evaluation. The report PDFs are in `report/`. Raw results, plots and traces are generated under `results/oel/` and `results/project/`.
