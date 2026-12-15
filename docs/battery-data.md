# AGM battery discharge evidence

Open **Project → Open project…** and select `examples/battery-temperature-bench.json`. In **Electrical loads**, set the ambient temperature to 25 °C and then 0 °C. With the 16.56 W load, the estimate falls from 600 to 510 minutes. Choose **Systems lab → Run scenario** to see the charge trace at the selected temperature. [Worked experiment](electrical-loads.md#worked-example-with-a-profiled-battery)

The four pack profiles in `aerostudio/battery.py` estimate the duration of a fully charged pack under constant discharge current until the manufacturer’s 10.8 V reference endpoint. All four packs are nominally 12 V. The CSPower data use six series cells and quote the test endpoint as 1.80 V per cell. The current is the same through all cells in series. The application uses nominal voltage when converting an assumed battery-side wattage to amperes. The 10.8 V evidence endpoint does not model changing terminal voltage or implement a bus cutoff.

## Reference discharge measurements

`C20`, `C10` and `C5` refer to the capacities delivered after 20, 10 and 5 hours at the stated endpoint. The table gives discharge current followed by delivered charge. For Victron, the current is the published capacity divided by the duration. Values computed from the CSPower current table are rounded here for display.

| Pack | 20 h, A / Ah | 10 h, A / Ah | 8 h, A / Ah | 5 h, A / Ah | Test temperature |
| --- | ---: | ---: | ---: | ---: | --- |
| Victron BAT412015081 | 0.75 / 15 | 1.4 / 14 | | 2.6 / 13 | Unspecified |
| Victron BAT412025081 | 1.25 / 25 | 2.4 / 24 | | 4.4 / 22 | Unspecified |
| Victron BAT412038081 | 1.9 / 38 | 3.6 / 36 | | 6.8 / 34 | Unspecified |
| CSPower CS12-15 | 0.75 / 15 | 1.38 / 13.8 | 1.67 / 13.36 | 2.48 / 12.4 | 25 °C |

Victron lists these values in its Super Cycle specifications table. Its 2025 brochure also lists the earlier BAT412015080 Faston variant with the same three ratings. CSPower supplies the matching values in the 1.80 V-per-cell constant-current row on page 1. CSPower separately lists 12.9 Ah for 5 h at 10.5 V and 9.57 Ah for 1 h at 9.6 V. Those values correspond to deeper discharge and are excluded from the fit. [Victron Super Cycle datasheet](https://www.victronenergy.com/upload/documents/Datasheet-AGM-Super-Cycle-battery-EN.pdf) · [Victron 2025 backup and island systems brochure, p. 107](https://www.victronenergy.com/upload/documents/Brochure_Off-Grid-backup-and-island-systems_2025_EN_Web.pdf#page=107) · [CSPower CS12-15 datasheet, p. 1](https://www.cspbattery.com/uploads/CSPower-CS12-15-Durable-VRLA-AGM-Battery.pdf#page=1)

## Rate model and held-out comparisons

For each fitted segment, `I₁` and `I₂` are the endpoint currents with associated durations `t₁` and `t₂`. The fitted exponent is `k = log(t₁/t₂) / log(I₂/I₁)`. The model evaluates delivered charge as `Q = (t₁ · I₁) · (I/I₁)^(1−k)` in Ah. Victron fits the 20 h and 5 h ratings. CSPower fits 20–10 h and 10–5 h segments, which share the exact 10 h anchor for the temperature adjustment. Model runtime is temperature-adjusted `Q / I` in hours.

| Pack | Fitted exponent(s) | Held-out discharge current | Published duration | Estimated duration | Signed error |
| --- | --- | ---: | ---: | ---: | ---: |
| Victron 15 Ah | 1.1151 | 1.4 A | 10 h | 9.972 h | −0.28% |
| Victron 25 Ah | 1.1016 | 2.4 A | 10 h | 9.749 h | −2.51% |
| Victron 38 Ah | 1.0872 | 3.6 A | 10 h | 9.983 h | −0.17% |
| CSPower CS12-15 | 1.1367, 1.1825 | 1.67 A | 8 h | 7.981 h | −0.24% |

These comparisons use rows excluded from calibration within each manufacturer’s own table. Distributor copies of the Victron ratings reproduce the same values. Independent same-pack discharge tests with the same cutoff and published test conditions were unavailable. CSPower describes its rate figures as average values. Neither the fitted curves nor the held-out errors establish minimum pack performance, age effects or a prediction interval. [Victron Super Cycle datasheet](https://www.victronenergy.com/upload/documents/Datasheet-AGM-Super-Cycle-battery-EN.pdf) · [CSPower CS12-15 datasheet, p. 1](https://www.cspbattery.com/uploads/CSPower-CS12-15-Durable-VRLA-AGM-Battery.pdf#page=1)

## Battery temperature

CSPower’s 10-hour capacity factors are 0.65 at −15 °C, 0.85 at 0 °C, 1.00 at 25 °C and 1.02 at 40 °C. Both manufacturer sources agree through 25 °C. At 40 °C the linked PDF gives 1.05. The model uses the lower figure from the product page and interpolates linearly between temperatures. At the reference 1.38 A, the factors produce 390, 510, 600 and 612 minutes respectively. Using the same factor at other currents assumes that the temperature and discharge-rate effects are separable. The published temperature points are calibration inputs. Checks at the four points verify implementation against the ratings. [CSPower CS12-15 product specifications](https://www.cspbattery.com/cspower-cs12-15-durable-vrla-agm-battery-product/) · [CSPower CS12-15 datasheet, p. 1](https://www.cspbattery.com/uploads/CSPower-CS12-15-Durable-VRLA-AGM-Battery.pdf#page=1)

Victron gives charging-voltage compensation in the Super Cycle sheet. Its broader Gel and AGM sheet illustrates temperature effects for a different product family. Neither source establishes a discharge-capacity curve for the three Super Cycle packs. The model flags explicit temperature input as unsupported for those packs and evaluates the baseline rate curve. [Victron Super Cycle datasheet](https://www.victronenergy.com/upload/documents/Datasheet-AGM-Super-Cycle-battery-EN.pdf) · [Victron Gel and AGM batteries, fig. 1](https://www.victronenergy.com/upload/documents/Datasheet-GEL-and-AGM-Batteries-EN.pdf#page=2)

## Bounds and interpretation

The selected SC-15 boundary policy uses actual demand at every load. Outside the listed current ranges the model holds the nearest fitted capacity correction and uses the actual current for runtime. The temperature factor holds the nearest tabulated value outside −15 to 40 °C. In both cases an estimate carries an out-of-range warning. Holding the capacity at the high-current or cold boundary can overstate real pack performance farther beyond the data. At zero load the model reports the low-rate capacity bound without a finite runtime. Omitted temperature evaluates the baseline curve, which is 25 °C for CSPower and the unspecified source test condition for Victron. These approximations omit charging, self-discharge, voltage sag and recovery, temperature dynamics and battery aging. They support comparative simulation and should not be used to establish aircraft reserves.
