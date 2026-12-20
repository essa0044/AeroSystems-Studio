

**UAV FLIGHT TELEMETRY DATABASE**



This repository contains a database of UAV flight telemetry data collected over a 3,981 m circuit.

A total of 120 flights are published, all performed with the same UAV configuration and onboard electronics.

Flights were conducted on different days.



**DATA ORGANIZATION**



The same data is provided in two complementary layouts so the reader can choose the most convenient format:



**1. Ungrouped flights**



One folder per lap/flight (120 in total).



Inside each flight folder there are ~160 CSV files, one file per telemetry variable.



Useful when working with individual signals independently (each CSV corresponds to a single variable time series).



**2. Grouped Flights**



One CSV per flight (120 files).



All telemetry variables are included as separate columns in the same file.



Convenient for direct analysis, plotting, or ML pipelines that expect a single table per flight.



Packaging note: In the “Grouped flights.zip”, all variables from each flight are consolidated into a single CSV file per flight (therefore, there are as many files as flights, and each opens as one sheet in Excel).



**CONTENTS**



CSV files with telemetry data for all flights (in both Grouped and Ungrouped layouts)



Flight plan created with QGroundControl



KML file with the circuit coordinates and waypoints



**NOTES**



IMPORTANT: Flights 117–120 were performed without a calibrated Pitot tube.

Wind estimation measurements from these flights may include an offset that should be corrected.



**AUTHORS \& LICENSE**



This dataset was compiled by researchers at the

Universitat Politècnica de València (UPV).



It is released for free use in education and research.



**CONTACT**



For questions or further information, please contact:

Email: info@institutoidf.com



Web: https://institutoidf.com/

