# Cyclone wind-tunnel and flight comparison

How well does a bench measurement predict the electrical input of the same drive in flight? TU Delft measured the same propeller, motor and electronic speed controller (ESC) in a wind tunnel and on the Cyclone aircraft. Studio uses the tunnel alone to predict right ESC input from the airspeed and rpm measured during a separate test flight.

| Result | Value |
| --- | ---: |
| Supported one-second intervals | 70 of 87 |
| Mean measured input on those intervals | 54.650 W |
| Mean predicted minus measured input | −0.185 W |
| Root mean square error | 1.846 W |
| Corrected airspeeds scored | 11.33 to 17.88 m/s |
| Measured propeller speeds scored | 6,498 to 8,948 rpm |

These are consecutive seconds of a manoeuvring flight. They span eight nearest-integer airspeed groups with unequal counts. These values are for `test.mat`. The additional recording `training.mat` has 37 of 110 supported seconds, mean input 54.787 W, bias +0.643 W and RMSE 4.095 W. Its supported samples span 9.94 to 18.00 m/s and 6,585 to 8,670 rpm. The source filenames describe the authors' split. Studio fits neither recording, and their clocks each begin at zero. The experiment measures one controller's electrical input. It cannot establish whole-aircraft battery power, thrust, shaft efficiency, drag or endurance. The [flight power check](flight-power.md) needs additional measurements for those comparisons.

## Reproduce the result

From the checkout run the following commands in the Studio environment.

```bash
python -m aerostudio.cyclone --csv cyclone-results.csv
python -m aerostudio.cyclone --flight training --csv cyclone-additional.csv
python -m aerostudio.datasets
```

Each flight command exports one row per second. An unsupported row keeps the measured power and an exclusion reason. Its prediction and error are blank. The registry checks all three tables against their hashes and recalculates both statistics for each recording offline.

## How the calculation works

1. **Tunnel reference.** At each recorded tunnel speed (9.93, 15.00, 18.02 m/s), take nine seconds from each of eight successive ten-second throttle steps. Their first windows begin 5, 185 and 420 seconds after the recording starts. Reject windows with any rpm above 10,000 or with input power standard deviation above 10% of its mean. These are Studio's screening choices. Thirteen points remain. The flight recording plays no part in this step.
2. **Held-out flight.** Keep every complete second of each flight file separately. The paper's equation 4 corrects the probe reading for the offset of the right propeller. Subtract the body x angular rate in rad/s times 0.24 m from the Pitot airspeed. Average the corrected speed and rpm. For both recordings, multiply simultaneous voltage and current before averaging the watts at 500 samples/s. Store six decimal places.
3. **Prediction.** Interpolate input power linearly in rpm on each adjacent tunnel speed, then interpolate those powers in airspeed. A measurement exactly on a tunnel speed uses just that strip. Reject rpm outside either required strip and airspeed outside the measured range. All 17 exclusions in test.mat are due to airspeed.
4. **Errors.** For each supported second subtract measured watts from predicted watts. Average those differences for bias and take the square root of the mean squared differences for RMSE. The method uses no assumed motor efficiency or flight-fitted parameters. Changes in supply voltage, manoeuvres, installation effects and the distinction between axial tunnel flow and flight can all affect this comparison.

## Rebuild from source

Download [wt.mat](https://raw.githubusercontent.com/tudelft/propeller_airspeed_sensor/6db5cc19327f0d6c31a4e51783a442704007dbc3/data/input/wt.mat), [training.mat](https://raw.githubusercontent.com/tudelft/propeller_airspeed_sensor/6db5cc19327f0d6c31a4e51783a442704007dbc3/data/input/training.mat) and [test.mat](https://raw.githubusercontent.com/tudelft/propeller_airspeed_sensor/6db5cc19327f0d6c31a4e51783a442704007dbc3/data/input/test.mat) to the same directory. With NumPy and SciPy installed, run `python tools/cyclone.py PATH_TO_INPUTS --output rebuilt --include-training`. The extractor checks the original SHA-256 values before reading the arrays. Compare its three CSVs against `aerostudio/data/measured_flights/`. Studio itself reads the CSVs without SciPy.

© 2025 E. Ntouros, P. Kelley and E. Smeur. [Data and Code for Unmanned Aerial Vehicles airspeed estimation using propeller feedback](https://doi.org/10.4121/8bcecbac-5478-4595-b629-4378feac6dcb), 4TU.ResearchData. The [repository licence](https://github.com/tudelft/propeller_airspeed_sensor/tree/6db5cc19327f0d6c31a4e51783a442704007dbc3#license) assigns [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) to these measurements. Studio selected, averaged and compared the data as described above. See the [notices](third-party-notices.md#cyclone-drive) and [paper, section III](https://arxiv.org/pdf/2507.03456#page=3) for the apparatus and probe correction.
