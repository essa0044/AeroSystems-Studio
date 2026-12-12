# Equipment data and model scope

The offline catalogue contains 30 definitions, including seven synthetic teaching components and 23 records for identifiable civilian or laboratory products. Each installation starts with a catalogue mass, longitudinal station, connection state and electrical budget. The project saves its catalogue ID and installation overrides. [Offline records](../aerostudio/data/equipment.json)

## Reading the field labels

| Label | Meaning |
| --- | --- |
| Manufacturer | A reported product quantity, converted to the displayed unit where needed. Read the note for variant, operating mode and measurement scope. |
| Derived | Calculated from reported inputs. The note gives the conversion and the reference conditions. |
| Assumed | A modelling value where the installation or operating condition is unknown. A linked reference can explain the basis of an allowance. |
| Synthetic | An original illustrative value retained so existing projects reproduce their results. |
| Not applicable | A function the component does not perform in the model. The numerical contribution is zero. |

Catalogue values describe the product or selected operating point. An installation override is a value supplied by the project author. For example, the TY91 uses typical receive current, while the NF-A6x25 uses its maximum published power. Treating every load value as a typical measurement would mix different operating conditions.

## Source coverage

| Equipment family | Quantities represented |
| --- | --- |
| Dynon SkyView | D700 and D1000 displays, GPS-250, ADAHRS-200, EMS-220 and ARINC-429. Individual metric masses come from the physical specifications. Each model uses its own 12 V planning current from table 3. Display rows use the specified serial-number revisions. The ideal bus aggregates downstream module loads once. [Mass](https://www.dynonavionics.com/skyview-specifications.php) · [Current](https://dynonavionics.com/includes/guides/SkyView_System_Installation_Guide-Rev_AJ_v16.pdf) |
| Trig TY91 and TY92 | System mass and typical DC input in receive mode. Transmit current is recorded for context. [Compact radio specifications](https://trig-avionics.com/product/compact-radio/) |
| Sensirion environmental sensors | SPS30 particle and SCD30 CO₂ sensors. Each record states the supply voltage and measurement mode or interval used to estimate electrical demand. [SPS30](https://sensirion.com/file/datasheet_sps30) · [SCD30](https://sensirion.com/en/media/documents/4EAF6AF8/61652C3C/Sensirion_CO2_Sensors_SCD30_Datasheet.pdf) |
| Raspberry Pi imaging modules | Camera Module 3 and High Quality Camera masses. The host-side camera power allowance is a generic estimate. The host computer and mounting hardware require separate accounting. [Hardware](https://www.raspberrypi.com/documentation/accessories/camera.html) · [Power allowance](https://www.raspberrypi.com/documentation/accessories/camera-software.html) |
| Noctua fans | Bare fan mass and electrical demand for three 12 V units. Bay conductance is an installation assumption. [NF-A4x10 FLX](https://www.noctua.at/en/products/nf-a4x10-flx/specifications) · [NF-A6x25 FLX](https://www.noctua.at/en/products/nf-a6x25-flx/specifications) · [NF-A8 PWM](https://www.noctua.at/en/products/nf-a8-pwm/specifications) |
| Victron and CSPower AGM storage | Four 12 V models. The 20-hour rate supplies the nominal energy rating. Discharge to a 10.8 V endpoint supplies the rate model. The CSPower profile also includes capacity changes with temperature. [Battery discharge evidence](#battery-discharge-evidence) |
| Victron BlueSolar generation | Module mass and nominal solar output at standard test conditions. The simulation holds the selected output steady. It omits shading, temperature drift, controller losses and mounting drag. [BlueSolar data sheet](https://www.victronenergy.com/upload/documents/Datasheet-BlueSolar-Monocrystalline-Panels-EN.pdf) |
| B&C SilverFlite SF401 | Belt-driven alternator. The manufacturer gives 6.10 lb and 40 A at cruise RPM on a nominal 14 V system. The model rounds the mass to 2.77 kg and derives 560 W of generation capacity. [Product specifications](https://bandc.com/product/sf401-alternator-40-amps-homebuilt/) |
| LXNAV Nano⁴ | Portable IGC gliding logger, approximately 150 g. The selected case uses the internal battery and leaves USB disconnected. The internal battery cannot supply the shared aircraft bus. [Technical specifications](https://gliding.lxnav.com/products/nano4/specs/) |

## Comparators for the original teaching parts

Projects that use the seven original IDs retain their numerical defaults. Install a named comparator as a separate instance to explore a different configuration. Remove or disconnect the original instance as appropriate for the comparison. Disconnected equipment still contributes mass.

| Teaching part | Closest catalogue comparator | Difference that affects interpretation |
| --- | --- | --- |
| DC generator (`generator`) | B&C SF401 alternator | Both supply the bus. The SF401 cruise rating gives 560 W at nominal voltage. Its output at idle, shaft torque and temperature dependence require additional data. |
| Backup battery (`battery`) | Victron Super Cycle 15 Ah | Both default to 180 Wh. The synthetic battery has fixed capacity. The Victron profile adjusts capacity for discharge rate relative to the 20-hour rating. Each entry has its own mass and assumed power limit. |
| Avionics computer (`avionics`) | Dynon SV-D700 display | The D700 models a specific avionics display with a revision-specific power budget. Downstream network modules can add load. It does not substitute for an arbitrary flight computer or its software. |
| Survey sensor (`sensor`) | Sensirion SPS30 or SCD30 | These are instrument modules with different measurands and operating currents. The default 7.5 kg teaching sensor can represent a much larger payload. A full instrument installation also needs carrier, wiring and mounting mass. |
| Communications radio (`radio`) | Trig TY91 or TY92 | Model-specific receive-mode current is converted to watts. Sustained transmission or receive/transmit cycling would need a different load profile. |
| Bay ventilation fan (`cooling`) | Noctua NF-A4x10, NF-A6x25 or NF-A8 | The product supplies a bare fan mass and electrical rating. Its installed cooling conductance in W/K remains an assumption. |
| Flight data recorder (`recorder`) | LXNAV Nano⁴ | The generic recorder draws 55 W from the bus. The portable gliding logger records IGC tracks on internal power in the default case. Recording functionality, endurance and crash protection are outside the model. |

## Interpretation

The example stations belong to the generic 8 m aircraft. Bay heat fractions, fan heat transfer and battery power caps are simulation assumptions. The equipment budget assumes ideal voltage conversion. Connector compatibility, antenna systems, airworthiness approval, harness mass and installation feasibility require independent engineering work. The **Generator outage** event disconnects all generation in this ideal-bus scenario, including fitted PV modules. The aircraft-level results still require independent validation.

For code access, use `model.CATALOG[kind]` for nominal inputs, `model.effective_spec(component)` for the installed values, and `catalogue.provenance(kind).fields[field_name]` for field value, unit, status, note and source URL.

## Battery discharge evidence

The four installed AGM profiles use 12 V nominal packs and constant-current discharge points with a 10.8 V cutoff. Convert capacity in Ah to current by dividing by the rating duration in hours. Each Peukert segment fits the relation `I^k × t = constant` to adjacent calibration points, where `I` is current in A, `t` is runtime in hours, and `k` is the fitted exponent. A withheld point is a check against another rating from the same manufacturer. [Profile inputs and calculations](../aerostudio/battery.py)

| Battery | Fitted current range | Rate fit and check | Temperature capacity data |
| --- | ---: | --- | --- |
| Victron Super Cycle 15 Ah (BAT412015081) | 0.75–2.60 A | One segment from 20 h to 5 h. The 10 h rating is withheld. | Unavailable. |
| Victron Super Cycle 25 Ah (BAT412025081) | 1.25–4.40 A | One segment from 20 h to 5 h. The 10 h rating is withheld. | Unavailable. |
| Victron Super Cycle 38 Ah (BAT412038081) | 1.90–6.80 A | One segment from 20 h to 5 h. The 10 h rating is withheld. | Unavailable. |
| CSPower CS12-15 15 Ah | 0.75–2.48 A | Two segments using 20 h at 0.75 A, 10 h at 1.38 A and 5 h at 2.48 A. The 8 h rating is withheld. | The 10 h test gives 65% at −15 °C, 85% at 0 °C, 100% at 25 °C and 102% at 40 °C. |

Use the CSPower PDF's 10.8 V constant-current discharge table for the fit. The product page's 5 h capacity uses a 10.5 V cutoff. Its separate 10 h temperature table supplies the temperature factors. The Victron datasheet covers charging-voltage compensation and gives no comparable discharge-temperature capacity curve for these three packs. Studio holds their capacity temperature factor at 1 and reports the missing evidence. [Victron specifications](https://www.victronenergy.com/upload/documents/Datasheet-AGM-Super-Cycle-battery-EN.pdf) · [CSPower discharge tables](https://www.cspbattery.com/uploads/CSPower-CS12-15-Durable-VRLA-AGM-Battery.pdf) · [CSPower temperature table](https://www.cspbattery.com/cspower-cs12-15-durable-vrla-agm-battery-product/)

The model converts bus watts to pack amps at 12 V nominal. It linearly interpolates the CSPower temperature factor between published points and applies that 10 h factor at every fitted current as a modelling assumption. When the current or temperature is outside the fit range, the model uses the factor at the nearest boundary and displays a warning. The actual demand still sets the draw rate. The resulting usable Wh estimate omits voltage sag, self-heating, aging and recovery. Installation capacity overrides scale the Wh estimate while keeping voltage and fitted current boundaries fixed. [Worked worksheet example](electrical-loads.md#worked-example-with-a-profiled-battery)
