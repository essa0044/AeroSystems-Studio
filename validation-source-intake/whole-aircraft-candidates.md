# Whole-aircraft data candidates (8.5)

*Leads gathered from web search results on 20 December 2026. No dataset file was opened: the dataset hosts are not on this environment's allowlist. Check each "meets" entry against the files before an intake. Nothing here is registered or bundled.*

## Summary

No openly published source found so far meets all five requirements for one small electric fixed-wing aircraft. The closest is the Southampton FliTePlat "Believer" (already in the registry). It has CC BY flight data, a CC BY paper with geometry, and a 12×6 in two-blade propeller (6 in is the pitch). It lacks a measured propeller map, a battery cell characterisation and a mass breakdown. The NTNU Skywalker X8 is the best-documented airframe (CC0 flight data; mass, inertia and aerodynamics in papers) but none of the X8 sets found is a level speed sweep with pack power. Avistar (Boston University UAVDB) and the NASA Edge 540T are new candidates with propulsion and battery data but unconfirmed licences. Search was limited: only web-search snippets, with no dataset files opened. Every "meets" entry below is a lead to verify, not a confirmed fact. Allowed-host fetches did not reach any dataset files.

## Candidates

Host allowed = on this machine's allowlist (github.com, raw.githubusercontent.com, codeload.github.com, gitlab.com, bitbucket.org, data.nasa.gov, m-selig.ae.illinois.edu, package registries).

| # | Source | Host / allowed? | Licence | Reqs 1-5 | Gaps |
|---|---|---|---|---|---|
| 1 | Southampton FliTePlat "Believer", dataset doi:10.5258/SOTON/D3042; paper doi:10.1017/aer.2023.61 | eprints.soton.ac.uk, cambridge.org: **not allowed** | Dataset CC BY (per record). Paper open access; licence not checked | 1: flights with power, airspeed and rpm (registry; speed-step content unverified). 2: span 1.96 m, area 0.488 m², MAC 0.275 m, MTOM 5.5 kg (paper table). Airfoil, CG and inertia not found. 3: twin motor, 12×6 in 2-blade propeller. Motor and ESC models not confirmed. 4: not found. 5: not confirmed | Airfoil, inertia, propeller map, battery data. Readme says component specs were web-scraped from commercial sites. Check the readme and thesis dataset parts |
| 2 | NTNU Skywalker X8: system-id campaign (May 2023, Agdenes), DataverseNO doi:10.18710/U4TLYV. Related: rime-ice set doi:10.18710/NNHVBP | dataverse.no: **not allowed** | CC0 1.0 for the system-id set (listing). Ice set: not seen | 1: 17 short (~10 s) maneuvers, not a speed sweep. Channels unverified. 2: mass 3.364 kg; Ix 0.325, Iy 0.140, Iz 0.400, Ixz 0.029 kg·m²; MAC 0.36 m, span 2.10 m, area 0.75 m² (Løw-Hansen et al. 2024/25, Table 1). Gryte et al. 2018 (doi:10.1109/ICUAS.2018.8453370) gives wind tunnel and CFD aerodynamics. 3-5: not confirmed | A level speed sweep with pack power. Motor, ESC, propeller and battery specs. Airspeed sensor calibration. Gryte 2018 tables not read. Check the DLR PDF (elib.dlr.de/205751) and the NTNU repository (hdl.handle.net/11250/3052344), all not allowed |
| 3 | Avistar Elite (Great Planes trainer), Boston Univ. UAVDB; papers at cs-people.bu.edu/rmancuso/files/papers/ (UAVDB_Avistar_AIAAScitech20, ExtTestingAvistar_AIAA23); par.nsf.gov/biblio/10213613 | bu.edu, par.nsf.gov, uavdb.org: **not allowed** | Not found. Treat as no licence stated | 1: flight data logged at 400 Hz with pitot-static airspeed, battery and motor channels. Speed steps unverified. 2: UAVDB lists ground tests incl. moment of inertia. Wing numbers not read. 3: electric conversion with motor/ESC instrumentation; UAVDB says components such as propellers are tested. 4: Thunder Power ProLiteX 4S 6 Ah LiPo (14.8 V). 5: Al Volo FC+DAQ | Licence and download terms. Public data availability not confirmed. Geometry not read. Speed-sweep content unconfirmed |
| 4 | NASA Edge 540T (33% scale), "Battery Charge Depletion Prediction on an Electric Aircraft", data.nasa.gov (DASHLINK_875); paper phmc_13_066 | data.nasa.gov: **allowed** (catalog entry read). The data files live on c3.nasa.gov: not allowed | "License not specified" in catalog | 1: flight runs with battery monitoring. Airspeed and speed steps unknown. 2: span 100 in, length 98 in, area 1881 in² (1.21 m²), weight 47.4 lb (21.5 kg) (NASA papers). 4: four 18.5 V 6000 mAh LiPo packs; battery model in papers | Catalog record lists only the PDF, not the data. Airspeed, propeller and motor data unconfirmed. Aerobatic airframe, so a different flight regime. Upper edge of the 1-25 kg range |
| 5 | MakeFlyEasy Striver Mini VTOL ArduPilot logs, IEEE DataPort | ieee-dataport.org: **not allowed** | Not seen | 1: real ArduPilot logs; speed-step content unknown. 2: span 2100 mm only. Rest unknown | Lift+cruise VTOL, so hover motors add drag and mass. Single airframe. Would need checking |
| 6 | TU Delft Cyclone (registry) github.com/tudelft/propeller_airspeed_sensor | github.com: **allowed** | CC BY 4.0 | 3: drive in tunnel and flight. Rest as registry | Not re-researched. Requirements 1, 2, 4 not found |
| 7 | UIUC propeller database (registry), m-selig.ae.illinois.edu | **allowed** | Not re-checked | 3: APC Thin Electric 12×8, Aero-Naut CAM 11×10 | The 12×8 does not match the 12×6 Southampton propeller. Check whether a 12×6 APC test exists |
| 8 | Cambridge drag-curve paper (the Southampton paper), glide and power-on methods on a 5 kg twin-motor platform | cambridge.org: **not allowed** | Not checked | Method reference for deriving drag from voltage and current | Raw data is the Southampton set in row 1 |
| 9 | Quadplane VTOL flight-test data, github.com/AdamDony/quadplane-px4-flight-data; paper doi:10.1109/JMASS.2026.3745464 | github.com: **allowed** | CC BY 4.0 (LICENSE file) | Checked in the repository's files on 20 December 2026. 1: one PX4 flight with about 4 min of wing-borne pattern flying at about 15 m/s indicated, `BATT.csv` (pack V, I, mAh) and `AIRS.csv` (indicated and true airspeed) at 1 Hz, attitude at 22 Hz. One cruise speed, not a sweep. 2: wing CAD and S1223 templates, a 2-D Fluent polar for a 0.292 m × 1.016 m panel. The paper gives the gross mass only as an estimate, 4 to 6 kg. 3: a pusher motor with a folding propeller; the paper estimates the motor's kV. 4: 6S Li-Po, 2,695 mAh used. 5: PX4 sdlog2 channels documented | No speed sweep, no measured mass, propeller or motor, and four lift rotors that add drag in cruise. Useful at most for a single-speed power check |

