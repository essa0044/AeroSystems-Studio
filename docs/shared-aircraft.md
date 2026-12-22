# Shared electric aircraft

Use **Project → Shared electric aircraft…** to connect a wing, drive and flight battery from [Aerodynamics](aerodynamics-data.md) to selected equipment in **Configuration**. The project keeps the captured design. It reads the current mass, power and enabled state of the selected installations each time they change.

## Try it

1. Set up an electric design in **Aerodynamics**. Include the structure, drive and flight battery in the supported mass. Leave out only the equipment you plan to add in the next step. To use the best feasible design from a completed [design sweep](design-sweeps.md#optimise-under-limits), leave the sweep results open.
2. Open **Project → Shared electric aircraft…**. Choose the current Aerodynamics inputs or the best feasible design. On a project with an existing link, **Keep saved design** lets you review the equipment without replacing the aircraft.
3. Check each extra installation once. A disconnected installation still adds mass. Only enabled installations add demand. A project generator or project storage device cannot be added to the flight battery. The preview checks constant-power endurance at the airspeed set in the **Endurance** step of **Aerodynamics**. That speed can be outside the new aircraft's envelope.
4. Choose **Use design** and **Project → Save project**. Open the **Mission** step of **Survey flight**. Under **Battery energy**, set **Battery power from** to **Shared electric aircraft**. Set a speed supported in both level flight and turns and choose **Fly mission**.
5. Edit a linked load in **Configuration** and return to Survey flight. Studio updates an already flown mission, including the reserve. Removing a linked device leaves the equipment list incomplete. Review the selection and apply again before using that design. **Remove link** leaves the original Aerodynamics inputs and project equipment intact.

For a small test, start with the generic propeller, 3.50 kg design and a sensor with illustrative overrides of 0.15 kg and 4 W. Select just that sensor. With a 15 m/s mission the electric model flies at 3.65 kg. Raising the sensor to 7 W adds 3 W to level and turn power. Disabling the sensor removes its demand and keeps the 3.65 kg mass.

## What changes

The project records the wing, aerodynamic model, drive, battery data and the source of the capture. The selected installation IDs refer to the project's current equipment, including its rating notes. Change the equipment ratings once in Configuration. Changes in Aerodynamics leave the capture alone until you choose a new design. The sweep winner was evaluated before any additional equipment was selected. Check its operating point again with the added mass and demand.

Each enabled selected device draws its installed rating continuously. This estimate omits conversion losses, bus faults, switching schedules, generation and intermittent duty. The survey [mission energy calculation](survey-missions.md#energy-from-the-electric-endurance-chain) uses the already installed flight battery. It adds the linked equipment demand once in place of manual auxiliary power. The mission summary and the [energy CSV](survey-missions.md#energy-csv-columns) name each item with its power, and the CSV also gives the equipment mass that the design includes. The link leaves the synthetic bus airframe, its centre of gravity, the C172P and J-3 reference models and the independent flight-test record unchanged.

## Save and reopen

- **Aircraft project** files with an electric link use schema 5. The project includes the captured model, equipment IDs and a checksum. Files without the link still use the earliest sufficient schema, 2 through 4. Studio also reads schema 1. The project limit stays 2 MB.
- **Survey scenarios** with an electric design use version 4. The file freezes the resolved design and auxiliary demand. It reopens as an independent **Electric endurance chain** snapshot, even with a different project open. The file holds the total mass and load, not the equipment list, and the reopened mission says so. Select **Shared electric aircraft** to use the current project instead. The electric file limit is 2 MB. Versions 1 through 3 keep the 64 KiB limit and start with assumed cruise power.
- **Aerodynamics experiments** keep their own inputs, limits, sweep and flight evidence. Saving a project or a survey does not save that experiment. Use [Save experiment…](flight-power.md#save-and-reopen-an-experiment) for the full comparison.

Shared projects and electric scenarios include the design inputs and any associated component data. Check those files before sharing.
