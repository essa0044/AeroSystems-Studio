# Workspace guide

**Guide**, beside a page's title, shows the section of the page in front of you: what it is for and how to get a first result from it. The links lead to the worked examples, equations, sources and limits.

The **Sandbox** has about 40 real aircraft to fly. What you change there stays there.

Studio also keeps two aircraft of its own. **Configuration** holds a light aircraft with its equipment, which the pages for systems, loads and structures use. **Aerodynamics** designs a small electric aircraft.

## Home

The place to start. Each button opens a page with everything it needs filled in.

1. Select **Open the Sandbox** to fly an aircraft, change it and see what happens.
2. Or try one of the examples below it, such as **Start two-flight test**. Studio predicts how much power a real aircraft needs, and two recorded flights show how good that prediction is.
3. Select **Design aircraft** when you want to enter an aircraft of your own.

Worked examples: [First experiments](first-experiments.md). For a class: [University labs](university-labs.md).

## Sandbox: Try

Fly real aircraft, from a small drone to a jumbo jet, and find out what happens when something goes wrong.

1. Choose an aircraft in the list at the top. It is in the air at once.
2. Press the green button and watch, or select **Skip to the result**. The sentence below the picture then says what came of it.
3. Press the others. **What each button does** explains them.

**Start again** begins a new flight, and **10× speed** makes time pass faster. **Build your own…** makes an aircraft from a few numbers.

**Sources and method** says who made the flight model and what it leaves out.

Keys, lessons and the list of aircraft: [Sandbox](sandbox.md).

## Sandbox: Fly

Take the controls. An autopilot keeps the aircraft steady until you press a key.

1. Click the picture. Turn with the left and right arrow keys, and climb and sink with up and down.
2. Let go of the keys, and the aircraft steadies itself.
3. Untick **Hold height**, **Hold speed** or **Hold heading** to set the nose, the power or the bank yourself.
4. Tick **Fly without help** to switch the autopilot off.

In a glider, up and down raise and lower the nose. **Save this flight** keeps the flight for a spreadsheet.

