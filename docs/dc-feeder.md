# DC feeder

Open **DC feeder** and select **12 V reference bench**. A 12 V source feeds a 5 V instrument through two copper conductors and a converter. Change the conductor area or the routing to see how much power the source must deliver. **Voltages, efficiency and drop limit** holds the converter efficiency and the other assumptions.

## Check the reference by hand

Each conductor is 2.9 m long with a 1 mm² cross section. The 5.8 m copper loop has 0.100 Ω resistance at 20 °C. With 1 A leaving a 12 V source, 11.9 V reaches the converter. At 80% efficiency the converter supplies 9.52 W at 5 V, so the load draws 1.904 A. The 12 W from the source balances 9.52 W of useful load, 2.38 W of converter loss and 0.10 W of copper loss.

For a 3% drop budget the minimum area is 0.284 mm² per conductor. Try 0.25 mm², then 0.30 mm², and compare the actual voltage drops. Below 0.0331 mm² per conductor no operating point exists. At that limit the converter input has fallen to 6 V, half the source voltage.

## Use installed equipment

Select **Installed equipment**, then choose a connected source and load from the active project. The installed load sets the demand in watts. The one-way length starts at the absolute difference between the two longitudinal stations. Add any extra one-way routing for bends or cross-airframe runs. The page compares the required input power with the selected source's rating. You supply both voltages and converter efficiency. **Export calculation…** writes the circuit identifiers, inputs, assumptions and results to a CSV. Each quantity name ends in its unit, as in `area_mm2`, `loop_ohm` or `efficiency_fraction`, and fractions run from 0 to 1. The assumption rows give the copper resistivity in Ω·mm²/m at 20 °C with no temperature correction, and the loop length, which is twice the one-way length.

## Equations and limits

The load draws constant power. The source holds its voltage. The converter maintains its specified output voltage at a fixed efficiency. The solver uses the high-voltage operating point. For one-way length L in metres, area A in mm², feeder resistance R in Ω, source voltage V in volts, converter input power P in watts, and allowable fractional drop f:

- R = 2ρL/A using annealed copper at 20 °C, ρ = 1/58 Ω·mm²/m. [NBS Copper Wire Tables, Circular 31](https://nvlpubs.nist.gov/nistpubs/Legacy/circ/nbscircular31e3.pdf#page=79)
- P = load power / efficiency. Source current I satisfies P = I(V − IR). The solver uses I = 2P / (V + √(V² − 4RP)). A negative discriminant means the specified branch cannot supply the demand. That happens when R exceeds V²/(4P), which means A is below 8ρLP/V². At that limit the converter input is V/2.
- Converter input voltage is V − IR. Copper dissipation is I²R. Converter dissipation is P minus load power. The regulated output current is load power divided by rail voltage.
- At the drop limit, input voltage is V(1−f). The minimum conductor area for that budget is 2ρLP / [V²f(1−f)].

The calculation represents a single branch at steady state. It excludes shared trunk loading, connector resistance, converter dropout, heating, ampacity and protection. The minimum section answers only the voltage-drop question. The electrical load worksheet and transient simulation use their own power budgets. [Calculation](../aerostudio/dc_feeder.py) · [Electrical load analysis](electrical-loads.md)
