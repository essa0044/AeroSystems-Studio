# Engineering workbench research

This release uses public descriptions of three engineering tools and firsthand user feedback. The features run locally in AeroSystems Studio’s own models. A named reference does not imply product integration, vendor approval, or equivalent fidelity.

## Ideas adapted from the reference tools

| Reference | Published workflow | Implementation in Studio |
| --- | --- | --- |
| AFSIM | Develop scenarios, record and replay results, and compare cases across a design space. [DCS description of AFSIM](https://www.dcscorp.com/products/afsim/) | The systems trade-study runner executes a repeatable matrix of environmental and fault conditions against a frozen aircraft. It exports the scenario, model inputs and results. The Cessna and survey labs retain their own flight replay. |
| Ansys Systems Tool Kit | The Analysis Workbench represents conditions as time intervals and exposes results to reports and graphs. [STK Analysis Workbench tutorial](https://help.agi.com/stkEngineOnUNIX/Content/training/STKAnalysisWorkbenchTools.htm) | A study lists the time intervals when a battery reserve or temperature limit is crossed or demand goes unserved. Select a case to inspect its time history or export the interval table. |
| MathWorks Aerospace Blockset | Environment, vehicle and mathematical models can be connected in reference experiments with visualization. [Aerospace Blockset](https://www.mathworks.com/products/aerospace-blockset.html) | In the aerodynamics lab, altitude sets atmosphere properties, speed and chord set Reynolds number, the wind-tunnel data supply coefficients, and wing geometry sets force estimates. The bench structures lab can use an installed component’s mass as its load. |

## What users reported

These are individual accounts, including a product review and user-support questions. They shaped specific features without establishing how common each concern is.

| Evidence | Feature delivered |
| --- | --- |
| A university intern reviewing Simulink described the extra window for finding blocks as cumbersome. [Daniel M., Capterra review, August 2, 2023](https://www.capterra.com/p/246661/Simulink/reviews/) | A searchable equipment workspace shows the matching products, field values, units, and source notes together. Install directly into the active aircraft. |
| A Simulink user wanted to see time-domain responses across several parameter choices from a multiple-simulation run. [MATLAB Answers discussion](https://uk.mathworks.com/matlabcentral/answers/2174072-time-domain-responses-of-multiple-simulation-with-different-model-s-paramters) | Trade studies overlay all case histories. Selecting a result row highlights its trajectory and shows its threshold intervals. |
| A user comparing recorded and simulated series asked for mean error and root-mean-square error. [Ali Saremi, MATLAB Answers](https://www.mathworks.com/matlabcentral/answers/838148-performance-measures-comparing-measurement-data-with-simulation-data) | Import measured samples, inspect timestamp overlap, and export bias, RMSE and individual residuals in physical units. |
| An OpenVSP user needed help interpreting speed and density units. [OpenVSP user discussion](https://groups.google.com/g/openvsp/c/-0_XFiGhSEM) | The labs display units with quantities, record them in table headers and CSV column names, and expose tested conditions beside catalogue ratings. |
| A student wanted numerical wind-tunnel measurements to compare with theory in Python. [Aerospace engineering discussion](https://www.reddit.com/r/AerospaceEngineering/comments/fznojc/) | The Aerodynamics workspace includes the original E387 measurement rows, the working interpolation, model equations, and CSV export. |

## Interpreting results

The regression suite checks that the program implements its stated models and that exports can be reproduced. The [model evidence register](model-evidence.md) identifies measured inputs, theoretical models, simulation assumptions and outstanding validation needs for each workspace. Evaluating a safety-critical or operational application requires separate evidence for that particular aircraft, installation, environment and decision.
