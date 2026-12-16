# NASA random-walk battery archives

The original ZIPs are kept outside Git. NASA PCoE publishes the battery measurements, notes and plotting examples. The catalogue marks the data public and links its government works policy. NASA's Zenodo record supplies the original file sizes and MD5 checksums. The names below are the NASA catalogue filenames. [NASA PCoE record](https://doi.org/10.5281/zenodo.15277374) · [Government works policy](https://www.usa.gov/government-works)

| NASA part | Original ZIP | Bytes | SHA-256 | Cell files in MATLAB and R |
| --- | --- | ---: | --- | --- |
| [1](https://data.nasa.gov/dataset/randomized-battery-usage-1-random-walk) | `1.Battery_Uniform_Distribution_Charge_Discharge_DataSet_2Post.zip` | 446,404,182 | `b4bdaf590b45c2e784174d1ad6e1556cac7b806fe5c0472092112fba46e96675` | RW9, RW10, RW11, RW12 |
| [2](https://data.nasa.gov/dataset/randomized-battery-usage-2-room-temperature-random-walk) | `2.Battery_Uniform_Distribution_Discharge_Room_Temp_DataSet_2Post.zip` | 120,125,009 | `18bf47337577e07872919327a6ee994adc59e33fd2901d69c5911c26102837b8` | RW3, RW4, RW5, RW6 |
| [3](https://data.nasa.gov/dataset/randomized-battery-usage-3-room-temperature-variable-recharge-random-walk) | `3.Battery_Uniform_Distribution_Variable_Charge_Room_Temp_DataSet_2Post.zip` | 140,923,718 | `4e757b8b4e574202c32702000e1002f7a235d1c83a5729cef584ce528f3a4859` | RW1, RW2, RW7, RW8 |

All three local originals were found and passed SHA-256 and ZIP CRC checks. Each has 14 entries, including directories, four MATLAB cell files, four R cell files, plotting code and two README formats. The ZIP checks cover the archive structure and cell filenames. The archive documents elapsed and relative time (s), voltage (V), current (A), temperature (°C), step type, comment and date.

## Verify or fetch

Run the tool from a source checkout with Python 3.12. **Verify** is offline and reads existing files in place. Pass one or more local folders with `--source-dir`. It also recognizes the kit's renamed part 2 file, `NASA_RW2_random_discharge_room_temperature.zip`.

```text
python tools/nasa_archives.py verify --source-dir "/path/to/verified-nasa-zips" --source-dir "/path/to/kit/archives"
python tools/nasa_archives.py fetch --part 2
python tools/nasa_archives.py fetch
```

**Fetch** requests absent archives from NASA. The default cache is outside the checkout, under `%LOCALAPPDATA%/AeroSystems-Studio/nasa-random-walk` on Windows, `$XDG_CACHE_HOME/AeroSystems-Studio/nasa-random-walk` where configured, or the user's platform cache directory. Override it with `--cache`. All three originals total about 707 MB. An interrupted download leaves a `.part` file. Repeating the command requests the remaining bytes and validates the server's byte range. If the server ignores the range and returns the full original response, the tool restarts the partial download. A complete ZIP is placed in the cache only after verification. An existing complete file is checked before use. If a partial reaches the expected size but fails verification, move it out of the cache before retrying. If the NASA endpoint is unavailable, obtain the identical ZIP through the NASA PCoE record and use the offline command.

## Experimental scope

- Part 1 applies randomized charging and discharging currents between −4.5 and +4.5 A in five-minute periods. Reference tests follow 1,500 periods.
- Part 2 applies room-temperature random discharge at 0.5–4 A with periodic reference cycles. Studio bundles three of cell RW3's 1 A reference discharges, the first one of RW4, RW5 and RW6, and the first six random discharges of all four cells.
- Part 3 applies room-temperature random discharge at 0.5–4 A to 3.2 V with variable recharge duration. The archive documents 2 A reference discharge after 50 cycles.

The part number identifies a NASA experimental series. Cell RW3 is in part 2. Variable-current random-use and ageing traces provide useful experimental evidence when matched to the modeled protocol. They do not establish an independent multi-load holdout or validation by archive inspection alone. Cite B. Bole, C. S. Kulkarni and M. Daigle, *Adaptation of an Electrochemistry-based Li-Ion Battery Model to Account for Deterioration Observed Under Randomized Use*, PHM Society, 2014. [Companion paper](https://doi.org/10.36001/phmconf.2014.v6i1.2490) · [Studio measured battery lab](measured-battery-lab.md)
