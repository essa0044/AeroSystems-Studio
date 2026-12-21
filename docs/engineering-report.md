# Export an Aerodynamics engineering report

In **Aerodynamics**, choose **Project → Export engineering report…**. When Studio asks **Include experiment data?**, choose **No** for the report alone or **Yes** to attach the current experiment. Save the HTML file and open it in a browser. It works offline and has a print layout.

An experiment file has limits that the report does not have, such as 40 groups of airspeeds per flight. When the current workspace is beyond one of them, **Yes** is refused with the reason. **No** still exports the whole report, which says at the end why the workspace cannot be saved as an experiment.

The report includes the current inputs even when the design sweep has yet to run or no flight is loaded. It records pending stages and keeps refused points visible. A refusal leaves the corresponding prediction blank, shown as a dash. It contributes no error to the score.

A completed [uncertainty run](uncertainty.md#electric-endurance-bands) adds input ranges, percentiles and refusal counts. A [bounded search](design-sweeps.md#search-between-the-entered-bounds) adds its settings, result and limiting constraints. When a report comes from a reopened experiment, check whether it identifies a saved search. The desktop rechecks selected designs. Use [the command line](lab-api.md) to repeat the entire search.

## Read the evidence

1. **Active design** shows the wing study, propulsion inputs, selected chain speed and per-device limits. Motor temperature uses steady loss above ambient. Controller temperature uses steady loss above the peak bay temperature. A combined thrust-stand fit cannot separate the two losses, so individual temperature estimates are unavailable. Drive warnings leave the operating point visible. Every model input says where it comes from: *assumed* for Studio's default, *imported* from a file, *fitted* on a flight, a thrust-stand sweep or discharge recordings, or *source not recorded*. Neighbouring inputs with the same basis give it once, after the last of them. A propeller's measured curve and its diameter have separate bases, because you can enter another diameter. A measured flight's own aircraft gives the basis from its list of inputs. An input that the list leaves out says so, unless it has Studio's default. Studio does not record how a value was set. One that equals the default therefore counts as the default. Any other says *source not recorded*, unless it matches an import or a fit that the workspace still shows. You may have typed it, or an earlier import or fit may have left it. Note its source beside the report.
2. **Design sweep** compares the entered combinations. The optimum must meet every active limit at one speed. A design may still qualify at another tested speed. An infeasible row shows one operating point to help explain the exclusion. A refused row has no solved operating point. The result says nothing about untested combinations or speeds.
3. **Independent flight test** starts from the frozen aircraft and settings. The level-flight curve uses the frozen altitude and zero climb before measured voltage is available. The comparison tables use each recorded condition. Flight A fits the extra drag area. Each withheld prediction on A omits that point and fits the rest. Flight B tests the original model and the model calibrated on A without refitting. Compare the scored point counts and refusals before comparing errors. A lower error over fewer points can be misleading.
4. **Working flight comparison** follows the current selection. Its inputs can differ from both the active design and the frozen model. Applying a working fit leaves the frozen prediction unchanged.

For each scored point, subtract measured battery power from predicted battery power. Bias is the arithmetic mean of those differences. The percentage beside it divides the bias by the mean measured power of the scored points, as the flight test card does. To recover the root mean square error, square the differences, average them and take the square root. The report rounds values for display. Studio calculates the scores before rounding. Check the source names and simulation labels, and confirm the two recordings represent different flights of the same aircraft.

## Repeat a result

For a worked example, choose **Flight test** in **Aerodynamics** and select the AtlantikSolar speed sweep in **Flight**. Use **Freeze prediction**, **Fit current flight as A**, then the flight B button to test the dawn flight. Export with the attachment. Both models cover seven points on B. The original root mean square error is 6.97 W and the model fitted on A gives 2.89 W. The bias falls from +6.04 W (+13.7%) to +1.13 W (+2.6%).

In the original HTML file, use **Download experiment.aero** at the end. In the same Studio version, choose **Open experiment…** in Aerodynamics and select the downloaded file. Studio repeats the calculations and checks the saved results. The experiment data hash identifies the content. The attachment hash covers the complete downloaded file. Neither hash establishes authorship or when a prediction was made.

## Before sharing

The report itself shows file names, source hashes, settings and power observations. The optional attachment also contains the saved experiment, which can include your selected flight signals, imported tables and fits, even when a bundled comparison is on screen. Check what you have permission to share. For a smaller report, omit the attachment. A printout cannot carry the embedded experiment.

See [electric endurance](endurance.md), [design sweeps](design-sweeps.md) and [flight power](flight-power.md) for the calculation methods and limits.
