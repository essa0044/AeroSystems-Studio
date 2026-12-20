# Handover: search over up to four design inputs (7.4, extended)

Written on 20 December 2026, when Essa paused this work.

**The feature does not exist yet. There is no product code and there are no tests.** This branch holds the plan below, a prototype that compares search methods, and its first results. `main` has nothing of it.

## The task

Extend the optimiser under **Aerodynamics → Optimise**. Today it checks a grid of any two of eight inputs with up to eight values each, so at most 64 designs. The user should choose up to four inputs, each with a lowest and a highest value, and Studio should find the best design within their limits. The two-input sweep and its chart stay as they are. Put the search in a module without Qt. Use a bounded, seeded method that needs no new dependency.

It is done when:

- On the 12 designs of the [guide](design-sweeps.md) it finds the same best design as the grid. For three inputs it matches a fine exhaustive grid within a stated tolerance.
- Whole-number inputs, such as cells in series, stay whole.
- The same seed gives the same result.
- The result says how many designs were tried, which limits stop a better design, and why the others failed. If no design qualifies, it says so and names the violated limits of the closest one.
- It runs in the background with progress and can be cancelled.
- `.aero` files from earlier versions still open and reproduce.
- Tests were written first. The guide, the knowledge-base cards and the changelog change in the same commit. The full suite passes. A reviewer who did not write it has tried to beat the optimiser by hand. GitHub's checks are green on `main`.

## What the measurements show

[`tools/design_search_prototype.py`](../tools/design_search_prototype.py) holds 12 test problems and 12 search methods. Its 292 result rows are in `tools/design_search_prototype.csv`. Only five of the problems have been run.

- **A search can find much more than the grid.** With the guide's limits, the best of its 12 designs flies 349.9 min. Between the same lowest and highest values, 0.96 m² with eight cells in parallel flies 458.6 min at 4.98 kg and meets every limit. Studio's own sweep confirms this.
- **It must run in the background.** One design takes 26 ms at its best airspeed on Essa's PC, and up to 56 ms when the PC is busy. So 800 designs take about 20 to 45 seconds. At a fixed airspeed a design takes 1 ms.
- **There are many gaps.** The chain refuses 19 to 80 % of random designs, depending on the problem. Three out of four refusals are an aspect ratio outside 4 to 25. In two problems, `narrow4` and `none4`, none of 150 random designs met the limits.
- **The best design usually lies on an edge,** such as an aspect ratio of 25 or the highest mass. A search that changes one input at a time gets stuck there.

Shortfall from the best design that any run found, in percent: the worst seed, then the median in brackets. There were three seeds per cell, and eight in the last row. The best design found is not a proven optimum.

| Designs | Method | `fixed4` | `wide4` | `wing3` | `prop3` | `guide2` |
| --- | --- | --- | --- | --- | --- | --- |
| 300 | `de-best-8` | 11.65 (5.95) | 17.73 (8.37) | 0.30 (0.00) | 0.00 (0.00) | 0.00 (0.00) |
| 300 | `tobest+pattern` | 18.15 (0.65) | 4.20 (4.04) | 0.17 (0.17) | 0.00 (0.00) | 0.00 (0.00) |
| 600 | `de-best-8` | 10.98 (0.42) | 4.67 (2.64) | 0.30 (0.00) | 0.00 (0.00) | 0.00 (0.00) |
| 600 | `tobest+pattern` | 0.00 (0.00) | 1.09 (0.96) | 0.12 (0.00) | 0.00 (0.00) | 0.00 (0.00) |
| 800 | `tobest+pattern` | 0.00 (0.00) | not run | not run | not run | not run |

`de-best-8` is differential evolution alone. `tobest+pattern` spends half of the designs on differential evolution and the rest on a pattern search from the best design. It is the best simple method so far. 400 designs are too few for it: three of eight seeds ended more than 0.5 % short on `fixed4`.

## Decisions so far

These are plans, not tested code.

1. **One evaluation for both.** Move the body of the loop in `design_sweep.sweep()`, which builds each design's case and mass, into a helper that the new `aerostudio/design_search.py` also calls. Then the two can never give different numbers.
2. **Only values that the user can type.** Search on the decimals of the chain card: 0.001 m² and m, 0.01 kg, 0.0001 m² of drag area, 0.0001 m of propeller, 1 rpm/V and whole cells. Let the module also accept a list of allowed values for an input, so that a test can search exactly the guide's 12 designs. They are not evenly spaced, so a step size would not do.
3. **Try everything when it is few.** If all possible designs fit in the number to try, try them all. The answer is then exact.
4. **Ranking.** A design that meets every limit beats one that does not, and a refused design comes last. Rank those over a limit by their total excess, as a share of each limit, with 1 K counted as 1 %. This needs numbers, and `Limits.violations()` and `DriveCheck.violations` return only sentences.
5. **What stops a better design.** Name a limit when a design that was tried breaks only that limit and beats the best. Also name an input whose best value is at the end of its range, and what the chain refuses right next to the best design.
6. **Why the others failed.** Count the designs over each limit. Group refusals by their sentence with its numbers masked, and quote one example of each.
7. **`.aero` files keep format v2.** Add `design_search` to the controls and the results only when a search was used, as `vsp_geometry` does. Then files without a search stay as they are. Both must be present or neither, so that a file cannot skip its check. On opening, recompute the best design and those behind the statements, and say that the search itself was not repeated, because that would freeze the window. The headless `design_search` operation repeats all of it. Save a version number of the method, so that a better search later does not make old files fail.
8. **Controls.** Give it a card of its own below the sweep card, in a new `aerostudio/design_search_panel.py`. It shares the objective, airspeed, masses and limits above. Four inputs with a lowest and a highest value fit the card's four columns. Follow `instructor_panel._Job` for the worker. Stop it when an input changes, when the window closes (`closeEvent` in `window.py`) and when another experiment is opened (`replace_experiment`). A cancelled search keeps no result.

## What to do next, in this order

1. **Claim the task** on the [board](knowledge-base/BOARD.md). The [uncertainty bands](handover-endurance-bands.md), which are paused as well, would also change `aero_api.py`, `aero_controls.py` and `aero_experiment.py`. Do one after the other, not both at once.
2. **Finish the measurements.** Run the seven other problems, and `wide4` with 800 and 1,200 designs, at most three at once. For example: `python -m tools.design_search_prototype run drive4 600,800 5 tobest+pattern,several-elite`. Compare one problem with three inputs to a fine exhaustive grid. Then fix the default number of designs and the tolerance. The aim was 0.5 %, and `wide4` does not reach it yet.
3. **Write the failing tests,** one for each point under "It is done when", then the module.
4. **Add saving, reopening and the headless operation.** `tests/test_lab_api.py` lists the operation names, and `docs/lab-api.md` says there are six.
5. **Add the card,** with progress and cancel. Check it at a width of 900 px.
6. **Update the guide, the cards and the changelog,** and run the full suite in small parts.
7. **Ask for an independent review** that tries to beat the optimiser by hand. Then push to `main` and wait for GitHub's checks.

Two traps: a thrust-stand fit has no motor or controller temperature, so a limit on either can never be met. Refuse that search at once and say why. And `aero_api.py` returns every field of `DriveCheck`, so a new field there would change the headless result.

## Not part of the release

Leave this note, `tools/design_search_prototype.py` and its CSV out when the other commits on this branch go to `main`.