All keys: [Sandbox](sandbox.md#keys).

## Sandbox: Change

Give the aircraft a larger wing, more weight or a storm, and watch what it does.

1. Move a slider. It works at once, while the aircraft flies.
2. Go back to **Try** and press a button that you know. What is different?
3. In **Compare**, set the changed aircraft beside the one as it was built.
4. **Undo all changes** gives you the original back.

**Balance** moves the centre of gravity. The further aft it is, the less the aircraft steadies itself. **Start from another height or speed** counts from the next **Start again**.

What each slider does: [Sandbox](sandbox.md#what-the-sliders-change).

## Sandbox: Compare

Let two aircraft do the same, and see how they differ.

1. Choose the other aircraft under **Compare with**. If you have changed yours, the first in the list is the same aircraft as it was built.
2. Choose an experiment under **Both do this** and select **Compare**.
3. Read what each one did. The table has the numbers, and **Chart** chooses what the chart shows.

Both start a new flight. The other aircraft gets your wind and turbulence. Pair the Cessna 172P and Piper J-3 Cub for a [throttle step](sandbox.md#compare-the-trainers) with fixed cruise settings in calm air.

**Save as CSV…** keeps both flights for a spreadsheet.

Three lessons for a class: [Sandbox](sandbox.md#three-lessons).

## Configuration

What is installed in the aircraft, where it sits and what it weighs.

1. Select an item under **Equipment**, or its dot in the picture.
2. Change its **Mass**, its ratings or its **Station**, which is its distance from the nose. The figures at the top follow.
3. Read the line under **Centre of gravity**. It says whether the aircraft still balances inside its limits.
4. Select **+ Add** for a new item, or install one with published ratings from the **Equipment library**.

Equations, sources and limits: [Mass properties](mass-properties.md) and [Model evidence](model-evidence.md#configuration-component-library-and-architecture).

## Equipment library

Real equipment, with the ratings that its manufacturers publish.

1. Type a name in the search box, or choose a category.
2. Select an item to see its mass, its power and its other ratings.
3. Select **Install on aircraft** to add it to **Configuration**.

Select a value in the table, and **Sources and method** shows where it comes from.

Equations, sources and limits: [Equipment data](component-data.md).

## Architecture

A diagram of what powers what. The sources are on one side of the bus and the loads on the other.

1. Read **Generation margin** at the top. Above zero, the generators can feed every load at once.
2. Select a box to edit that item in **Configuration**.

Equations, sources and limits: [Model evidence](model-evidence.md#configuration-component-library-and-architecture).

## Electrical loads

Which equipment stays powered in each phase of the flight, also after a failure.

1. Choose the **Flight phase** and the **Electrical state**, such as **Single source failed**.
2. Read the first line under **Power for the loads**. It says whether every load is served. The table shows the same for each bus.
3. Open **Load schedule** to change when a load runs and which loads are kept on first.

Equations, sources and limits: [Electrical loads](electrical-loads.md).

## DC feeder

How much voltage a cable loses on its way to the load.

1. Start with the reference bench, or choose **Installed equipment** under **Circuit** to use your aircraft.
2. Set the **Conductor area** and the **Load demand**.
3. Read the line under **Branch power balance**. It says whether the voltage drop is within its limit and which conductor area would be enough.

Equations, sources and limits: [DC feeder](dc-feeder.md).

## Trainer flight

Fly a Cessna 172P or a Piper J-3 Cub and see how it responds when the throttle drops.

1. Choose the **Aircraft** and select **Run flight**.
2. Watch the **Replay**. The list above the chart chooses what the chart shows.
3. Select **Compare both aircraft** to fly the same change of throttle in each.

**Altitude, speed, wind and loading** holds the other settings.

Equations, sources and limits: [Trainer flight](trainer-flight.md).

## Survey flight: Steering

An aircraft should fly straight along its lane, but the wind pushes it sideways. Compare four ways to steer.

1. Choose a **Wind field** and a **Flight strategy**. The result follows at once.
2. Read **Peak error**, the farthest that the aircraft gets from its lane.
3. Tick **Compare all steering methods** to see the four side by side.

Equations, sources and limits: [Model evidence](model-evidence.md#survey-flight).

## Survey flight: Mission

A camera aircraft covers an area in parallel lines. See what the camera misses and how much battery energy the flight takes.

1. Set the area, the height and the wind, then select **Fly mission**.
2. Read **Area covered** and **Gaps**. The map marks the gaps in red.
3. Change **Steering on lines** to **Heading hold** and fly again. The wind now carries the aircraft off its lines, and the camera misses much of the area.

**Battery energy** says where the figure for the power comes from. It can use your aircraft from **Aerodynamics**.

Equations, sources and limits: [Survey missions](survey-missions.md).

## Systems lab

Run the aircraft for a while, cause a fault, and watch its battery and the temperature of its equipment bay.

1. Set the **Duration** and choose a **Fault**, such as **Generator outage**.
2. Select **Run scenario**.
3. Read **Final charge**, **Peak bay temperature** and **Unserved energy**, which is what the loads needed and did not get.
4. Select **Pin baseline**, change something and run again. The chart shows both runs.

Equations, sources and limits: [Model evidence](model-evidence.md#systems-lab-and-trade-studies).

## Aerodynamics: Wing

How much a wing lifts and how much drag it makes, from wind-tunnel measurements.

1. Enter the **True airspeed**, the **Wing chord**, the **Wing planform area** and the **Supported mass**.
2. Read **Lift minus weight**. Above zero, the wing carries more than the aircraft weighs.
3. Set **Mode** to **Solve for level lift** and Studio finds the angle at which the two are equal.

The other steps fly this wing.

Equations, sources and limits: [Airfoil measurements](aerodynamics-data.md). Your own curves: [Polar imports](polar-imports.md).

## Aerodynamics: Endurance

How long and how far the aircraft flies on its battery.

1. Choose the **Propeller**, the motor and the cells.
2. Read **Endurance** and **Range** at the airspeed above them. **Best endurance speed** goes to the airspeed that flies longest.
3. The chart shows every airspeed. In the shaded parts Studio gives no answer, because its data end there or a limit is exceeded.

**Every step at this airspeed** lists the calculation from the lift to the battery.

Equations, sources and limits: [Electric endurance chain](endurance.md). Your own files: [Whole-aircraft polars](aircraft-polars.md) and [battery recordings](cell-profile.md).

## Aerodynamics: Optimise

Try many designs at once and find the best one.

1. Choose two inputs to vary and give each a few values.
2. Choose what to **Optimise for** and select **Run design sweep**.
3. Each cell of the grid is one design, and the best one is marked. Select a cell to read about it.

**Limits** rules out designs, such as those that weigh too much. **Bounded design search** varies up to four inputs at once.

Equations, sources and limits: [Design optimisation](design-sweeps.md).

## Aerodynamics: Flight test

Check the prediction against a real flight.

1. Choose a recorded flight under **Flight**, or select **Compare with flight log…** to open a log of your own.
2. Read **Mean error**. The chart shows the predicted and the measured power at each airspeed.
3. For a fair test, use a second flight. Select **Freeze prediction**, then **Fit current flight as A**, then test on flight B. The fit has not seen flight B, so its error there is the one to trust.

Equations, sources and limits: [Flight power check](flight-power.md). Before you fly: [Plan a flight test](flight-test-plan.md).

## Measured battery

How well one discharge of a cell predicts the next, with recordings that NASA made.

1. The first recording is the prediction. Choose the second one under **NASA run**.
2. Read **Cutoff error**, the time between the predicted end of the discharge and the measured one.
3. For a cell of your own, **Import CSV pair…** is under **Use your own data**.

Equations, sources and limits: [Measured battery lab](measured-battery-lab.md).

## Structures

Clamp a beam at one end, load the other end and see how far it bends.

1. Choose the **Material** and the **End load**, a test mass or an item of your aircraft.
2. Set the **Free span**, the **Section width** and the **Vertical depth**.
3. Read **Tip deflection** and **Safety factor**. Below 1, the stress is above the yield strength and the beam does not spring back.
4. Select **Pin baseline** to keep the curve and compare another beam with it.

Equations, sources and limits: [Structural materials](structures-data.md).

## Trade studies

Run the scenario of **Systems lab** many times, at other temperatures and with its fault at other times, and compare the cases.

1. Enter the temperatures and the times of the fault, separated by commas.
2. Set **Bay limit** and **Charge floor**, the limits to compare with.
3. Select **Run study**, then select a row to see its curve.

Worked example: [Start a study](workbench-guide.md).

## Uncertainty

No rating is exact. See how far the results of **Systems lab** can move when every rating varies within its range.

1. Select **Run ensemble**. Studio runs the scenario many times.
2. Read the **Median** and the two percentiles. Nine out of ten runs lie between the two.
3. Open **What matters most** to see which rating moves the result most. That is the one to measure first.
4. Before a real test, select **Record prediction…** to keep the result as it is.

Equations, sources and limits: [Systems uncertainty](uncertainty.md).

## Predictions

Lock a prediction before a test, then add what you measured.

1. In **Uncertainty**, select **Run ensemble**, then **Record prediction…** to save the result.
2. Do the test.
3. Select **Open prediction record…**, then **Attach measurement…**, and enter what you measured.

Studio shows whether the measurement lies inside the predicted band. Nobody can change or remove a measurement once it is attached.

Equations, sources and limits: [Prediction records](prediction-records.md).

## Reconciliation

One report on several tests, with how far off the predictions were and why.

1. In **Conditions**, select **Add prediction records…** and choose records that hold a measurement.
2. In **Agreement**, see the error of each outcome.
3. In **Explain and export**, write why the results differ and what you would improve, then export the report.

Equations, sources and limits: [Reconciliation report](reconciliation-report.md).

## Instructor

Set an assignment for a class and check what the students hand in.

1. In **Assignment**, enter a title, choose the base aircraft and what each student hands in, and select **Save assignment**. Open **Parameters** first if every student should get a different aircraft.
2. In **Students**, select **Import roster…** and open a CSV file with a `student_id` column. **Assign to folder…** then writes a file for each student.
3. In **Grading**, select **Grade submissions…** and choose the folder with the students' files.

All the details: [Assignments and grading](grader.md). To go with the labs: [Teaching notes](teaching-notes.md).
