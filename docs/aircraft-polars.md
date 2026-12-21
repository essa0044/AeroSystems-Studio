# Whole-aircraft polars

**Load whole-aircraft polar…** takes the drag of a complete aircraft from XFLR5, flow5 or VSPAERO. **Enter drag coefficients…** takes it from a paper or a test instead. Both are under **Use your own data** in the **Endurance** step of the Aerodynamics workspace. Either replaces the E387 wing study's drag; the rest of the chain stays Studio's. The [flight power check](flight-power.md) and the [design sweep](design-sweeps.md) use the same drag.

A polar from these tools is computed, not measured. XFLR5 and VSPAERO usually leave out interference, gaps and excrescences such as hinges and antennas, so expect more drag in flight.

## Export the polar

| Tool | What to compute | File |
| --- | --- | --- |
| XFLR5 | **Best: a fixed-lift (type 2) polar** with the aircraft's mass. Or several fixed-speed (type 1) polars of the same plane. Keep the viscous box ticked. | The plane polar, exported as text or CSV |
| flow5 | The same kinds of polar, with its default units of m/s, N and kg | As for XFLR5, or the files of a script run (`flow5 -s`) |
| VSPAERO | A sweep of angles of attack at several Reynolds numbers (ReCref) that cover the flight, Mach 0.3 or less and zero sideslip | The `.polar` file |

VSPAERO's default ReCref is 10,000,000, which is 20 to 50 times too high for a small aircraft. At sea level enter about 68,500 × airspeed in m/s × reference chord in m. For the chain's 6 to 36 m/s and a 0.20 m chord, enter 82,200 to 493,000 in six evenly spaced values.

## Load it

1. In the [Electric endurance chain](endurance.md), open **Use your own data**, press **Load whole-aircraft polar…** and choose one to eight files of one aircraft, tool and kind.
2. Enter the reference area of the analysis and its altitude or, for VSPAERO, its reference chord. Only the files of a flow5 script state the area.
3. For a fixed-lift polar, check the mass shown. If it is not that of your analysis, the area or altitude is wrong.
4. Set **Parasite drag area** to what the polar leaves out, such as landing gear or a fuselage. Each load sets it to 0, and the note gives the value that it replaced.

**Clear whole-aircraft polar** returns to the wing study and the parasite drag area from before the first load.

## Worked example

The sample `xflr5-synthetic-fixed-lift-plane-polar.txt` in [`examples/design-tools/`](../examples/design-tools/) is synthetic. It holds the chain's own drag at 3.5 kg and 0.40 m², parasite drag included, in XFLR5's layout.

1. Set **Propeller** to **Assumed generic propeller** at 0.30 m. The card gives a best endurance of 110.5 min at 11.5 m/s and a best range of 76.5 km at 12.0 m/s.
2. Load the sample with 0.4 m² and 0 m. The note says that it stands for 2.84 to 4.23 kg. At every airspeed the endurance agrees within 0.1 %.
3. Enter 0.0020 m² of landing gear as the parasite drag area. The best endurance falls to 103.5 min.
4. Set it back to 0 and the mass to 4.5 kg. The card refuses every airspeed and gives the masses that fit.

The second sample, `vspaero-synthetic-aircraft.polar`, holds the same aircraft at six Reynolds numbers. With 0.4 m² and a 0.2 m chord it gives 110.1 min at 11.5 m/s. The interpolation changes the endurance by at most 1.3 %.

The third sample, `flow5-fixed-lift-plane-polar.txt`, is real output of flow5 7.58, for another aircraft of the same mass, area and chord: an NACA 2412 wing, a tailplane and a fin, without a fuselage. With 0.4 m² and 0 m it gives 135.0 min at 12.5 m/s. With the wing study's 0.0060 m² as the parasite drag area it gives 107.3 min at 12.0 m/s.

## Enter drag coefficients

Papers, wind-tunnel reports and glide tests often give an aircraft's drag as two numbers, C_D = C_D0 + K C_L². **Enter drag coefficients…** takes them in the place of a computed polar. Enter their reference area, the lift coefficients and true airspeeds of the data, and the source.

The rules below hold here too: no lift coefficient outside the data, and only airspeeds within ±10 % of the data's Reynolds numbers. The chain's table labels the drag measured for a wind tunnel or a flight test, model for a computation and assumed for an estimate. The note gives the best lift-to-drag ratio, which shows a wrong entry at once.

