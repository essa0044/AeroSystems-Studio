# Whole-aircraft polars

**Load whole-aircraft polar…** in the Electric endurance chain takes the drag of a complete aircraft from XFLR5, flow5 or VSPAERO. It replaces the E387 wing study's drag; the propeller, motor, controller, battery and bay stay Studio's. The [flight power check](flight-power.md) and the [design sweep](design-sweeps.md) below the chain use the same drag.

The result is computed, not measured. XFLR5 and VSPAERO usually leave out interference, gaps and excrescences such as hinges, screws and antennas, so expect more drag in flight.

## Export the polar

| Tool | What to compute | File |
| --- | --- | --- |
| XFLR5 | **Best: a fixed-lift (type 2) polar** with the aircraft's mass, over the angles of attack that it flies at. Or several fixed-speed (type 1) polars of the same plane. Keep the viscous box ticked. | The plane polar, exported as text or CSV |
| flow5 | The same kinds of polar, with m/s, N and kg as the units | The plane polar, exported as text or CSV |
| VSPAERO | A sweep of angles of attack at several Reynolds numbers (ReCref) that cover the flight, Mach 0.3 or less and zero sideslip | The `.polar` file |

VSPAERO's default ReCref is 10,000,000, which is 20 to 50 times too high for a small aircraft. At sea level the number to enter is about 68,500 × airspeed in m/s × reference chord in m. For the chain's 6 to 36 m/s and a 0.20 m chord, enter 82,200 to 493,000 in six evenly spaced values.

## Load it

1. In the [Electric endurance chain](endurance.md), press **Load whole-aircraft polar…** and choose one file, or up to eight files of one aircraft, tool and kind.
2. The dialog shows what was read. Enter the reference area of the analysis, because no file states it, and the altitude of the analysis or, for VSPAERO, the reference chord.
3. Check the mass that the dialog shows for a fixed-lift polar. If it is not the mass of your analysis, the area or altitude is wrong.
4. Set **Parasite drag area** to what the polar leaves out, such as landing gear or a fuselage. Loading sets it to 0.

**Clear whole-aircraft polar** returns to the wing study and the earlier parasite drag area.

## Worked example

The sample `xflr5-synthetic-fixed-lift-plane-polar.txt` in [`examples/design-tools/`](../examples/design-tools/) is synthetic. It holds the chain's own drag at 3.5 kg and 0.40 m², parasite drag included, in XFLR5's layout.

1. Set **Propeller** to **Assumed generic propeller** at 0.30 m. The card gives a best endurance of 110.7 min at 11.5 m/s and a best range of 76.7 km at 12.0 m/s.
2. Load the sample with 0.4 m² and 0 m. The note says that it stands for 2.84 to 4.23 kg. The results are the same, and at every airspeed the endurance agrees within 0.1 %.
3. Enter 0.0020 m² of landing gear as the parasite drag area. The best endurance falls to 103.8 min.
4. Set it back to 0 and the mass to 4.5 kg. The card refuses every airspeed and gives the masses that fit.

The second sample, `vspaero-synthetic-aircraft.polar`, holds the same aircraft at six Reynolds numbers. With 0.4 m² and a 0.2 m chord it gives 110.4 min at 11.5 m/s. The interpolation changes the endurance by at most 1.3 %.

## How the polar is used

At each airspeed, level flight sets the lift coefficient, C_L = 2 m g / (ρ V² S_ref). The drag is q S_ref C_D plus q times the parasite drag area.

**The Reynolds number rule.** At this lift coefficient the polar must hold a drag coefficient computed within ±10 % of the flight's Reynolds number, the rule that [section polars](aerodynamics-data.md#imported-polar-as-the-section-data) also follow.

- **Fixed speed.** One file covers ±10 % of its airspeed. Between two files the drag is interpolated linearly in ln Re. A gap of more than a factor of two is not bridged.
- **Fixed lift.** The Reynolds number is off by the same factor, √(flight mass / polar mass), at every airspeed. One file therefore covers 0.81 to 1.21 times its mass at its own altitude.
- **VSPAERO.** The Reynolds numbers are those in the file, interpolated in the same way, at the nearest Mach number.

Only the rising part of each lift curve is used. Rows after the stall, with sideslip or above Mach 0.3 are left out and counted in the note. Nothing is extrapolated. A refusal names the mass, airspeed or Reynolds number that would fit.

**Not used while a polar is loaded:** the wing study's section data, chord, area and span efficiency. Their export columns are empty. The `aircraft_polar_` columns give the tool, version, plane, kind, files, SHA-256 and reference values. The altitude and mass still apply. The design sweep cannot vary the wing then, and the wing mass has no effect.

## Limits

- The polar is used as computed. Trim drag is included only if the analysis trimmed the aircraft.
- The chain's step names stay: with a polar, **Wing profile drag** is all of the aircraft's drag that is not induced.
- VSPAERO names no aircraft, so Studio cannot check that several files belong together.
- VSPAERO's total from surface integration (CDtot) is used, not its wake estimate.
- Fixed-angle, sideslip and control polars are refused, and so is a polar without viscous drag.
- The flight power check's fitted drag area also takes up errors of the polar.

## Sources

The layouts come from the tools' source code: [XFLR5](https://sourceforge.net/p/xflr5/code/) trunk at r1503 (6.62) and [6.10](https://github.com/subprotocol/xflr5), [flow5](https://github.com/techwinder/flow5) 7.59, and [VSPAERO](https://github.com/OpenVSP/OpenVSP) in OpenVSP 3.35.0 to 3.41.1 and 3.57.1. `aerostudio/aircraft_polar.py` gives the functions and revisions. The reader was also run over 36 published XFLR5 and VSPAERO files, but no published flow5 file was found.
