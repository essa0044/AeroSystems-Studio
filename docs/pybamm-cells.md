# PyBaMM cell models

In **Measured battery**, the row **Compare with a battery model** sets a physics-based discharge from [PyBaMM](https://pybamm.org) beside the measured run and lists the papers that PyBaMM asks you to cite for it. The PyBaMM cell is always a different cell from the measured one: a published cell whose parameters come from the literature. Its curve shows what that cell does under the lab's load. It is not a prediction of RW3 or of any other measured cell, and every label says so.

## Install the optional extra

PyBaMM (BSD-3-Clause) is an optional extra. A normal install, CI's main checks and the Windows build do without it, and the Windows build cannot load it. To install it, run this from the repository root in Studio's virtual environment:

```
python -m pip install -e ".[pybamm]"
```

The extra pins PyBaMM 26.12.1.0 with its own `cite` extra, which adds pybtex (MIT) to format the citations. Without them, the row says that PyBaMM is not installed and gives this command. The Windows build leaves the row out. Studio does not import PyBaMM at start-up, only when you run it. Before that first import, Studio sets `PYBAMM_DISABLE_TELEMETRY=true` unless you have set it yourself, so PyBaMM neither asks on the terminal whether to send usage data nor sends any. See the [installed dependencies](third-party-notices.md#installed-dependencies) for the licences.

## Use the control

1. Open **Measured battery** and select a run under **NASA run**, or import or open one. PyBaMM is compared with the selected run's measurement: RW3, or one of the other cells.
2. Open **Compare with a battery model** below the plot, click **Compare with PyBaMM…** and choose a parameter set. PyBaMM runs off the interface thread, in about one to two seconds after its first import; the control waits until it finishes.
3. The voltage plot gains a grey dotted curve labelled with the set and its cell, followed by "a different cell". The time axis extends to PyBaMM's cutoff. The residual plot below it still shows the lab's own prediction.
4. The row shows the result: PyBaMM's time to 3.20 V, the measured time, PyBaMM − measured in minutes, and the voltage RMSE and mean difference in mV over the shared time. Below it are the cell and the run's conditions, the limits and the citations that PyBaMM reports for this run.

Selecting another run removes the curve, which was computed for the previous run's current and temperature. The one-page PDF and **Export run data** leave the PyBaMM curve out.

PyBaMM runs its single-particle model with electrolyte (SPMe) from full charge, that is, PyBaMM's initial state of charge 1 at the set's 4.2 V upper cut-off. It holds a constant current, the measured run's time-weighted mean current up to its cutoff, and a constant temperature, the time-weighted mean of the run's cell-sensor reading. A run without a temperature channel uses 25 °C. The run ends at the lab's 3.20 V cutoff. Both traces are linear between samples and end at their first 3.20 V crossing. The comparison interpolates both on their shared time, from 0 s to the earlier end, and integrates the PyBaMM − measured difference and its square exactly, as the lab does for its own residual. Studio compares the two discharges in absolute time at the same current and does not normalise them by capacity.

## Parameter sets offered

The lab's guide and the dataset registry describe RW3 only as an 18650 lithium-ion cell, without naming its maker or chemistry. At 1.00 A, it delivers about 2.0 A·h before reaching 3.20 V. None of PyBaMM's parameter sets is an 18650 cell, so Studio offers the two closest. The cell, chemistry and capacity are those that PyBaMM's parameter sets document; the format comes from the cell's paper.

| Set | Cell | Chemistry | Format | Nominal capacity | Why it is offered | The cell's paper |
|---|---|---|---|---:|---|---|
| `Chen2020` | LG M50 | NMC positive, graphite negative | cylindrical 21700 | 5.00 A·h | The closest format: cylindrical, though larger than an 18650. | Chang-Hui Chen, Ferran Brosa Planella, Kieran O'Regan, Dominika Gastol, W. Dhammika Widanage and Emma Kendrick. Development of Experimental Techniques for Parameterization of Multi-scale Lithium-ion Battery Models. *Journal of The Electrochemical Society*, 167(8):080534, 2020. doi:10.1149/1945-7111/ab9050 |
| `Ai2020` | Enertech cell | LiCoO2 positive, graphite negative | pouch | 2.28 A·h | The closest capacity and a layered-oxide positive, though a pouch cell. | Weilong Ai, Ludwig Kraft, Johannes Sturm, Andreas Jossen and Billy Wu. Electrochemical thermal-mechanical modelling of stress inhomogeneity in lithium-ion pouch cells. *Journal of The Electrochemical Society*, 167(1):013512, 2019. doi:10.1149/2.0122001JES |

Each run lists more papers than the cell's own: PyBaMM itself (Sulzer et al., 2021), the SPMe (Marquis et al., 2019), the solvers (SUNDIALS, CasADi), NumPy, SciPy, and the methods that set the initial state of charge. The list comes from PyBaMM's citation registry for that run, so it is complete for the run and changes with it. Cite these papers when you report a PyBaMM comparison.

## Worked comparison with RW3

The selected run is RW3 step 945, the first reference discharge after 50 random-walk cycles. Its measured cutoff is at 116.62 min. PyBaMM runs at its mean current, 1.000 A, and mean cell-sensor temperature, 24.2 °C. `tests/test_pybamm_cells.py` checks these numbers.

| Set | PyBaMM cutoff | PyBaMM − measured | Voltage RMSE | Mean difference | Charge to 3.20 V |
|---|---:|---:|---:|---:|---:|
| `Chen2020`, LG M50 | 280.46 min | +163.84 min | 280.0 mV | +264.7 mV | 4.67 A·h, 6.5 % under nominal |
| `Ai2020`, Enertech cell | 148.41 min | +31.79 min | 119.6 mV | +107.7 mV | 2.47 A·h, 8.5 % over nominal |

Both sets last longer than RW3, and their voltage is higher throughout the shared 116.62 min. The LG M50 holds 2.4 times RW3's charge, so at the same current it runs at a lower rate for much longer. The Enertech cell is closer in capacity and in voltage, but it is still a different cell. The test accepts a charge to 3.20 V within 10 % of PyBaMM's nominal capacity, because the lab stops at 3.20 V rather than at each set's own lower cut-off. Each run took 0.9 to 1.5 s on the development machine, after about 1.5 s for PyBaMM's first import.

## Limits

- **A different cell.** No PyBaMM set describes RW3, RW4, RW5 or RW6. The comparison shows how a published cell differs from the measured one; it cannot say how well physics predicts RW3.
- **Parameters from the literature.** The sets keep their published parameters. None of them is fitted to RW3's runs, and Studio does not fit them.
- **No thermal coupling.** The SPMe here is isothermal at the run's mean cell-sensor temperature. The cell's own heating, and any difference between the sensor and the cell's interior, are not modelled.
- **No ageing.** Each set describes a fresh cell, while RW3 step 945 follows 50 random-walk cycles.
- **One load.** Each run holds the measured run's mean current. The comparison does not cover the random-walk loads or other currents.
