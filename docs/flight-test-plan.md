# Plan a flight test

Before looking at the results, copy this table into your lab record. Use [the supplied flights](lab-04-flight.md) or two existing recordings from the same aircraft.

| Record | Decide before fitting |
| --- | --- |
| Question | What quantity will you predict and what decision depends on it? |
| Configuration | Identify the airframe, mass in kg, propeller, pack, equipment loads in W and model assumptions. |
| Evidence | Identify the calibration flight A and a different flight B. Record the sources of any fitted inputs. |
| Signals | Check time in s, true airspeed in m/s, pack voltage in V and whole-pack current in A, including sign, timing and sensor location. |
| Support | Define steady conditions, the measured speed range and which points to exclude. List exclusions with reasons. |
| Prediction | State the expected change, an acceptable power error in W and a baseline such as interpolation between adjacent measurements. |
| Scoring | Compare both models on the same supported B points. Report counts, signed bias, RMSE and the largest miss. |

In **Experiments**, select **Design aircraft** to review inputs. Use **Flight test** in **Aerodynamics** to select a recording. Choose **Freeze prediction** before fitting A. Reserve B for testing. If you tune on B, record that choice and obtain a new independent test before claiming predictive performance.

Save the experiment and the plan together. Export an engineering report to show the results. Note assumptions shared across recordings and any data used to choose the model.

[Required log channels](flight-power.md#what-the-log-needs) · [Test on a second flight](flight-power.md#test-a-prediction-on-a-second-flight) · [University labs](university-labs.md)