**Example.** [Weishäupl, McLay and Sóbester (2024)](https://doi.org/10.1017/aer.2023.61) measured the twin-motor FliTePlat, 0.488 m² and at most 5.5 kg, in a wind tunnel at 14 to 20 m/s: C_D0 0.0503 and K 0.0764.

1. Set the mass to 5.5 kg, **Propeller** to **Assumed generic propeller** at 0.30 m, **Motors** to 2 and **Cells in parallel** to 6. The paper gives no motor or battery data, so these stay assumed.
2. Press **Enter drag coefficients…** and enter these values with lift coefficients of 0 to 1.0. The note gives a best lift-to-drag ratio of 8.1 and 13.5 to 22.0 m/s.
3. Set **At true airspeed** to 16 m/s. The thrust is 6.75 N and the pack power 195 W.

The authors also found the coefficients of the same aircraft in seven ways in flight. With those, the pack power at 16 m/s runs from 182 to 261 W. Compare several sources, or check the result against [a measured flight](flight-power.md).

## How the polar is used

At each airspeed, level flight sets the lift coefficient, C_L = 2 m g / (ρ V² S_ref). The drag is q S_ref C_D plus q times the parasite drag area.

**The Reynolds number rule.** At this lift coefficient the polar must hold a drag coefficient computed within ±10 % of the flight's Reynolds number, as for [section polars](aerodynamics-data.md#imported-polar-as-the-section-data).

- **Fixed speed.** One file covers ±10 % of its airspeed. Between two files at most a factor of two apart, the drag is interpolated linearly in ln Re.
- **Fixed lift.** The Reynolds number is off by the same factor, √(flight mass / polar mass), at every airspeed. One file covers 0.81 to 1.21 times its mass at its own altitude.
- **VSPAERO.** The Reynolds numbers in the file are interpolated in the same way, at the nearest Mach number.

Only the rising part of each lift curve is used. Rows after the stall, with sideslip or above Mach 0.3 are left out and counted in the note. So are rows of a fixed-lift polar whose lift is more than 1 % off the others, as long as they are at most a quarter of the polar: flow5 7.58's lifting-line method wrote such a row at −2° when the flow was tripped at the nose. Nothing is extrapolated.

**Not used while a polar is loaded:** the wing study's section data, chord, area and span efficiency. Their export columns are empty, and the `aircraft_polar_` columns name the polar. The altitude and mass still apply. The design sweep cannot vary the wing, and its wing mass has no effect.

## Limits

- K C_L² is all drag that grows with the lift, so with coefficients **Induced drag** holds its viscous part too. Near the stall the drag grows faster: enter the highest lift coefficient at which the source still shows this form.
- Coefficients hold for the aircraft at the size that was tested. A tunnel model with standing propellers has more drag than the aircraft in powered flight.
- Trim drag is included only if the analysis trimmed the aircraft.
- With a polar, **Wing profile drag** is all of the aircraft's drag that is not induced.
- VSPAERO names no aircraft, so Studio cannot check that several files belong together.
- VSPAERO's total from surface integration (CDtot) is used, not its wake estimate.
- Fixed-angle and sideslip polars and polars without viscous drag are refused. So are flow5's control and stability polars (types 6 and 7), whose control setting or mass varies. XFLR5's export does not show these: use only its types 1 and 2.
- The flight power check's fitted drag area also takes up errors of the polar.

## Sources

Layouts: [XFLR5](https://sourceforge.net/p/xflr5/code/) trunk at r1503 (6.62) and [6.10](https://github.com/subprotocol/xflr5), [flow5](https://github.com/techwinder/flow5) 7.53 to 7.59, and [VSPAERO](https://github.com/OpenVSP/OpenVSP) in OpenVSP 3.35.0 to 3.41.1 and 3.57.1. `aerostudio/aircraft_polar.py` gives the revisions. The reader was also run over 36 published XFLR5 and VSPAERO files.

No published flow5 file was found, so flow5 7.58 itself computed 12 polars of each of two aircraft for this check, on 17 December 2026. Studio reads the eight with a fixed speed or a fixed lift. It refuses the other four: one without viscous drag, and the sideslip, control and stability polars. On 18 December 2026 flow5 7.53, 7.57 and 7.58 ran one script for one aircraft, and Studio read and refused the same polars from each, with the same rows. Between five fixed-speed polars it interpolates the drag to within 0.8 % of flow5's own fixed-lift polar. `python tools/flow5_polars.py` repeats the check with your flow5.
