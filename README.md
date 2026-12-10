# AeroSystems Studio

A desktop workbench for exploring how installed equipment changes an aircraft’s balance, electrical reserve and equipment-bay temperature. Edit a civilian research aircraft, compare repeatable scenarios, and run a separate Cessna 172P cruise experiment.

![Desktop configuration workspace with equipment stations and live aircraft metrics](docs/workbench.png)

## Run locally

On **Windows**, install 64-bit Python 3.12 with the Python launcher, then double-click **Launch Studio.cmd** in this folder.

On **Linux**, install Python 3.12 with venv support and run these commands from the repository root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m aerostudio
```

Initial dependency installation requires internet access. Once installed, the editor, both simulation engines, project files and CSV exports work offline.

## Try a generator outage

1. Open the default survey aircraft. Select an installation on the 3D aircraft or in the architecture view. The default configuration draws 390 W from a 900 W generator and carries a 180 Wh battery.
2. Run a 45-minute systems experiment with the fault set to **None**. Select **Pin run as baseline**.
3. Set the fault to **Generator outage** at minute 15 and run again. Compare the battery charge and unserved demand traces. The battery supplies the 390 W load until about minute 42.7. The remaining demand totals 15 Wh.
4. Disconnect the survey sensor in the designer and repeat the outage. Its mass stays aboard, while the connected load and battery drain decrease. Export the current and baseline time histories to CSV to inspect the differences.

The [nominal configuration](examples/survey-nominal.json) and [generator outage configuration](examples/survey-generator-outage.json) are ready to open under **Project → Open project**. In the systems lab, **Snapshots → Save last run configuration** saves the inputs used for the last completed run, even after further edits. A collaborator can open that JSON or choose **Snapshots → Load configuration as baseline** to reproduce it with the same version of Studio.

## What the models represent

| Workspace | Behavior and assumptions |
| --- | --- |
| Aircraft design | Orbit and zoom the 3D aircraft, add or remove equipment, and edit its station, mass, power demand and bus connection. Adjust generator output and usable battery capacity per installation. Longitudinal CG includes the empty airframe and every installed component. Project JSON stores the configuration and systems scenario. |
| Electrical architecture | Sources, storage and loads share one ideal DC bus. The diagram shows nominal generation, connected demand, available margin and battery capacity. Select a node to edit the installation. |
| Systems experiments | Generators support demand first. Storage starts full and supplies the deficit up to its discharge limit. Loads share available power proportionally. The bay has one thermal mass, a fixed ambient temperature, and passive and fan cooling. Faults can remove generation or disable cooling from a chosen time. |
| Reference flight | The bundled JSBSim C172P trims for level cruise in still air. Compare the reference load with installed equipment represented as a single mass at the C172P baggage station. The reference experiment accepts up to 54 kg of equipment. Adjust speed, altitude, duration and a throttle change, then view or export the response. |

The systems model uses synthetic airframe and equipment ratings. The generic design’s individual equipment stations determine its own CG, while the C172P uses its upstream geometry, mass distribution and aerodynamic data. Independent validation against measured aircraft and equipment data is pending. [JSBSim C172P model](https://github.com/JSBSim-Team/jsbsim/blob/master/aircraft/c172p/c172p.xml)

## Work together

Codex and Claude can edit separate clones of the same GitHub repository. Each contributor can develop a branch locally, then use a pull request for review and integration. [Collaboration guide](CONTRIBUTING.md)
