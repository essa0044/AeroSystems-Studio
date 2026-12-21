# Electrical loads

Open **Electrical loads** to check how the installed electrical equipment behaves in one flight phase, time band and supply state. The worksheet uses the installed wattage, generator and battery ratings, and connection state from the aircraft project.

## Set up the worksheet

1. In **Analysis case**, select the **Flight phase**, **Electrical state** and **Time band**. For **Single source failed**, select a connected generator or battery in **Failed source**. With **Emergency · battery only**, all generators are unavailable and the main bus is switched off. To check the equipment scheduled specifically for an emergency, select **Emergency** as the flight phase too.
2. **Endurance target** appears with **Emergency · battery only**. Set it in minutes. It applies to the sustained essential load.
3. Set **Ambient temperature** to the assumed battery temperature. The project saves this value and shares it with **Systems lab**.
4. Read **Power for the loads**. The first line says whether every load is served. The table gives each bus's demand, power served, shed demand and essential shortfall in watts. **Active loads** shows how those totals were allocated to individual loads.
5. To change when a load runs, open **Load schedule** and select an **Installed load**. Assign it to **Main** or **Essential**, set its **Priority** from 1 (highest) to 3 (lowest), and choose its **Load time band**. Check the **Active flight phases** when the load is expected to run. Disconnected equipment and loads with no active phases contribute zero demand.

The load schedule and endurance target are saved with the aircraft in schema 2. Flight phase, band, electrical state and failed source are temporary case selections. Schema 1 aircraft open with all phases selected and all loads continuous. The synthetic avionics and radio default to Essential at priority 1, the bay cooling fan to Essential at priority 2, and other equipment to Main at priority 3. The default emergency target is 30 minutes. Systems lab and trade studies share the battery discharge model and use separate transient load allocation and bay temperature calculations.

## Read the numbers

The bands are cumulative. A **Continuous** case includes continuous loads only. A **5 min** case adds loads scheduled for five minutes. A **5 s** case includes all three bands. Each load has one installed wattage, and each case evaluates simultaneous demand at that wattage. Selecting a time band does not advance the clock or simulate a discharge pulse.

Connected sources share an ideal supply in Normal and Single source failed cases. The worksheet sums available generator watts and usable battery discharge watts. It serves whole loads in priority order, with Essential ahead of Main and installation order breaking priority ties. When a load cannot fit, it records a shortfall on Essential or sheds the load on Main, then checks the next load against the power still available. Demand equals served watts plus shed watts plus shortfall watts. Generators supply served loads first, with the battery pool supplying the remaining watts up to its combined discharge limit.

