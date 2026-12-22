# Electric endurance chain

The **Electric endurance chain** is in the **Endurance** step of the Aerodynamics workspace. It flies the wing of the **Wing** step in level flight and follows the power from the propeller to the battery. At each airspeed it reports the drag, the propeller operating point, the motor and controller losses, how long a pack of measured 18650 cells lasts, and how warm the battery bay gets. It sweeps airspeeds from 6 to 36 m/s in 0.5 m/s steps and gives the best-endurance and best-range speeds.

Every step is labelled **measured**, **model** or **assumed**, so you can see where the result rests on data and where it rests on judgement. A speed outside the model’s operating envelope is refused with a reason. User-entered drive limits add warnings. Nothing is extrapolated, with one exception that the card warns about: below 0.5 A per cell, the NASA cell keeps [the resistance measured above it](#the-cell-away-from-100-a). The calculation is in `aerostudio/endurance.py` and the card in `aerostudio/endurance_panel.py`.

## Using the card

The card reads the wing study's **Wing chord**, **Wing planform area** and **Supported mass**, and its **Geopotential altitude** and **Span efficiency**, which are in the row **Altitude and span efficiency**. The study's own airspeed, angle and mode do not affect the card, because the chain sets its own airspeed and solves for level lift. Changing the card does not change the wing study's results.

The card's own inputs are the parasite drag area, the propeller, its diameter, the number of motors, the motor's Kv, no-load current and resistance, the controller efficiency, the cells in series and in parallel, the cell profile and the bay conductance. Those that change least often are under **More inputs**. The buttons that load your own files are under **Use your own data**. **Propeller** starts with the measured UIUC APC Thin Electric 12×8 and offers the assumed generic propeller and every table loaded with **Load UIUC propeller file…**. **Sources and method** shows the propeller's formula, or the file name, the start of its SHA-256 and its advance-ratio range.

The card follows the wing study's **Section data**. When an imported XFOIL or XFLR5 polar is chosen there, the chain's profile drag comes from that polar instead of the tunnel runs ([E387 wing study guide](aerodynamics-data.md#imported-polar-as-the-section-data)).

**Load whole-aircraft polar…** replaces the wing study's drag with the computed drag of a complete aircraft from XFLR5, flow5 or VSPAERO. Of the wing study, only the altitude and the mass are then used, and the parasite drag area means the drag that the polar leaves out ([whole-aircraft polars](aircraft-polars.md)). **Enter drag coefficients…** does the same with the C_D0 and K of a paper or a test ([drag coefficients](aircraft-polars.md#enter-drag-coefficients)).

**Fit to thrust-stand file…** fits the motor and the propeller's static point to a thrust-stand CSV ([Thrust-stand fit](#thrust-stand-fit)). The fitted Kv, no-load current and resistance replace the assumed ones: their boxes show the fitted values and are disabled. The controller efficiency box shows 1 and is disabled too, because the fitted R_m and I_0 already hold the controller's losses ([What the stand must record](#thrust-stand-fit)). **Clear fit** restores the assumed motor and removes the fitted propeller. The note under the buttons gives the fit, its residuals and the currents and speeds it covers.

**Cell profile** starts with the NASA RW3 reference. It also offers a fit to the public DMEGC R1 recordings, and **Fit cell discharge recordings…** fits your own cell and reports the error at each withheld load ([your own battery](cell-profile.md)). **Use this flight's battery**, in the flight power check, adds a [battery measured in flight](flight-power.md#the-battery-in-the-flight).

The chart shows endurance above range on one airspeed axis. Circles mark the best speeds. The dashed line marks the chosen airspeed, and shading covers the refused speeds. The text under the chart gives the best speeds. **Sources and method** gives the evaluated range and why the speeds next to it are refused. **At true airspeed** chooses the airspeed of the readings and of the table, and **Best endurance speed** returns it to the best-endurance speed. The table, under **Every step at this airspeed**, gives every step with its value, unit, **Basis** and source. **Export endurance CSV…** writes the whole sweep.

To compare many designs at once, vary two of these inputs in the **Optimise** step ([design sweeps](design-sweeps.md)).

[Check an imported propeller or thrust-stand fit](drive-validation.md) with one reading withheld at a time. To use the active design or a sweep winner alongside installed equipment, see [Shared electric aircraft](shared-aircraft.md).

## Motor and controller limits

Open **Motor and controller limits**, below the results, and enter continuous temperature and current limits per device. The limits start **Off**. The card warns at the displayed airspeed and leaves the original power and endurance visible. The [design optimiser](design-sweeps.md#optimise-under-limits) excludes points that fail a limit. The endurance CSV records the inputs, computed losses, temperatures, peak DC currents and warnings across the sweep.

For identical drives, each motor's loss is its electrical input minus its shaft power. Each controller's loss is its share of total controller loss. The motor estimate is ambient temperature plus motor loss times the motor thermal resistance. The controller estimate uses peak bay temperature plus the local rise above the bay. The bay model already receives total controller loss. Peak DC input per controller is the highest sampled pack current divided by the motor count. The motor current is the current from the torque model.

At 15 m/s the default APC model gives 7.52 A and 44.3 °C for the motor, and 4.69 A peak DC and 38.8 °C for the controller. A thrust-stand fit combines the two losses, so individual temperatures are unavailable. A required temperature check then cannot pass.

The default 3 K/W motor and 4 K/W controller resistances are illustrative teaching assumptions. Replace them with values for the actual cooling arrangement. These steady estimates omit thermal time constants, changing airflow, hotspots and temperature feedback on losses. They cannot establish hardware safety. See [maxon's discussion of motor heating](https://www.maxongroup.com/medias/sys_master/root/8815460712478/DC-EC-Key-Information-14-EN-42-50.pdf#page=5) and [Texas Instruments on applying thermal metrics](https://www.ti.com/lit/an/spra953d/spra953d.pdf). Neither supplies the example resistances.

## Basis rules

- **measured**: the value is interpolated in measurements and, above 0.5 A per cell, never extrapolated. These steps are the E387 profile drag from the tunnel data, the advance ratio and coefficients from a loaded propeller table, the motor current and voltage of a motor fitted to a thrust-stand file, and the battery steps (the cell currents and the endurance), which come from the NASA RW3 discharge at 1.00 A and [that cell's resistance](#the-cell-away-from-100-a), from the recordings of a fitted cell, or from the flight that measured the battery.
- **model**: an equation applied to earlier steps, with no new parameter. Examples are the air density, the lift coefficient, the induced drag, thrust, power, rpm, torque, the motor's input power and efficiency, the duty, the controller loss, the range and the ambient temperature. The profile drag is a model step when the section data is an imported polar: its source reads "Computed by <tool> <version> at Re …".
- **assumed**: the step brings in an assumed parameter. These steps are the parasite drag, every step of the generic propeller (also when it is scaled to a measured static point), the motor current and voltage unless the motor is fitted, the pack power, the bay heat, which assumes that the cells' I² R and the controller loss are all the heat in the bay, and the peak bay temperature.

A basis grades the step's own contribution, not its inputs. The endurance is labelled measured because the energy comes from a measured discharge, but the pack power it is integrated at rests on the assumed motor and controller. Read the table from the top: everything below the first assumed step depends on that assumption. The battery steps move the measured 1.00 A voltage to another current by the cell's resistance. Their source says "measured at 1.00 A, corrected by the cell's measured resistance", and the correction vanishes at 1.00 A per cell. With a fitted cell there is no such correction: voltage, resistance and capacity are interpolated between the recorded currents.

## Equations

Symbols: V true airspeed (m/s), ρ air density (kg/m³), q dynamic pressure (Pa), S wing area (m²), c chord (m), m mass (kg), g = 9.80665 m/s², D propeller diameter (m), n propeller speed (rev/s), ω shaft speed (rad/s).

1. **Drag.** The wing study solves for level lift at each airspeed (`aero_lab.solve` with `balance_lift=True`), using the 1976 U.S. Standard Atmosphere at the wing's altitude. The [E387 wing study guide](aerodynamics-data.md) gives its equations and data.
   - q = ½ ρ V² (Pa), and the lift coefficient is C_L = m g / (q S), which is dimensionless.
   - Profile drag D_p = q S c_d (N), where c_d is the measured E387 section drag at the wing's Reynolds number, interpolated between the tunnel runs. With an imported polar as the section data, c_d is the polar's computed drag, linear in angle at its single Reynolds number.
   - Induced drag D_i = q S C_L² / (π e AR) (N), from Prandtl's lifting line, where AR = S / c² is the aspect ratio and e the span efficiency.
   - Parasite drag D_x = q f (N), where f is the assumed parasite drag area (m²).
   - Level flight needs thrust T = D_p + D_i + D_x (N), and the power required is P_req = T V (W).
   - The speed is refused as outside the wing data when `solve` refuses it at that speed: when the Reynolds number is outside the runs or more than 10 % from an imported polar's, when the root section's lift coefficient is beyond the lift data, or when the Mach number reaches 0.3.
   - An invalid wing input is not a speed outside the data. Before it flies any speed, the chain checks the altitude (0 to 11,000 m), the chord, area and mass (positive), the span efficiency (above 0 and at most 1) and the aspect ratio (4 to 25), and refuses the case with an error that names the input.
2. **Propeller.** The advance ratio is J = V / (n D), which is dimensionless.
   - Thrust is T = ρ n² D⁴ C_T(J) (N), and shaft power is P_s = ρ n³ D⁵ C_P(J) (W).
   - With n = V / (J D), the thrust balance reads ρ V² D² C_T(J) / J² = T. It is bracketed between the propeller's knots and bisected. Where a table has several roots, the chain takes the highest J, which is the lowest rpm.
   - A thrust that needs J outside the propeller's range is refused.
   - With N_m motors, each turns its own propeller at T / N_m. The steps from the advance ratio to the motor's efficiency are then for one motor and its propeller, and their sources say so.
   - Propeller speed is 60 n (rpm), torque is Q = P_s / (2π n) (N·m), and the propeller efficiency is η_p = J C_T / C_P = T V / P_s.
   - **Momentum-theory limit.** No propeller is more efficient than an actuator disk of the same diameter giving the same thrust at the same speed (Rankine–Froude momentum theory): η_i = 2 / (1 + √(1 + T_c)), with the thrust loading T_c = T / (q π D² / 4) = 8 C_T / (π J²). A point with η_p > η_i is refused for every propeller, generic, scaled or loaded, because the propeller model is not physical there. It is a refusal of the model, not of the data's range, so it is not marked outside. The generic sweep reaches at most 0.81 η_i, and the fitted example below 0.75 η_i, both at 11.5 m/s.
3. **Motor.** A first-order DC model.
   - The torque constant is K_t = 60 / (2π K_v) (N·m/A), where K_v is in rpm/V, and the shaft speed is ω = 2π n (rad/s).
   - Current I_m = Q / K_t + I_0 (A), voltage V_m = ω K_t + I_m R_m (V), input power P_m = V_m I_m (W), and efficiency η_m = Q ω / P_m.
   - With a thrust-stand fit, K_v, I_0 and R_m are the fitted values.
4. **Controller.**
   - The duty is V_m / (N_s × 3.20 V), the motor voltage over the pack voltage at its cutoff, where N_s is the number of cells in series. A duty above 1 is refused, because the pack could not drive the motor at the end of the flight.
   - Pack power P = N_m P_m / η_c (W), and the loss of the N_m controllers is P − N_m P_m (W).
   - With a thrust-stand fit, η_c = 1 and the controller loss is 0 W. The fit takes the stand's supply voltage and current at full throttle, so the controller's losses are inside the fitted R_m and I_0. The 0 W means that the loss is not separated, not that the controller is free of loss; the sources of the pack power and the controller loss say so. Part-throttle switching losses, which a full-throttle fit does not see, are left out.
5. **Battery.** The pack has N_s × N_p identical cells, each giving p = P / (N_s N_p) (W).
   - The loaded cell voltage at charge drawn q (Ah) is v = v₁(q) − (I − 1.00 A) R_c, where v₁ is the measured voltage at 1.00 A, R_c is the cell's [measured resistance](#the-cell-away-from-100-a) and I = p / v is the cell current.
   - Together these give v² − (v₁ + 1.00 A × R_c) v + p R_c = 0. The chain takes the larger root.
   - Time follows dt = dq / I, so at constant power t(q) = ∫ v dq / p (s), the cell's energy so far over its power.
   - The discharge ends when v reaches the 3.20 V cutoff. The endurance is t / 60 (min) and the range is V t / 1000 (km), in still air.
   - The speed is refused if the cell current exceeds the maximum anywhere in the discharge, or if p R_c ≥ (3.20 V)², when no stable voltage reaches the cutoff.
   - With a fitted cell, v = b − I R, where b and R depend on the fraction of the charge delivered, the capacity depends on I, and the recordings' own cutoff replaces 3.20 V here and in the duty. A cell current outside the recorded ones is refused ([equations](cell-profile.md#the-fit-model-from-measured-recordings)).
   - With a battery measured in flight, v₁ is its curve at that flight's mean current, which replaces 1.00 A, and R_c is the resistance measured in that flight. It has no cutoff: the endurance is the time from the charge at which that flight began to the charge at which it ended, and the duty uses the lowest voltage of the discharge. The steps named *at cutoff* then hold at that end. A cell current that the flight did not have is refused.
6. **Bay temperature.** A lumped bay starts at the ambient temperature of the standard atmosphere, T_a (°C).
   - The heat is H = N_s N_p I² R_c plus the controller loss (W). With a thrust-stand fit the controller loss is 0 W: the controller's heat is counted in the motor's fitted losses, which the chain puts in the airflow at the nose, so the bay heat holds the cells' I² R only. A controller inside the bay warms it more than the card shows: in the fitted example at 15 m/s, a 0.95 controller would add 3.9 W to the cells' 5.3 W at cutoff.
   - With a fitted cell, R_c is the fitted resistance, held from 95 % of the discharge on at its value there, because the fitted value falls to zero at the cutoff by construction ([why](cell-profile.md#heat-near-the-cutoff)).
   - C dT/dt = H − G (T − T_a), where G is the bay conductance (W/K) and C = N_s N_p × 45 J/K is the heat capacity of the cells.
   - Each interval between battery samples holds its mean heat and is advanced exactly. A constant heat gives T = T_a + H/G (1 − e^(−G t / C)).
   - The card warns when the peak exceeds the assumed 60 °C cell limit.

## Assumptions

The defaults describe the 3.5 kg, 2 m span airframe of the wing study's default case. None of these values was measured for Studio. Each is a round number chosen for the stated reason, and you can change every one except the cell constants.

| Assumption | Value | Reason |
|---|---|---|
| Parasite drag area | 0.006 m² | A fuselage of about 0.012 m² frontal area at a drag coefficient of about 0.25 (0.003 m²), tail surfaces of about 0.08 m² at a profile drag coefficient of about 0.012 (0.001 m²) and a fixed two-wheel gear with struts (0.002 m²). |
| Propeller diameter | 0.30 m (12 in) | A usual size for an electric model of this mass and power. |
| Generic propeller | C_T = 0.11 (1 − (J/0.85)²), C_P = 0.06 (1 − 0.5 (J/0.85)²), J 0.10–0.80 | A smooth curve with the shape of a fixed-pitch propeller's data: thrust falls to zero at J 0.85, and the efficiency peaks at 0.742 near J 0.56. Across its range it stays below the momentum-theory limit, at most 0.84 of it. The range leaves out static thrust and the approach to zero thrust, where a quadratic is least like real propellers. Select this profile to reproduce the generic worked example or explore outside the APC profile’s measured range. |
| Motors | 1 | Set the number of your aircraft, up to 8. They are alike, each with its own propeller and controller, and share one battery. |
| Motor Kv | 700 rpm/V | It puts the motor voltage near half the pack voltage at cruise (duty 0.49 to 0.57 from 11.5 to 15 m/s), which leaves room to climb. |
| Motor no-load current | 0.6 A | The order of magnitude for an outrunner of a few hundred watts. |
| Motor resistance | 0.10 Ω | Same class of motor. It gives a motor efficiency of 0.81 to 0.82 at cruise. |
| Controller efficiency | 0.95; 1 with a thrust-stand fit | A constant for a brushless controller. Real controllers lose a larger share at low duty. A thrust-stand fit holds the controller's losses in its R_m and I_0, so the chain takes 1 and the box is disabled. |
| Cells | 4 in series, 3 in parallel | 4S holds 12.8 V at the cutoff for the motor. 3P keeps each cell near the measured 1.00 A at cruise, where the correction is smallest. |
| Bay conductance | 0.5 W/K | A closed fuselage bay with little air flowing through it. |
| Cell heat capacity | 45 J/K per cell | An 18650 cell of about 46 g at about 1 J/(g K). The lumped bay is the cells alone. |
| Cell temperature limit | 60 °C | A usual discharge limit on 18650 datasheets. Above it the card warns. |
| Air at the thrust stand | 15.0 °C and 101,325 Pa (ρ 1.2250 kg/m³) | ISA sea level, the default when the stand's air was not measured. Enter the measured temperature and pressure when you have them. |
| Maximum cell current | 4.0 A | The highest load at which the [cell's resistance](#the-cell-away-from-100-a) was measured, about 2C for the 2.0 Ah drawn to the cutoff. A speed that needs more is refused. |

The motor sits in the airflow at the nose, so its losses do not heat the bay. The controller and the cells share the bay. With a thrust-stand fit the controller's losses are counted in the motor's fitted losses, so they leave the bay, and the bay heat is the cells' alone (step 6 of the equations).

## What is measured and what is not

Measured:

- **Profile drag.** It comes from the UIUC E387 (C) tunnel runs at Reynolds numbers 59,885 to 458,992. The [E387 wing study guide](aerodynamics-data.md) gives their source, terms and SHA-256.
- **The battery.** It is NASA RW3 step 3 (30 Dec 2013, 00:42:36): one 18650 cell discharged at 1.00 A from 4.11 V to the 3.20 V cutoff, giving 2.009 Ah and about 7.46 Wh. The charge is integrated from the measured current. Its resistance of 0.12 Ω comes from [the same cell at 0.5 to 4 A](#the-cell-away-from-100-a). The [measured battery lab guide](measured-battery-lab.md) gives the data set and its credit.
- **A loaded propeller table**, if the file holds measured data.
- **The motor**, when it is fitted to a thrust-stand file, and the static point of the scaled generic propeller.

Not measured:

- the induced drag, which uses lifting-line theory with the span-efficiency input;
- the profile drag from an imported polar, which is computed;
- the parasite drag and the generic propeller's shape, also when it is scaled to a measured static point;
- the motor unless it is fitted, and the controller;
- the bay temperature.

The flight power check compares the chain with [four measured flights](flight-power.md#measured-flights) of two aircraft. With nothing fitted, its battery power is 14 to 26 % off. [Three nights on one battery](flight-power.md#three-nights-on-one-battery) also test how long the battery lasts: measured in one night, it gives the time of another night to within 0.4 %, and at the power that the chain predicts that time is 9 to 18 % too short. No flight has tested the bay temperature or the 3.20 V cutoff.

Choose **UIUC APC Thin Electric 12×8** under **Propeller** to use the bundled 3026 and 6024 rpm wind-tunnel sweeps. This fixes the diameter at the nominal 12 in (0.3048 m). The database defines coefficients using the test specimen’s true diameter. Studio uses the nominal diameter as a dimensional assumption.

The solver interpolates C_T and C_P linearly in J within each sweep and then linearly in rpm between the two runs. It brackets thrust balance only where both runs cover J (0.333772–0.789003) and shaft speed is within 3026–6024 rpm. The CSV includes both original filenames and SHA-256 hashes, the profile fingerprint, bounds and source. The registry checks a withheld interior row from each sweep. A separate 3997 rpm source-intake sweep checks interpolation between runs. Across its nine rows inside the shared bounds, RMSE is 0.00309 for C_T and 0.00173 for C_P. These are propeller coefficient checks. [UIUC Propeller Database, Volume 4](https://m-selig.ae.illinois.edu/props/volume-4/propDB-volume-4.html) · [Data and holdout checks](datasets.md) · [Reuse terms](third-party-notices.md#propeller-performance-data)

With the reference wing and battery, the measured option flies 11.5–20.5 m/s, gives 87.7 min at 15.0 m/s and reaches 114.5 min at 11.5 m/s and 80.4 km at 13.5 m/s. This is the desktop startup preset. The generic option and existing Python callers using `EnduranceCase()` retain the original 11.5–21.5 m/s envelope. The measured preset refuses the top two generic speeds because their operating points are outside the joint RPM and J range.

You can also load a single measured table in the UIUC layout:

- a header line `J CT CP eta`, then one row per advance ratio in whitespace-separated columns;
- blank lines and lines starting with `#` are skipped;
- J must increase and must not be negative, and C_P must be positive;
- eta must agree with J·C_T/C_P within 0.02, which catches swapped columns;
- the file must be UTF-8 text of at most 1,000,000 bytes, with at least two rows.

A refusal names the file and line. The card records the table's SHA-256 in each step's source and in the export.

`examples/propellers/synthetic-12x8-uiuc-format.txt` is a synthetic table in that layout, written to try the reader. It is not UIUC data and was not measured. Studio labels any loaded table measured, so load only measured data for an evidence-graded result.

## The cell away from 1.00 A

A flight rarely draws exactly the 1.00 A of the reference discharge, so the chain needs the cell's voltage at other currents. NASA also discharged RW3 from full charge to 3.20 V under random loads: 0.5 to 4.0 A, a new one every five minutes. The first six of these discharges, with 68 loads, followed the 1.00 A discharge within two days. They give the resistance R_c in v = v₁(q) − (I − 1.00 A) R_c:

R_c = Σ (I − 1.00 A)(v₁ − v) Δt / Σ (I − 1.00 A)² Δt

The fit gives 0.1185 Ω, and 0.113 to 0.123 Ω from one discharge alone. The chain takes 0.12 Ω. At every load its mean error is then within 18 mV, so one straight line is enough from 0.5 to 4.0 A.

To test the chain's cell, each discharge of RW3 is predicted from a fit to the other five. Cells RW4, RW5 and RW6 of the same set took no part in any fit. They are predicted from RW3's curve and 0.12 Ω, as the cells of your own aircraft would be.

| Discharges predicted | Voltage error (RMS) | Charge by the cutoff, predicted minus measured |
|---|---|---|
| RW3, each discharge withheld | 23 mV | +3.5 % |
| RW4 | 26 mV | +6.3 % |
| RW5 | 30 mV | +7.7 % |
| RW6 | 83 mV | +32.0 % |

The predicted voltage is usually still above 3.20 V when the measured discharge ends. The prediction then goes on at the last load until it gets there, and the charge drawn on the way is the error. At a steady load, the endurance is off by about the same percentage.

- **The chain promises too much on average.** On its own cell that is 3.5 %.
- **Another cell costs more than the method.** RW6 was tested two months after the others. The same fit gives it 0.17 Ω, and NASA's files do not say why.
- **For your own aircraft, use your own cell.** [Fit its discharge recordings](cell-profile.md), and keep a reserve.

`aerostudio/cell_loads.py` holds the fit and the test, `python -m aerostudio.datasets` recomputes the errors, and `tools/nasa_cells.py` rebuilds the data from [NASA's archive](measured-battery-lab.md#archive-provenance-and-reuse).

## Worked example: the generic comparison

The wing is at sea level: 0.20 m chord, 0.40 m², 3.50 kg and span efficiency 0.85, so AR is 10. For this comparison, select **Assumed generic propeller** and use a diameter of 0.30 m, a 700 rpm/V motor with 0.6 A and 0.10 Ω, a 0.95 controller, 4S3P and 0.5 W/K. The chain at 15 m/s:

| Step | Value | Basis |
|---|---|---|
| Air density | 1.225 kg/m³ | model |
| Wing lift coefficient | 0.6226 | model |
| Wing profile drag | 0.7015 N, at Re 205,378 between the runs at 199,604 and 299,856 | measured |
| Induced drag | 0.8003 N | model |
| Parasite drag | 0.8269 N (q = 137.8 Pa) | assumed |
| Thrust | 2.33 N | model |
| Power required | 34.93 W | model |
| Advance ratio, C_T, C_P | 0.6685, 0.04195, 0.04144 | assumed |
| Propeller speed | 4,487 rpm | model |
| Propeller efficiency | 0.677 | assumed |
| Shaft power | 51.61 W | model |
| Shaft torque | 0.1098 N·m | model |
| Motor current, voltage | 8.651 A, 7.276 V (K_t 0.01364 N·m/A) | assumed |
| Motor input power | 62.94 W | model |
| Motor efficiency | 0.820 | model |
| Controller duty at cutoff | 0.568 | model |
| Pack power | 66.25 W | assumed |
| Controller loss | 3.313 W | model |
| Cell current at start, at cutoff | 1.357 A, 1.725 A | measured |
| Endurance | 79.0 min | measured |
| Range | 71.1 km | model |
| Ambient temperature | 15.0 °C | model |
| Bay heat at cutoff | 7.60 W | assumed |
| Peak bay temperature | 28.6 °C | assumed |

The pack delivers 66.25 W × 79.02 min = 87.3 Wh, slightly less than the 12 cells' 89.5 Wh at 1.00 A, because each cell carries more than 1.00 A.

The sweep evaluates 11.5 to 21.5 m/s. At 11.0 m/s the root section would need a lift coefficient beyond the measured data, and the data end near 11.4 m/s for this mass. Above 21.5 m/s each cell would carry more than 4.0 A. The best endurance is **110.5 min at 11.5 m/s**, which covers 76.2 km. The best range is **76.5 km at 12.0 m/s**, in 106.3 min. The best-endurance speed is the slowest one evaluated, so the true optimum may be slower than the data reach. The card says so.

## Worked example: an imported polar

Import `examples/design-tools/e387-flow5-re200k.txt` in the wing study and choose **Imported polar (computed)** under **Section data**. flow5 7.58 computed it for the E387 at Re 200,000. With the startup propeller, the default case at 15 m/s has Re 205,378, 2.7 % from the polar's. Its profile drag is 0.6145 N, labelled model, against the tunnel data's 0.7015 N, so the pack lasts 90.9 min and covers 81.8 km, against 87.7 min and 79.0 km.

The sweep evaluates only 13.5 to 16.0 m/s, where the chord Reynolds number is within 10 % of 200,000; the refused speeds name both numbers. The best endurance is 105.3 min and the best range 85.3 km, both at 13.5 m/s, the slowest speed evaluated; the tunnel data give 99.2 min and 80.4 km there. The polar makes the aircraft look better than it is, because [flow5's drag is too low with Ncrit 9](polar-imports.md#flow5-against-the-wind-tunnel). With Ncrit 12, in `e387-flow5-re200k-ncrit12.txt`, the pack lasts 87.9 min at 15 m/s.

## Thrust-stand fit

**Fit to thrust-stand file…** reads a CSV through the measured-data importer, `measured_import.read_csv`, so the header must carry units as the [measured data guide](measured-data.md) describes. The fit is `fit_thrust_stand()` in `aerostudio/endurance.py`.

- **Columns.** The file needs measured columns for thrust (N, kgf, gf or lbf), torque (N·m), rpm, voltage (V) and current (A). Studio takes the first measured column in each unit, preferring one whose name says what it is: thrust, torque, optical, speed or rpm, volt, current. A file without them is refused, and the message names the missing columns.
- **Rows.** Every row with all five readings and the motor turning (rpm > 0); the fit needs at least three.
- **Conditions.** A dialog asks for the diameter D of the propeller on the stand, which starts at the card's diameter, and the air temperature and pressure at the stand, which start at ISA sea level.

The equations, with ω = 2π rpm / 60 (rad/s) and n = rpm / 60 (rev/s):

1. **Motor.** K_t and R_m minimize Σ (V − ω K_t − I R_m)², a linear least squares with no intercept, and K_v = 60 / (2π K_t) (rpm/V). A fit that needs K_t ≤ 0 or R_m < 0 is refused.
2. **No-load current.** With K_t fixed, the torque balance I = Q / K_t + I_0 gives I_0 = mean(I − Q / K_t) (A), its least-squares value. A negative I_0 is refused.
3. **Residuals.** The RMS of V − (ω K_t + I R_m) (V) and of I − (Q / K_t + I_0) (A) are reported, with the range of currents and rpm the rows span. A voltage residual above 2 % of the mean voltage is warned about.
4. **Air.** ρ = p / (R T) (kg/m³), with R = 287.05287 J/(kg K) and T = t + 273.15 (K), dry air.
5. **Static propeller point.** CT0 = T / (ρ n² D⁴) and CP0 = 2π Q / (ρ n² D⁵), both dimensionless. Over several rows Studio takes the least-squares values, CT0 = Σ T x / Σ x² with x = ρ n² D⁴, and likewise CP0 with y = ρ n² D⁵ / (2π). They lean on the fastest rows, where the readings are largest against the noise. The RMS thrust (N) and torque (N·m) residuals are reported.
6. **Scaled propeller.** The generic shape is scaled to the static point. C_T = CT0 (1 − (J/J0)²) and C_P = CP0 (1 − 0.5 (J/J0)²) keep both measured coefficients, and the zero-thrust advance ratio, the pitch, becomes J0 = 0.85 × (0.11 / 0.06) / (CT0 / CP0). The range J 0.10–0.80 is scaled by the same factor, J0 / 0.85, because the shape is defined in J / J0. The shape's efficiency J C_T / C_P is J0 CT0 / CP0 times a function of J / J0, so the scaling keeps the generic peak efficiency of 0.742. Left at J0 0.85, the peak would rise in proportion to CT0 / CP0, to 0.930 for the example below, and beat the momentum-theory limit. Real propellers behave the same way: a low-pitch propeller has a higher static C_T / C_P and reaches zero thrust at a lower J. The propeller's label gives J0 and the factor. It is offered under **Propeller** as "Generic propeller (assumed shape, measured static point)". If the generic propeller was selected, the scaled one is selected and the card's diameter is set to the stand's.

**Labels.** The motor current and voltage steps are **measured**, and their source gives the file name, the start of its SHA-256 and the currents and rpm fitted. The propeller steps stay **assumed**: only the static point was measured, and the generic shape carries it to flight advance ratios. The measured CT0 / CP0 sets the pitch, but the shape, and every propeller number in flight, stays assumed. The chain warns when a speed needs a motor current or rpm outside the fitted range, and when it flies a diameter other than the stand's.

**With a UIUC table.** A selected table stays as it is, and the fit changes only the motor. The scaled propeller is still offered under **Propeller** for comparison.

**What the stand must record.** The fit needs the motor's voltage and current. A brushless motor runs from a controller, and at part throttle the controller's duty cycle stands between the motor and the supply voltage the stand records, so V = ω K_t + I R_m does not hold for the supply. Record a sweep at full throttle, stepping the supply voltage; the controller's losses then fall into the fitted R_m and I_0, so the chain sets the controller efficiency to 1 while a fit is loaded. The throttle ramp in `examples/measured/thrust-stand.csv` was recorded at a nearly constant supply, and the fit refuses it: it would need R_m = −2.68 Ω.

**Limits.**

- The motor is first order: constant K_v, R_m and I_0. A real motor's no-load current rises with speed, from bearing, windage and iron losses, and its resistance rises with winding temperature. The residuals show how far the readings depart from the model.
- I_0 is the least certain constant. It is the small difference between the current and Q / K_t, so an error of 0.4 % in K_t moves it by 0.4 % of the mean Q / K_t, about 0.05 A in the example below.
- The static point is measured at J = 0, below the scaled shape's range, and the shape is assumed: the measured CT0 / CP0 sets its pitch, but not how C_T and C_P fall with J. A real propeller's static coefficients also change with rpm, through the Reynolds number; the thrust residual shows how much.
- ρ comes from the entered air, ISA sea level unless you enter the stand's.

### Worked example: the synthetic sweep

`examples/measured/thrust-stand-sweep.csv` is **synthetic**; it was not measured, and its first row says so. `stand_sweep()` in `tests/test_endurance.py` made it from known constants: a 760 rpm/V motor with R_m 0.085 Ω and I_0 0.70 A at full throttle, the supply stepped from 3.0 to 12.0 V by 0.5 V, and a 0.30 m propeller with static CT0 0.115 and CP0 0.050 at ISA sea level. NumPy's `default_rng(4387)` added normal noise with standard deviations of 0.005 kgf, 0.002 N·m, 0.01 V, 0.05 A and 5 rpm. The headers follow RCbenchmark exports.

| Constant | True | Fitted (D 0.300 m, 15.0 °C, 101,325 Pa) |
|---|---|---|
| K_v | 760 rpm/V | 763.2 rpm/V |
| R_m | 0.085 Ω | 0.0867 Ω |
| I_0 | 0.70 A | 0.612 A |
| CT0 | 0.115 | 0.1149 |
| CP0 | 0.050 | 0.0500 |

The 19 rows span 3.02–28.47 A and 2,083–7,278 rpm. The RMS residuals are 0.010 V and 0.172 A for the motor, and 0.033 N and 0.0022 N·m for the propeller. The current residual is mostly the torque noise: 0.002 N·m over K_t 0.01251 N·m/A is 0.16 A. The test requires K_v within 1 %, R_m within 10 %, I_0 within 0.15 A, and CT0 and CP0 within 1 %.

Starting with **Assumed generic propeller** at 15 m/s, the fitted motor and the scaled propeller need 9.625 A at 5,186 rpm, inside the fitted range. The sample's CT0 / CP0 is 2.30, against the generic 1.83, so the scaled propeller has the lower pitch: J0 is 0.679, its range J 0.08–0.64, and its efficiency peaks at the generic 0.742 near J 0.45. At 15 m/s it runs at J 0.578, past that peak, so its efficiency is 0.570 against the generic 0.677. With the controller efficiency at 1, the pack lasts 70.7 min against 79.0 min. The sweep evaluates 11.5 to 20.5 m/s with no speed outside the fitted range; above 20.5 m/s each cell would carry more than 4.0 A. The best endurance is 110.0 min at 11.5 m/s and the best range 75.9 km at 11.5 m/s, against the unfitted generic case's 110.5 min and 76.5 km. Only the static point was measured: the propeller's shape stays assumed, and so do these flight numbers. The constants are synthetic, so these numbers show the method only.

## Why the best-endurance speed can differ from the minimum-power speed

At constant pack power the endurance falls as the pack power rises, so the best-endurance speed is the speed of least pack power:

P = P_req / (η_p η_m η_c)

It coincides with the speed of least power required only if the efficiencies are nearly constant across speed. A fixed-pitch propeller's efficiency is not constant.

In an earlier test, the best-endurance speed had to lie within 1 m/s of the minimum-power speed. Take a light wing: 0.16 m², 1.2 kg, no parasite drag and the default propulsion. Its power required is almost flat. It is least at 16.5 m/s (12.69 W) and only 13 % higher at 11.0 m/s (14.30 W). The 0.30 m propeller needs so little thrust that it runs towards its zero-thrust advance ratio, where its efficiency falls fast with speed: 0.683 at 11.0 m/s against 0.363 at 16.5 m/s. The pack therefore supplies 27.68 W at 11.0 m/s and 44.93 W at 16.5 m/s, and lasts 196.4 min against 119.3 min. The best endurance is at 11.0 m/s, 5.5 m/s slower than the minimum-power speed.

The code was right and the expectation was wrong. The test now checks three things:

- the best-endurance speed is the speed of least pack power;
- the pack power equals the power required over the three efficiencies;
- the light wing's best speed moves to the slowest speed in its data because of the propeller.

In the default case the propeller works near its best advance ratio, and both speeds sit at the lower end of the data.

## Export

**Export JSBSim aircraft…** writes the design at the chosen airspeed as an aircraft for the JSBSim flight simulator. [JSBSim aircraft](jsbsim-airframe.md)

**Export endurance CSV…** writes one row per swept airspeed.

- `airspeed_m_s` and `status`: `flown`; `outside` for the wing or propeller data; or `refused` for the duty, the cell current or the momentum-theory limit.
- `refusal`: the reason, when the speed is not flown.
- Every step's value, its column name ending in its unit, such as `thrust_n`, `propeller_speed_rpm`, `endurance_min`, `range_km` and `peak_bay_temperature_c`. Coefficients and ratios have no unit, and efficiencies end in `_fraction`.
- Every step's basis, in a column ending in `_basis`.
- The case: altitude, chord, area, mass, span efficiency, parasite drag area, propeller name, basis, SHA-256 and diameter, motor, controller, cells, cell constants, cutoff and bay values, each name ending in its unit. The motor columns hold the values the chain used, the fitted ones after a fit, and `controller_efficiency_fraction` is 1 after a fit.
- The generic propeller's static coefficients and zero-thrust advance ratio, `propeller_static_thrust_coefficient`, `propeller_static_power_coefficient` and `propeller_zero_thrust_advance_ratio`, blank for a table. For the scaled propeller, `propeller_sha256` is the thrust-stand file's.
- The motor's basis and its fit: `motor_basis` (assumed or measured), `motor_fit_file` and `motor_fit_sha256`, blank without a fit.
- The section data: `section_data` (the tunnel data or the imported polar), `airfoil_data_file`, `airfoil_data_sha256` of the data used, and `section_polar_reynolds`, blank for the tunnel data.
- The whole-aircraft polar, in the `aircraft_polar_` columns at the end: tool, version, plane, kind, files, SHA-256 and reference values. They are empty without one. With one, the columns of the chord, area, span efficiency and section data are empty.
- `motors_count`, the last column.
- Provenance: the battery run, the SHA-256 of its data (`battery_data_sha256`; of each recording with a fitted cell) and the Studio version.
- Only with a fitted cell, the columns starting `battery_`: the fit version, `battery_fit_fingerprint` (it identifies the fit and is not a file's hash), the lowest recorded current (`max_cell_current_a` is the highest), the source files and their SHA-256, the basis of `cell_resistance_ohm` (the median from 10 % to 90 % of the discharge), the resistance held for heat after 95 % and its basis, and the withheld results `battery_withheld_current_a`, `battery_withheld_cutoff_error_s` and `battery_withheld_voltage_rmse_mv`. Several values are joined by " | ", and the withheld columns are empty when no load could be withheld.
- Only with a battery measured in flight, `battery_min_current_a` and the columns starting `battery_flight_`: the version, the fingerprint of everything the chain takes from that flight, the pack that flew, the flight's duration, the charge each cell gave, the mean current, the first and last voltage at that current, and the RMSE of the fit. `battery_run` and `battery_data_sha256` name the log, and `cutoff_v` is empty.

## Validity limits

- **Steady, level, unaccelerated flight in still air.** There is no climb, glide, turn, wind or reserve. The range is airspeed times endurance.
- **The wing.** Without a [whole-aircraft polar](aircraft-polars.md), it covers only what the E387 wing study supports: Reynolds numbers 59,885 to 458,992, the root section inside the lift data, Mach below 0.3 and aspect ratio 4 to 25. The study's own limits apply: a rectangular, untwisted wing with one span efficiency, and no trim or tail drag beyond the parasite area.
- **An imported polar.** One Reynolds number, used within 10 % of it and inside its angles, never extrapolated. It is computed, so the result carries the tool's transition model and Ncrit.
- **A thrust-stand fit.** It is static and first order, and is trusted only inside its currents and rpm; see [Thrust-stand fit](#thrust-stand-fit).
- **The propeller.** It is used only inside its advance-ratio range and below the momentum-theory limit. The generic propeller is a shape, not a propeller. Tables are interpolated linearly in J. The bundled APC option also interpolates within its two measured shaft speeds. There are no separate Reynolds-number or tip-Mach corrections.
- **Several motors.** They are taken as equal, in thrust as in losses. The propellers do not affect each other or the wing, although slipstream over a wing changes its drag.
- **The motor and controller.** The motor is first order: constant K_v, I_0 and R_m, with no iron losses that grow with speed and no heating of the windings. The controller has a constant efficiency, 1 with a thrust-stand fit, and its duty is checked against the pack at its cutoff.
- **The battery.**
  - The reference is one cell, one run, at room temperature, measured at 1.00 A. A [fitted cell](cell-profile.md#limits) and a [battery measured in flight](flight-power.md#limitations) have their own limits.
  - Away from 1.00 A, the result leans on [one resistance, measured from 0.5 to 4.0 A](#the-cell-away-from-100-a). At the 4.0 A limit the correction is 0.36 V, about 11 % of the cell voltage.
  - Below 0.5 A per cell, as in a large pack, the correction follows the same line, and the card warns. RW3 itself held more there: in NASA's discharge at 0.04 A (step 1) its voltage was on average 0.16 V above the 1.00 A curve, and the line gives 0.12 V. The endurance is then probably understated.
  - Below 1.00 A per cell, the corrected voltage can stay above 3.20 V to the end of the measured curve. The endurance then stops where the data end and may be longer, and the card warns.
  - The model does not include temperature, ageing, cell imbalance or wiring resistance. Only a battery measured in flight includes its wiring.
- **The bay.** One lumped temperature, which indicates whether cooling matters but is not a cell thermal model.
- **The sweep.** The speeds are 0.5 m/s apart, so the best speeds are known to ±0.25 m/s.

## Uncertainty bands

Open **Uncertainty bands**, set **Draws**, **Seed** and **Spread**, then select **Run endurance bands**. The bands are for the airspeed in **At true airspeed**. The window remains responsive and **Cancel** stops the run between draws. Changes to the design, airspeed, drive settings or band settings mark a displayed result as outdated. Run again before saving it with an experiment.

The table reports the 5th, 50th and 95th percentiles for endurance, range, pack power and motor temperature. The most influential input is the one with the largest absolute Spearman correlation among accepted draws. Refused draws are counted and their reasons shown. A thrust-stand fit combines motor and controller losses, so motor temperature is unavailable. These bands describe the selected input assumptions and model errors. They are not certified limits or guarantees of coverage.

See [uncertainty inputs and validation](uncertainty.md#electric-endurance-bands) for the sampling assumptions and measured-flight checks.
