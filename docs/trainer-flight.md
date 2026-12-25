# Trainer flight

Select **Cessna 172P** or **Piper J-3 Cub** in Trainer flight. **Run flight** trims the selected aircraft for level flight in the standard atmosphere, then integrates its response in JSBSim. Under **Experiment**, choose a throttle reduction or leave the controls at their trim settings. **Altitude, speed, wind and loading** holds the other inputs. To add a crosswind there, set a wind target from 270° true. Wind ramps toward true east from 5 to 10 seconds.

Under the replay, **The flight in numbers** lists what changed over the run, and **Flight physics at this moment** explains the sample that the replay shows.

| JSBSim model | Cruise altitude MSL | Calibrated airspeed | Loading |
|---|---:|---:|---|
| [Cessna 172P](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/c172p/c172p.xml) | 2,000–6,000 ft, default 4,000 ft | 80–105 KCAS, default 95 KCAS | 180 lb left-seat pilot and 200 lb initial fuel. Optionally add up to 54 kg at the model's baggage station, 95 in aft of datum. |
| [Piper J-3 Cub](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/J3Cub/J3Cub.xml) | 2,500–3,500 ft, default 3,000 ft | 60–67 KCAS, default 65 KCAS | 137.22 lb centreline pilot and 65 lb initial fuel. The model defines no baggage point mass. |

These are experiment input ranges checked for cruise trim in JSBSim 1.3.3. The survey editor's equipment is combined at the Cessna's baggage station when selected, so the editor's distributed mass and station do not carry across directly. The optional wings-level PI controller, **Hold wings level**, was tuned for the Cessna and is available on that aircraft.

## Compare the throttle step

You can also run this comparison in the [Sandbox](sandbox.md#compare-the-trainers). Select the two trainers and **Trainer throttle step** to plot their responses and save both traces in one CSV file. **Trainer crosswind** uses the same cruise starts and holds the controls at trim while the west wind builds to 10 kt between 5 and 10 seconds.

Choose **Compare both aircraft**. Both models trim at 3,000 ft MSL, at their own default cruise speeds, with model-standard pilot and fuel, zero added payload and calm air. Each starts at its own trimmed throttle position. At 5 seconds both throttle commands drop by 15 percentage points. Elevator, aileron and rudder commands stay at their trimmed values. The run lasts 40 seconds. The comparison fills the experiment controls with these settings for the selected aircraft.

The teal trace shows the experiment's selected aircraft and the amber trace shows the other model. Choose a chart channel to inspect each model's response. The list beside **Replay**, which appears with a comparison, switches the illustrative exterior, geographic track, sample readouts and model notes between the two runs. **Export CSV…** exports the replayed aircraft with the model identifier, case conditions, units and successive telemetry samples.

| JSBSim 1.3.3, at 40 seconds | Cessna 172P at 95 KCAS | Piper J-3 Cub at 65 KCAS |
|---|---:|---:|
| Initial gross mass | 852.75 kg | 438.72 kg |
| Throttle command | 68.5% → 53.5% | 66.9% → 51.9% |
| Altitude change | −270 ft | −122 ft |
| Calibrated airspeed change | −2.4 kt | −0.6 kt |
| Final right bank | 8.8° | 5.9° |
| Final true heading | 32.8° | 31.2° |

## Export a JSBSim aircraft

With the trainer and loading selected, open **Use this aircraft in JSBSim** and
click **Export JSBSim aircraft…**. This exports the current inputs, not the replayed aircraft or the last run;
a completed run is not required. The ZIP contains the aircraft XML, required
engine, propeller and control data, upstream notices and `provenance.json`.
Extract it into an empty directory and follow the included `README.txt` to
load it in JSBSim 1.3.3. The ZIP is data only and does not include JSBSim
itself. There is also a Python entry point, `aerostudio.jsbsim_export.save_aircraft`.

To generate a new electric aircraft from an Aerodynamics design, see [JSBSim aircraft from an Aerodynamics design](jsbsim-airframe.md).

- **C172P:** Studio maps selected equipment to the baggage point mass, or
  leaves it empty. The station is 95 in aft of datum. JSBSim computes loaded
  mass, centre of gravity and inertia from the same base XML and point masses
  as in Trainer flight. The distributed equipment locations from the Editor
  are not exported.
- **J-3 Cub:** its original loading is retained, since the model has no
  equipment station.
- **Aerodynamics:** each named aerodynamic expression is listed by axis and
  XML name, with a digest of its canonical XML and its lookup tables. These
  identify unchanged upstream terms, not new measurements or fitted
  coefficients. The manifest also hashes the exported model files. The
  exporter refuses model files that differ from the reviewed JSBSim version.

Only the two civilian reference trainers are supported. This does not turn a
custom Studio wing or model into a new aircraft, and it does not export
telemetry, autopilot settings, wind, or initial conditions. As the original
model notes explain, these configurations are for education and simulation,
not manufacturer-approved flight models. Tests extract the ZIP, load it in
JSBSim and compare mass, CG, all inertia terms and short cruise behaviour
with Studio's reference setup.

## Model scope

JSBSim performs full cruise trim on the longitudinal and lateral axes, integrates the six-degree-of-freedom motion at 60 Hz and records one sample per second. It computes dynamic pressure as *q* = ½ρ*V*² using atmospheric density ρ and true airspeed *V*. Each aircraft XML defines its own geometry, coefficient tables and functions. Aerodynamic terms scale as *qSC* for forces and *qSℓC* for moments, where *S* is reference wing area, *ℓ* is a reference length and *C* is the corresponding coefficient. Individual terms can use a model-specific pressure, such as the Cub's propeller-induced pressure contribution to pitch and yaw.

The shared input is the change in normalized throttle command. Each engine and propeller model translates its throttle setting and flight state into its own thrust, rotational speed and torque. The different cruise speeds, loading, propulsion and aerodynamic coefficients all contribute to the observed response. The exterior shapes and procedural terrain illustrate simulated positions and attitudes. The results describe these educational JSBSim configurations under the stated assumptions.
