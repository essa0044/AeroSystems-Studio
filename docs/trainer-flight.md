# Trainer flight

Select **Cessna 172P** or **Piper J-3 Cub** in Trainer flight. **Run flight** trims the selected aircraft for level flight in the standard atmosphere, then integrates its response in JSBSim. Choose a throttle reduction or leave the controls at their trim settings. To add a crosswind, set a wind target from 270° true. Wind ramps toward true east from 5 to 10 seconds.

| JSBSim model | Cruise altitude MSL | Calibrated airspeed | Loading |
|---|---:|---:|---|
| [Cessna 172P](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/c172p/c172p.xml) | 2,000–6,000 ft, default 4,000 ft | 80–105 KCAS, default 95 KCAS | 180 lb left-seat pilot and 200 lb initial fuel. Optionally add up to 54 kg at the model's baggage station, 95 in aft of datum. |
| [Piper J-3 Cub](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/J3Cub/J3Cub.xml) | 2,500–3,500 ft, default 3,000 ft | 60–67 KCAS, default 65 KCAS | 137.22 lb centreline pilot and 65 lb initial fuel. The model defines no baggage point mass. |

These are experiment input ranges checked for cruise trim in JSBSim 1.3.3. The survey editor's equipment is combined at the Cessna's baggage station when selected, so the editor's distributed mass and station do not carry across directly. The optional wings-level PI controller was tuned for the Cessna and is available on that aircraft.

## Compare the throttle step

Choose **Compare throttle step**. Both models trim at 3,000 ft MSL, at their own default cruise speeds, with model-standard pilot and fuel, zero added payload and calm air. Each starts at its own trimmed throttle position. At 5 seconds both throttle commands drop by 15 percentage points. Elevator, aileron and rudder commands stay at their trimmed values. The run lasts 40 seconds. The comparison fills the experiment controls with these settings for the selected aircraft.

The teal trace shows the experiment's selected aircraft and the amber trace shows the other model. Choose a chart channel to inspect each model's response. The replay selector switches the illustrative exterior, geographic track, sample readouts and model notes between the two runs. **Export CSV…** exports the replayed aircraft with the model identifier, case conditions, units and successive telemetry samples.

| JSBSim 1.3.3, at 40 seconds | Cessna 172P at 95 KCAS | Piper J-3 Cub at 65 KCAS |
|---|---:|---:|
| Initial gross mass | 852.75 kg | 438.72 kg |
| Throttle command | 68.5% → 53.5% | 66.9% → 51.9% |
| Altitude change | −270 ft | −122 ft |
| Calibrated airspeed change | −2.4 kt | −0.6 kt |
| Final right bank | 8.8° | 5.9° |
| Final true heading | 32.8° | 31.2° |

## Model scope

JSBSim performs full cruise trim on the longitudinal and lateral axes, integrates the six-degree-of-freedom motion at 60 Hz and records one sample per second. It computes dynamic pressure as *q* = ½ρ*V*² using atmospheric density ρ and true airspeed *V*. Each aircraft XML defines its own geometry, coefficient tables and functions. Aerodynamic terms scale as *qSC* for forces and *qSℓC* for moments, where *S* is reference wing area, *ℓ* is a reference length and *C* is the corresponding coefficient. Individual terms can use a model-specific pressure, such as the Cub's propeller-induced pressure contribution to pitch and yaw.

The shared input is the change in normalized throttle command. Each engine and propeller model translates its throttle setting and flight state into its own thrust, rotational speed and torque. The different cruise speeds, loading, propulsion and aerodynamic coefficients all contribute to the observed response. The exterior shapes and procedural terrain illustrate simulated positions and attitudes. The results describe these educational JSBSim configurations under the stated assumptions.
