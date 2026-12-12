# First experiments

Open **Experiments** and choose one of the prepared cases. Each opens with the settings below so you can begin with a comparison.

## Trainer flight

1. Choose **Compare trainers**. Studio trims the Cessna 172P and Piper J-3 Cub for their own cruise speeds at 3,000 ft, then cuts both throttle commands by 15 percentage points at 5 seconds.
2. Select **Altitude MSL (ft)** in the results chart. Use the replay slider to inspect each aircraft at 5 and 40 seconds. Which one loses more altitude? Switch the replay aircraft to see each model's flight path and bank.
3. Use the **Trainer flight** guide for the starting conditions and expected results. Export each aircraft's telemetry to compare the values side by side. [Trainer flight guide](trainer-flight.md)

## Crosswind survey

1. Choose **Compare steering methods**. The common run uses two aircraft in line abreast at 35 m/s for 90 s in steady crosswind.
2. Move the playhead to the end and compare **Final error (m)** across all four methods. Use **Time outside tolerance (s)** to see whether a method stayed near its lane throughout the run.
3. Change the wind field and repeat the comparison with the same airspeed and formation. The chart and exported CSV keep the methods together under the same conditions. [Survey model and units](model-evidence.md#survey-flight)

## Cold-battery endurance

1. Choose **Check battery endurance**. The Electrical loads worksheet opens the battery bench project at 0 °C with a sustained 16.56 W essential-bus load. Its estimated endurance is about 510 min.
2. Change **Ambient temperature** to 25 °C and compare the estimated 600 min. The worksheet uses ambient as the battery's pack temperature.
3. Open **Measured Battery Lab** for a separate experiment using recorded terminal-voltage traces. The bench estimate uses a lead-acid pack model. The observed traces in the measured lab come from a lithium-ion cell. [Bench project](../examples/battery-temperature-bench.json) · [Electrical loads guide](electrical-loads.md) · [Measured lab guide](measured-battery-lab.md)

Use **Open project…** on the experiment launcher to resume an aircraft project. Use **Save As** to keep an editable copy of a worked project.