The worksheet estimates endurance for continuous cases with all essential demand served. Batteries start fully charged. For one battery, endurance in minutes is **60 × usable battery watt-hours ÷ battery watts used**. Synthetic batteries share an ideal store with fixed capacity. Named AGM profiles estimate usable energy by multiplying installed rated Wh by a discharge-rate factor and, where supported, a temperature factor. **Battery in detail** shows the initial draw in watts and amperes, usable Wh and both factors. Any warning stands above the figures. With multiple batteries, available packs share demand in proportion to their power limits. When a pack empties, the worksheet recalculates draw and usable capacity for the remaining packs. Endurance ends when those packs can no longer supply the sustained demand. [Battery sources and fit ranges](component-data.md#battery-discharge-evidence)

**No draw** means the retained operating point needs no battery power. **Unavailable** means essential demand could not be fully supplied. The target verdict applies in continuous battery-only cases with positive essential demand.

**Generator use** is **100 × requested continuous watts ÷ available generator watts** in Normal. The display compares this result with the approximately 80% rule of thumb. The FAA discusses that figure where placards or monitoring devices are impractical or undesired and battery charging in flight needs assurance. Treat the displayed comparison as a teaching check on generator headroom. The worksheet assumes ideal source sharing and omits wiring, voltage drop, generator output variation, battery aging, and charging behavior. Aircraft installation and approval require equipment-specific data and a full electrical load analysis. [FAA AC 43.13-1B, chapter 11, paragraphs 11-35(a) and (e), p. 11-12](https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_43.13-1B_w-chg1.pdf#page=502)

## Worked example with synthetic storage

Choose **Project → Open project…** and open `examples/two-bus-survey.json`. Select **Electrical loads** in the sidebar. The aircraft has two 300 W generators and one fully charged 180 Wh battery limited to 600 W. The continuous cruise demand is 255 W on Essential and 135 W on Main. At engine start, two extra Main loads draw 50 W in the five-minute band and 120 W in the five-second band. [View the aircraft file](../examples/two-bus-survey.json)

| Flight phase and band | Essential demand | Main demand | Total demand |
|---|---:|---:|---:|
| Cruise or Engine start, Continuous | 255 W | 135 W | 390 W |
| Engine start, 5 min | 255 W | 185 W | 440 W |
| Engine start, 5 s | 255 W | 305 W | 560 W |

| Case | Result |
|---|---|
| Cruise, Continuous, Normal | Generation supplies 390 W. Generator use is 390 ÷ 600 = **65%**. |
| Cruise, Continuous, either generator failed | The other generator supplies 300 W and the battery supplies 90 W. Both buses remain fully powered for **120 min** at that sustained demand before the battery pool is depleted. |
| Cruise, Continuous, battery failed | The two generators supply 390 W and battery draw is **0 W**. |
| Emergency, Continuous, Emergency · battery only | The battery supplies 255 W on Essential and the 135 W Main load is shed. Endurance is 60 × 180 ÷ 255 = **42.35 min**. |

For comparison, open the schema 1 project `examples/survey-generator-outage.json` under **Project → Open project…**. In Cruise, select Continuous and Single source failed, then fail its only generator. The battery supplies the full 390 W and the worksheet estimates **27.69 min**. Select **Emergency · battery only** to isolate Main and see how dropping the 135 W survey sensor extends the estimate to **42.35 min**. [View the legacy aircraft file](../examples/survey-generator-outage.json)

## Worked example with a profiled battery

1. Open `examples/battery-temperature-bench.json` and select **Electrical loads**. In **Analysis case**, select **Cruise**, **Continuous**, and **Emergency · battery only**. The CSPower CS12-15 battery supplies the 16.56 W essential bench load. At 12 V nominal this is **1.38 A**. [View the bench project](../examples/battery-temperature-bench.json)
2. Set **Ambient temperature** to **25 °C**. The 10-hour datasheet point gives 13.8 Ah to a 10.8 V cutoff. The model uses 12 V × 13.8 Ah = **165.6 Wh** and estimates **600 min (10 h)**.
3. Set **Ambient temperature** to **0 °C** with the same load. The published 10-hour capacity factor is 0.85. The model uses 165.6 Wh × 0.85 = **140.76 Wh** and estimates **510 min (8.5 h)**.
4. Try **−20 °C**. The worksheet warns that this is outside the data range and uses the factor at **−15 °C**, the nearest boundary. The result uses a bounded estimate for a condition without a published capacity point.
5. To isolate the effect of discharge rate, restore **25 °C**. In **Configuration**, select **Adjustable bench load** and set its **Demand** to **24 W**. Return to **Electrical loads**. The same battery-only case now draws **2.00 A**. Compare the lower rate factor and shorter endurance with the 16.56 W case.

The bench values reproduce manufacturer specifications at a published current. For an independent check, measure terminal voltage, current and battery temperature through a discharge to the specified cutoff. [CSPower discharge tables](https://www.cspbattery.com/uploads/CSPower-CS12-15-Durable-VRLA-AGM-Battery.pdf) · [CSPower temperature factors](https://www.cspbattery.com/cspower-cs12-15-durable-vrla-agm-battery-product/)
