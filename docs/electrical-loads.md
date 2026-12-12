# Electrical loads

Open **Electrical loads** to check how the installed electrical equipment behaves in one flight phase, time band and supply state. The worksheet uses the installed wattage, generator and battery ratings, and connection state from the aircraft project.

## Set up the worksheet

1. In **Load schedule**, select an **Installed load**. Assign it to **Main** or **Essential**, set its **Priority** from 1 (highest) to 3 (lowest), and choose its **Load time band**. Check the **Active flight phases** when the load is expected to run. Disconnected equipment and loads with no active phases contribute zero demand.
2. Set the **Emergency endurance target** in minutes. This target applies to the sustained essential load in a battery-only case.
3. In **Analysis case**, select the **Flight phase**, **Time band**, and **Electrical state**. For **Single source failed**, select a connected generator or battery in **Failed source**. With **Emergency · battery only**, all generators are unavailable and the main bus is switched off. To check the equipment scheduled specifically for an emergency, select **Emergency** as the flight phase too.
4. Read **Bus totals** for demand, power served, shed demand and essential shortfall in watts. **Active loads** shows how those totals were allocated to individual loads.

The load schedule and endurance target are saved with the aircraft in schema 2. The analysis controls are temporary case selections. Schema 1 aircraft open with all phases selected and all loads continuous. The synthetic avionics and radio default to Essential at priority 1, the bay cooling fan to Essential at priority 2, and other equipment to Main at priority 3. The default emergency target is 30 minutes. Simulation and trade studies still use the separate transient electrical and thermal model, which allocates power proportionally and tracks battery charge and bay temperature over time.

## Read the numbers

The bands are cumulative. A **Continuous** case includes continuous loads only. A **5 min** case adds loads scheduled for five minutes. A **5 s** case includes all three bands. Each load has one installed wattage, and each case evaluates simultaneous demand at that wattage. Selecting a time band does not advance the clock or simulate a discharge pulse.

Connected sources share an ideal supply in Normal and Single source failed cases. The worksheet sums available generator watts and usable battery discharge watts. It serves whole loads in priority order, with Essential ahead of Main and installation order breaking priority ties. When a load cannot fit, it records a shortfall on Essential or sheds the load on Main, then checks the next load against the power still available. Demand equals served watts plus shed watts plus shortfall watts. Generators supply served loads first, with the battery pool supplying the remaining watts up to its combined discharge limit.

For continuous cases with all essential demand served, estimated endurance is **60 × available battery watt-hours ÷ battery watts used**. Batteries start fully charged and their energy and power limits are pooled. **No battery draw** means the retained operating point needs no battery power. **Unavailable** means essential demand could not be fully supplied. The target verdict applies in continuous battery-only cases with positive essential demand.

Continuous generator utilization is **100 × requested continuous watts ÷ available generator watts** in Normal. The display compares this result with the approximately 80% rule of thumb. The FAA discusses that figure where placards or monitoring devices are impractical or undesired and battery charging in flight needs assurance. Treat the displayed comparison as a teaching check on generator headroom. The worksheet assumes ideal source sharing and omits wiring, voltage drop, generator output variation, battery aging, and charging behavior. Aircraft installation and approval require equipment-specific data and a full electrical load analysis. [FAA AC 43.13-1B, chapter 11, paragraphs 11-35(a) and (e), p. 11-12](https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_43.13-1B_w-chg1.pdf#page=502)

## Worked example

Choose **Project → Open project** and open `examples/two-bus-survey.json`. Select **Electrical loads** in the sidebar. The aircraft has two 300 W generators and one fully charged 180 Wh battery limited to 600 W. The continuous cruise demand is 255 W on Essential and 135 W on Main. At engine start, two extra Main loads draw 50 W in the five-minute band and 120 W in the five-second band. [View the aircraft file](../examples/two-bus-survey.json)

| Flight phase and band | Essential demand | Main demand | Total demand |
|---|---:|---:|---:|
| Cruise or Engine start, Continuous | 255 W | 135 W | 390 W |
| Engine start, 5 min | 255 W | 185 W | 440 W |
| Engine start, 5 s | 255 W | 305 W | 560 W |

| Case | Result |
|---|---|
| Cruise, Continuous, Normal | Generation supplies 390 W. Utilization is 390 ÷ 600 = **65%**. |
| Cruise, Continuous, either generator failed | The other generator supplies 300 W and the battery supplies 90 W. Both buses remain fully powered for **120 min** at that sustained demand before the battery pool is depleted. |
| Cruise, Continuous, battery failed | The two generators supply 390 W and battery draw is **0 W**. |
| Emergency, Continuous, Emergency · battery only | The battery supplies 255 W on Essential and the 135 W Main load is shed. Endurance is 60 × 180 ÷ 255 = **42.35 min**. |

For comparison, open the schema 1 project `examples/survey-generator-outage.json` under **Project → Open project**. In Cruise, select Continuous and Single source failed, then fail its only generator. The battery supplies the full 390 W and the worksheet estimates **27.69 min**. Select **Emergency · battery only** to isolate Main and see how dropping the 135 W survey sensor extends the estimate to **42.35 min**. [View the legacy aircraft file](../examples/survey-generator-outage.json)
