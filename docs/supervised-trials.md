# Supervised student and lecturer trials

This is a blank protocol for Phase 8.7. No participant results have been collected. Keep the [clean Windows first-use trial](first-use-trial.md) separate. Automated checks and time spent installing the application are separate from task time.

## Prepare a fair comparison

1. Ask a lecturer to name the current course workflow, versions, usual reference materials and a meaningful saving in preparation or marking time. Before sessions begin, agree on the time limit, what help is allowed, what counts as a correct answer and the largest acceptable loss of accuracy. Write these decisions down.
2. Use the same computer, instructions, evidence and output requirements for both methods. Start with a working installation and a fresh project. Record Studio's build and commit, operating system, tool version and prior experience. Include setup and import work required by the task. Record installation issues separately.
3. Alternate which tool participants try first. Use equivalent unseen tasks when available. If the second attempt repeats the data, mark it as a repeat and report first attempts separately. If the current workflow cannot run a comparable case, mark it unavailable and explain why.
4. Explain the observation and obtain agreement before starting. Participation is voluntary and separate from grading. Use invented student IDs for the exercise and a random session code for observations. Keep the completed [CSV form](../examples/trial-observations.csv) outside the repository. Omit names, email, personal files, free-text identifiers and screen recordings.

## Student task

Read the following prompt without pointing out controls or showing a worked answer.

> You have an AtlantikSolar speed sweep and a separate dawn flight. Predict whether calibration on the first will improve the second. Preserve the original prediction, fit on the sweep, test on the dawn flight and save the comparison so a classmate can check it. Report the supported count and power RMSE before and after fitting. Identify one speed where the result differs from the overall trend and explain why this test alone cannot validate a whole aircraft.

Start the timer as the participant receives the prompt. Stop at hand-in, withdrawal or the agreed limit. Give no hints on the first attempt. Record each request for help and the stage at which work stopped. If assistance is then offered, log the intervention and any recovery as a separate assisted attempt. A wrong answer at hand-in is a completed attempt with errors.

Use the [Lab 4 key](teaching-04-flight.md) after timing. Check the saved prediction, distinct recordings, point count, errors with units and interpretation. Score interpretation from 0 to 2, one point for the counterexample and one for a defensible limitation. Keep this score separate from calculation accuracy.

## Lecturer task

Use a synthetic roster and the same set of known cases in each workflow. Prepare one complete submission, one without B, one absent submission and one unreadable file. Prepare the answer key in advance. Use copies, with an empty file for the unreadable case.

- **Preparation** runs from receiving the brief and roster to a student-ready assignment and marking instructions. Record minutes separately from grading.
- **Marking** runs from opening the submissions to a saved decision and feedback for every student. Include the time to check interpretation. Record the roster size, correctly classified cases and false passes. Verify the complete and incomplete submissions against [the grading checks](grader.md#7-aerodynamics-experiments).
- Record manual corrections, help requests and the time needed to resolve them. Ask what would still prevent use in a course.

## Optional benchmark timing

For [the two benchmark cases](benchmarks.md), provide the same registered inputs and task sheet to each tool user. Time from receipt to the supported count, bias and RMSE with units. Record each case and tool separately. Distinguish adapting a script or spreadsheet from building one, and keep machine execution time separate.

## Record and report

Use one CSV row per task and method. Record elapsed seconds even for unfinished attempts. Use `complete`, `timeout`, `stopped` or `unavailable`. Count interventions, errors and false passes. Leave inapplicable fields empty. Record short category codes for blockers, such as `import`, `flight-selection`, `units` or `export`. Delete observations if a participant withdraws consent.

Report the number attempted, completed unassisted, completed with help and correct. Show the median and range of times for correct unassisted attempts with the sample size. Compare paired times only when both outcomes are correct. Show preparation and total marking time separately, plus seconds per roster entry. Report failures, first-attempt order and prior experience alongside any time saving. Publish only agreed aggregates. A pilot decision needs real course evidence.