Not found: ETH AtlantikSolar needs no further work here (non-commercial terms already known). The DJI Matrice 100 dataset (Scientific Data, doi 10.1038/s41597-021-00930-x) is a multirotor. It uses commanded ground speed, not airspeed, so I excluded it.

## Recommendation

Best single aircraft: **Southampton FliTePlat "Believer"**. It is the only candidate with CC BY flight data that has power, airspeed and rpm, plus a paper with measured geometry and a named propeller. Combine:
- the D3042 flight data and the geometry table in the aer.2023.61 paper;
- UIUC propeller data, only if a 12×6 (or close) APC test exists;
- a manufacturer discharge curve or a bench cell test for the battery. None was found.

Runner-up: **NTNU X8**, if a level speed sweep exists in the DataverseNO files. It has the best mass, inertia and aerodynamic documentation, but its propulsion is undocumented in the sources seen.

The owner must decide or request:
1. Allow dataverse.no, eprints.soton.ac.uk and cambridge.org (or let the owner fetch the files by hand). Without them the channel and speed-step checks cannot be done.
2. Ask the Southampton authors for the airfoil, mass breakdown, motor/ESC models, battery model and power-module calibration.
3. Ask NTNU for the propulsion specs and any speed-sweep logs. Ask Boston University and NASA what licence applies to Avistar and Edge 540T; both are stated nowhere I could see.
4. Redistribution decisions on the licences above are the owner's.

## Secondary note: survey-style logs

I did not find a real survey-style flight log with its plan, loading and independent weather. PX4's public log site (review.px4.io) holds a large pool of logs, but they are mostly multirotor and uncurated. It is not on the allowlist, and I didn't pursue it.
