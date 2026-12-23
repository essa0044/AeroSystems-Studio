# First experiments

Studio opens on **Home**. Start there to fly in the Sandbox, compare a prediction with measurements, pick a university lab or try a prepared case.

## Sandbox

1. Select **Open the Sandbox**. You are behind a Cessna 172P that is already flying.
2. Press **Cut the power** and watch. The sentence below the picture says how far the Cessna glides for the height that it gives up.
3. Press **Stall it**. The wing gives up at 88 km/h. In **Change**, set **Wing area** to 200 %, go back to **Try** and press **Stall it** again: now it is 61 km/h.

Keys, three lessons and the list of aircraft: [Sandbox](sandbox.md)

## Test an aircraft prediction

1. From a fresh session select **Start two-flight test**. Studio selects the recorded AtlantikSolar speed sweep and takes you to **Two-flight test**. Its numbered buttons follow one another, and the line above them says what each one found. Before fitting, write down whether you expect the model to improve on a different flight.
2. Select **Freeze prediction**, **Fit current flight as A**, then **Test on dawn flight**. Flight B has seven scored speeds. Compare the errors before and after the fit. Open **Flight B at each airspeed** and look for a speed where fitting made the prediction worse.
3. Choose **Save experiment…** for a replayable `.aero` file. Choose **Project → Export engineering report…** for an offline HTML report. You decide whether to attach the experiment, which can include a private log.
4. On **Home**, choose **Continue flight test** to return to existing work. Studio keeps the current design, flight selection, frozen inputs and results. To reproduce the worked case after editing your aircraft, save it and start a fresh session.

**Design aircraft** opens **Aerodynamics**, which has four steps: **Wing**, **Endurance**, **Optimise** and **Flight test**. Enter the wing first, then choose **Endurance** to review the propulsion and battery assumptions. **Plan a test** opens an [offline planning sheet](flight-test-plan.md). For your own measurements, see [flight log requirements](flight-power.md#what-the-log-needs).

Select a lab in **University labs**, then choose **Open worksheet** to read the instructions alongside the workspace. [All five labs](university-labs.md)

## Trainer flight

1. In the sidebar, open **Trainer flight** under **Simulation** and choose **Compare both aircraft**. Studio trims the Cessna 172P and Piper J-3 Cub for their own cruise speeds at 3,000 ft, then cuts both throttle commands by 15 percentage points at 5 seconds.
2. Select **Altitude MSL (ft)** in the results chart. Use the replay slider to inspect each aircraft at 5 and 40 seconds. Which one loses more altitude? Switch the aircraft in the list beside **Replay** to see each model's flight path and bank.
3. Use the **Trainer flight** guide for the starting conditions and expected results. Export each aircraft's telemetry to compare the values side by side. [Trainer flight guide](trainer-flight.md)

## Crosswind survey

1. Choose **Compare steering methods**. The common run uses two aircraft in line abreast at 35 m/s for 90 s in steady crosswind.
2. Move the playhead to the end and compare **Final error (m)** across all four methods. Use **Outside tolerance (s)** to see whether a method stayed near its lane throughout the run.
3. Change the wind field and repeat the comparison with the same airspeed and formation. In a **Sheared crosswind** the two aircraft drift differently, so each has its own row in the table. The chart and exported CSV keep the methods together under the same conditions. [Survey model and units](model-evidence.md#survey-flight)

## Cold-battery endurance

1. Choose **Check battery endurance**. The Electrical loads worksheet opens the battery bench project at 0 °C with a sustained 16.56 W essential-bus load. Its estimated endurance is about 510 min.
2. Change **Ambient temperature** to 25 °C and compare the estimated 600 min. The worksheet uses ambient as the battery's pack temperature.
3. Open **Measured battery** for a separate experiment using recorded terminal-voltage traces. The bench estimate uses a lead-acid pack model. The observed traces in the measured lab come from a lithium-ion cell. [Bench project](../examples/battery-temperature-bench.json) · [Electrical loads guide](electrical-loads.md) · [Measured lab guide](measured-battery-lab.md)

Use **Open project…** on **Home** to resume an aircraft project. Use **Save project as…** in the Project menu to keep an editable copy of a worked project.
