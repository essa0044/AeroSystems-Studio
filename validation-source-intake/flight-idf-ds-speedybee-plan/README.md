# IDF-DS SpeedyBee circuit plan and one GPS lap

César García-Gascón et al., Fixed-Wing UAS Telemetry Benchmark (IDF_DS),
Zenodo record 16992976, DOI 10.5281/zenodo.16992975.
Licence in Zenodo metadata: CC BY 4.0 (see LICENSE-CC-BY-4.0.txt).
Source archive `Speedybee DataSet.zip`, MD5
fa6210078d8f615118027a5310dfc99c, verified against Zenodo listing.

Files copied unchanged from the archive:
- `cheste_QGroundControl.plan` — preflight QGroundControl mission plan,
  cruiseSpeed 15 m/s, waypoint items with lat/lon/altitude.
- `LLombay_Cheste_circuit.kml` — circuit coordinates/waypoints.
- `Lap001_gps.csv` — GPS track, columns time (us), fix, satellites,
  lat/lon, altitude, GPS speed, ground course, hdop/eph/epv, NED velocity,
  home lat/lon.
- `upstream-Readme.md` — upstream notes (120 flights, 3,981 m circuit;
  flights 117-120 pitot uncalibrated).

Gap filled: a real preflight plan (not only logged navigator items as in
flight-idf-ds-lap001) paired with a real track, for Survey flight
pipeline/withheld-leg work. Still missing for a scored survey claim:
takeoff mass/loading/CG for this lap and independent wind/weather.
Wind in IDF-DS is an onboard estimate. Do not claim the survey
validation criterion closed from these files alone.
