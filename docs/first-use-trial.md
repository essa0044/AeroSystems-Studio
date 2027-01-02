# First use on a clean Windows machine

Use one copy of this sheet per trial. It is a blank protocol. A completed record requires a first-time participant using the downloaded Studio build on a clean Windows x64 machine.

## Prepare the trial

1. Choose a participant who has never used Studio. Use a fresh Windows environment without a Studio checkout, existing Studio settings or a development environment prepared for the test. Record a participant code instead of a name.
2. Follow the [Windows download guide](windows-download.md) together. Record the version on [GitHub Releases](https://github.com/essa0044/AeroSystems-Studio/releases), ZIP name and published SHA-256. In PowerShell, compare the result of `Get-FileHash -Algorithm SHA256 -LiteralPath 'path-to-downloaded.zip'` with the published value. Stop and record a mismatch before launching.
3. Use **Extract All**. Read the version and full commit from **Build information.txt**. Open **AeroSystems Studio.exe** in the extracted folder. Record download and launch problems separately. Choose **Not now** for the optional tutor. Check that the exercises work offline.

| Record | Observation |
|---|---|
| Trial date, participant code and observer | |
| Windows version, architecture and clean environment | |
| Package run URL, ZIP name and version | |
| Full source commit | |
| Published and observed SHA-256 | |
| Download, extraction and launch elapsed time | |
| First launch, security prompts or errors | |

## Five-minute Sandbox first-use observation

Run this separately from the 30-minute exercises below, with someone who has never used Studio. Use a clean Windows x64 environment and the download, hash and launch checks above. Use [0.5.0 build 373](https://github.com/essa0044/AeroSystems-Studio/releases/tag/v0.5.0) or a later release with the Sandbox. Record the version and full commit. Send participants the release page directly so they do not see the worked answers in the README before timing.

Give the participant this task when they first see **Home** and start the timer at that moment.

> Open the Sandbox, try a stall, then change the wing area to 200% and try the stall again. Tell us what changed.

Allow five minutes. Let the participant navigate unaided without pointing out controls or prompting. They may use the built-in guide. Stop the timer when they report the result or five minutes elapse. Note the first hesitation and where they stopped, using their own words if they volunteer them. After timing, ask what they expected at that point. Record any assistance or errors and whether the task was completed. Keep raw notes private and use a participant code only. Do not enter observations until the trial has taken place.

| Blank observation record | Result |
|---|---|
| Date and participant code | |
| Windows version, clean environment, build commit and ZIP identity | |
| Time Home first appeared, elapsed time and completion status | |
| First hesitation and where the participant stopped | |
| Participant's own words and expectation after timing | |
| Reported change, assistance or errors | |
| Private evidence location, if retained | |

## Time both exercises

The roadmap target is **under 30 minutes total** for steering and the instrumentation study. Give the participant the two tasks below. Start one timer when they see the first task with Studio open. Record the steering split and stop when they report the instrumentation result. Include time spent finding guides, correcting mistakes and waiting for calculations. Leave the timer running through assistance and record any hints. If a task cannot be completed, record the last step reached and elapsed time.

1. **Steering comparison.** From **Home**, use **Compare steering methods**. Compare the four final errors in metres and the time outside tolerance in seconds. Name the method with the smallest final error and report its value. Use the [first experiments guide](first-experiments.md) if needed.
2. **Instrumentation study.** Open `Examples/instrumentation-bench.json`. In **Trade studies**, run the 480-minute bench for ambient temperatures of 15, 25 and 35 °C and generation outages beginning at 0, 30 and 60 min. Select the 25 °C and 30 min case. Report when the battery empties and the energy demand left unmet in Wh. The [study guide](workbench-guide.md) describes the controls.

| Timed observation | Result |
|---|---|
| Start, steering split, finish and combined elapsed time | |
| Steering method, final error (m), time outside tolerance (s) | |
| Number of study cases, battery empty time (min), unmet demand (Wh) | |
| Assistance, retries, blockers and participant comments | |
| Both tasks completed correctly in under 30 minutes? | |

## Observer checks after timing

Check the steering result against the four displayed rows. Expect nine bench cases. The current [instrumentation example](workbench-guide.md#an-instrumentation-bench) gives about 340.47 min from the start and 70.36 Wh unmet for the chosen case. Keep these reference values out of the participant's task sheet until timing ends.

| Additional check | Pass, fail or blocked, with notes |
|---|---|
| Open **Help → Workspace guide** offline and read the current workspace instructions. | |
| In **Trainer flight**, use **Compare both aircraft** and inspect both altitudes at 5 s and 40 s in the [trainer exercise](first-experiments.md#trainer-flight). | |
| In [Measured battery](measured-battery-lab.md), export the one-page PDF and run data. Open the PDF. Under **Use your own data**, use **Open run…** to check the JSON reproduces the cutoff error. | |
| Record evidence file names and any follow-up issues. | |

Retain the completed record with the build identity and evidence. A successful automated package check confirms the tested build launches. Only a timed human trial can establish first-use completion.
