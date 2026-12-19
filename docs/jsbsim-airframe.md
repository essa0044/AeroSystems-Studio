# A JSBSim aircraft from an Aerodynamics design

`aerostudio/jsbsim_airframe.py` turns an electric design from the **Aerodynamics** workspace into a JSBSim 1.3.3 aircraft (roadmap 5.3). The design is either a file written with **Save experiment…** (`.aero`, a JSON file) or the workspace's default design. The design supplies the wing study, the Electric endurance chain inputs and the **Chain at true airspeed** value, which is used as the cruise speed. **Export JSBSim aircraft…** in the **Electric endurance chain** writes the design on screen. The command line and Python write a saved one.

The ZIP has the same layout as the trainer export ([Trainer flight](trainer-flight.md#export-a-jsbsim-aircraft)):

| File | Contents |
| --- | --- |
| `aircraft/studio_electric/studio_electric.xml` | Geometry, mass and inertia, flight controls, 21 aerodynamic functions, and 2 that correct the propeller's gyroscopic moment |
| `engine/studio_electric_motor.xml` | JSBSim `electric_engine` with the motor's maximum shaft power |
| `engine/studio_electric_propeller.xml` | The design's propeller: CT and CP against the advance ratio J |
| `README.txt` | How to load, spin up and trim the aircraft |
| `provenance.json` | Each value and table with its basis and source, the sources, the endurance chain's cruise point, the short-period estimate, the steps per second, each file's SHA-256, and `experiment_sha256` |

Each aerodynamic function and table, and each mass, inertia and propulsion value, has a basis and a source in its XML `<description>`. `provenance.json` repeats them:

- **measured:** taken from the design, which may hold measurements or entered values;
- **model:** an equation applied to the design;
- **assumed:** a typical value from a named source.

The same design gives the same bytes in one Python process. Every number is written to 7 significant digits, in the XML and in `provenance.json`, so another process or computer can differ only where floating point moves the 7th digit. `experiment_sha256` is the only field that records where the design came from. It is the SHA-256 of the saved experiment file, or `null` for a design built in memory.

## Generate the bundle

In **Aerodynamics**, set the cruise speed in **Chain at true airspeed** and press **Export JSBSim aircraft…** beside it. Studio checks the design first, so a refusal appears below the button before you choose a file. The file is the one that the saved experiment gives, except that `experiment_sha256` is `null`.

From the command line:

```
python -m aerostudio.jsbsim_airframe experiment.aero aircraft.zip
python -m aerostudio.jsbsim_airframe --default aircraft.zip
python -m aerostudio.jsbsim_airframe --default --static-margin 0.15 aircraft.zip
```

In Python, use `jsbsim_airframe.save_bundle(path, jsbsim_airframe.load_design("experiment.aero"))`, or pass `jsbsim_airframe.default_design()`. `bundle()` returns the bytes. A design that cannot become an aircraft raises `jsbsim_airframe.Refused`. The command line exits with status 1 and writes nothing:

- **The endurance chain refuses the cruise point.** The airspeed may be outside the wing data, or the cells may exceed their current limit. The message gives the chain's own reason.
- **The propeller has no data at the advance ratio that the cruise point needs.** The generator does not extrapolate.
- **The cruise trim angle is outside the polar.**
- **The design is not supported.** It has more than one motor, or its whole-aircraft polar has a reference area different from the wing study's planform area.
- **The aircraft is too light for its wing.** JSBSim's trim uses the previous try's rate of change of α. For a very light aircraft this sends its search for the elevator the wrong way, and it gives up. The message names a mass that works, with a margin. At sea level and an aspect ratio of 10 that is 0.18 kg per square metre of wing for a chord of 0.2 m, and 0.45 kg/m² for 0.5 m.

## Fly it with JSBSim's Python API

```python
import io, zipfile
from aerostudio import jsbsim_airframe

zipfile.ZipFile("aircraft.zip").extractall("studio_aircraft")
fdm, point = jsbsim_airframe.trim("studio_aircraft")  # full trim at the cruise point
flight = jsbsim_airframe.free_flight(fdm, seconds=30)  # elevator doublet, then hands off
omega_rad_s, damping = jsbsim_airframe.short_period(flight)
```

`trim(directory, speed_m_s=None, altitude_m=None)` loads the aircraft and sets the initial conditions. It spins the propeller up and sets `simulation/do_simple_trim` to 1. It returns the FDM and a `TrimPoint` with α, elevator, throttle, CL, drag, thrust, J, rpm and shaft power, in SI units and degrees. It refuses a flight condition when:

- level flight needs a lift coefficient outside the lift table, so the trim α would be outside the polar;
- the trimmed α is outside the polar;
- the elevator is beyond its limits;
- the throttle is above 1.

Without Studio, follow `README.txt`. Before trimming, it spins the propeller up for 6 s in flight, for two reasons:

- **The trim needs a turning propeller.** JSBSim trims an engine by stepping the propeller speed in 0.5 s steps from its current value. If the propeller starts at rest, the electric engine's constant power produces an enormous torque, and the propeller speed overshoots on every step. If the propeller starts near its operating point, the steps settle.
- **The throttle must follow the propeller speed.** JSBSim applies the engine's power, divided by the propeller speed, to the aircraft as torque. From rest, the whole cruise power would roll the aircraft at hundreds of radians per second, and some designs never recover. The throttle is therefore limited to twice the cruise torque until the propeller is up to speed. Do the same in your own scripts whenever the motor starts in flight.

The bundle also sets the number of steps per second. JSBSim moves the aircraft forward in equal steps, 120 per second unless told otherwise. With too few, a motion that should die out grows at every step until JSBSim gives no numbers at all. For most aircraft that motion is roll, and a light aircraft with a large wing rolls the fastest. For others it is the Dutch roll, the yawing and rolling from side to side. Each bundle therefore asks for 120 steps per second or a multiple of that: at least twice what the aircraft needs at its top speed in level flight. `trim()` sets the rate, `README.txt` gives the command, and `provenance.json` has it under `time_step`, with that top speed. A steep dive can be faster, so choose more steps with `fdm.set_dt()` for one.

The trim restores the initial conditions, so only the propeller speed remains from that flight.

## The default design, worked

The default design comes from the defaults of the wing study and the Electric endurance chain, with the measured APC 12×8 propeller. It has a 3.5 kg mass, a rectangular 0.40 m² wing with a 0.20 m chord, a 2.0 m span and aspect ratio 10, and e 0.85. Its 0.006 m² parasite drag area and 4S3P NASA RW3 pack are assumed. The cruise point is 15 m/s at 0 m. The numbers below are from `tests/test_jsbsim_airframe.py`.

| Quantity | Value |
| --- | --- |
| Horizontal tail, assumed | 0.0625 m² and 0.50 m span, aspect ratio 4, taper 0.5. The tail arm is 0.64 m |
| Vertical tail, assumed | 0.050 m² and 0.274 m high, aspect ratio 1.5, taper 0.5 |
| Lattice | Wing alone 4.84 /rad. Tail alone 3.69 /rad. Wing and tail 5.29 /rad. dε/dα 0.289 |
| Neutral point and CG | 0.0984 m and 0.0784 m aft of the wing's leading edge, or 49.2 % and 39.2 % MAC |
| Inertia, assumed | Ixx 0.219, Iyy 0.144, Izz 0.313 kg·m². Fuselage length 1.07 m |
| Engine, assumed | 125.9 W maximum shaft power |
| Steps per second | 120. At the cruise point, the Dutch roll grows below about 19 |
| Bundle | 16,026 bytes |

The comparison below uses JSBSim 1.3.3 with full trim, at 45° latitude.

| At 15 m/s | Endurance chain | JSBSim trim | Difference |
| --- | --- | --- | --- |
| α | 3.981° | 3.947° | −0.034° |
| CL | 0.6226 = m g/(q S) | 0.6197 | −0.47 % |
| Drag | 2.329 N | 2.319 N | −0.40 % |
| Propeller speed | 4,787 rpm | 4,778 rpm | −0.19 % |
| Shaft power | 47.32 W | 47.12 W | −0.44 % |
| Elevator and throttle | — | +0.02°, 0.374 | |

The differences have the following causes:

- **CL:** JSBSim's thrust acts along the body axis, so T sin α (0.16 N) carries 0.47 % of the weight. The test checks that lift plus T sin α equals m g within 0.2 %.
- **Drag and power:** the lower CL brings the induced drag and the thrust down with it.
- **Advance ratio:** JSBSim uses the axial speed V cos α, where the chain uses V.

The free flight starts with an elevator doublet of ±5 % of the command, about +1.15° and −1.4°, for 0.5 s each way. It then runs for 30 s hands off. In that time α differs from the trim by at most 1.4°, the altitude by 0.4 m and the bank angle by 0.1°, and the airspeed stays between 14.77 and 15.20 m/s. The RMS pitch rate falls from 0.0129 rad/s between 1 s and 10 s to 0.0019 rad/s after 20 s.

The short period is measured by an equation-error least-squares fit of α̇ and q̇ to α, q and the elevator over the first 3 s, using the eigenvalues of the fitted matrix:

| Short period | Natural frequency | Damping ratio |
| --- | --- | --- |
| Measured in JSBSim | 8.10 rad/s | 0.70 |
| Approximation [9]: ω² = Zα Mq / V − Mα, ζ = −(Mq + Mα̇ + Zα / V) / (2ω) | 8.37 rad/s | 0.74 |

The approximation uses the lift table's slope at the cruise angle, 5.06 /rad, and leaves out CLq, speed and the propeller. The tests allow a 10 % difference in frequency and 0.1 in the damping ratio.

## Every coefficient: basis and source

The numbers in this table are for the default design. Per-radian values are per rad of α, β, the rate p b/2V, q c/2V or r b/2V, or the deflection. Numbers in brackets refer to the sources below.

| Value or function | Default | Basis | Source |
| --- | --- | --- | --- |
| Mass, wing area, chord, span, cruise speed and altitude | 3.5 kg, 0.40 m², 0.20 m, 2.0 m, 15 m/s, 0 m | measured | The design |
| CL(α) table, `aero/function/CL-wing` | 27 rows, −4.09° to 12.87° | model | Lifting line [1] on the chain's section data: the E387 tunnel runs at the cruise Reynolds number, 205,378, or an imported polar |
| CD profile against CL | 55 rows, CL 0.02 to 1.08 | measured, or the step's basis | `endurance.drag()` at the cruise speed: E387 tunnel data, an imported polar, or a whole-aircraft polar and CD0 and K |
| CD induced against CL | CL² / (π e AR) | model | As the chain does [1] |
| CD parasite | 0.015 | assumed | Drag area over wing area, as in the chain |
| CL_alpha (wing and tail), neutral point | 5.29 /rad, 0.0984 m | model | Vortex lattice [2] |
| Cm_alpha about the CG | −0.529 /rad | model | −CLα (x_np − x_cg)/c [2] |
| Static margin and CG | 10 % MAC, 0.0784 m | assumed | A stated design choice, `--static-margin` |
| Cm0 | 0.0367 | assumed | Tail incidence rigged for zero elevator at the cruise point |
| Tail volume coefficients | 0.50 and 0.04 | assumed | [3], homebuilt aircraft |
| Tail arm | 3.2 MAC, 0.64 m | assumed | [4]: C172P 15.7 ft / 4.9 ft |
| Tail aspect and taper ratios | 4 and 0.5, 1.5 and 0.5 | assumed | [5] |
| Fin lift slope | 2.09 /rad | model | Helmbold [10] |
| CLq, Cmq, Cm_alphadot | 3.52, −10.8, −3.12 /rad | model | Tail terms [9] with the lattice's a_t and dε/dα |
| CY_beta, Cn_beta, Cnr | −0.262, 0.0801, −0.0490 /rad | model | Fin terms [9]. No fuselage term |
| Clp, Cl_beta | −0.806, −0.0793 /rad | model | Strip theory [11]. Cl_beta includes the fin term |
| Dihedral | 3° | assumed | [6], unswept mid wing 2–4° |
| Control chords and aileron span | 30 % elevator and rudder, 25 % ailerons, 50–90 % of the semispan | assumed | [7] |
| Control effectiveness τ | 0.5 | assumed | [8] |
| CL_de, Cm_de | 0.288, −0.881 /rad | assumed | a_t τ S_h/S and −a_t τ V_H [8, 9] |
| Cl_da | 0.339 /rad | assumed | Strip theory [11] with τ [8] |
| CY_dr, Cn_dr, Cl_dr | 0.131, −0.0400, 0.0080 /rad | assumed | Fin terms with τ [8, 9] |
| Control limits | Elevator −28° to +23°, aileron −20° to +15°, rudder ±16° | assumed | [4] |
| Fuselage length | Tail arm / 0.6 = 1.07 m | assumed | [12] |
| Ixx, Iyy, Izz, Ixz | 0.219, 0.144, 0.313, 0 kg·m² | assumed | Radii of gyration 0.25, 0.38, 0.39 [13] |
| Electric engine power | 125.9 W | assumed | (I − I0)(V − I Rm) at full duty, with the pack at its 3.20 V cutoff (4S) and 4.0 A per cell (3P), the controller efficiency, Kv, I0 and Rm of the design |
| C_THRUST, C_POWER against J | 24 measured rows and 2 assumed rows, J 0.490 to 0.896 | measured | APC 12×8 [14]. Interpolated in shaft speed at the cruise airspeed, as the chain does. The two rows above J 0.789 extend the data to zero power |
| Propeller diameter, blades, gear ratio | 0.3048 m, 2, 1 | measured, assumed, assumed | The design. Two blades. Direct drive |
| Propeller and rotor inertia | 1.03 × 10⁻³ kg·m² | assumed | See note 3 below |
| Inertia added for the trim | 8.16 × 10⁻⁴ kg·m² | assumed | See note 3 below |

Some values are treated differently:

1. **Section data.** A design with an imported section polar gives a profile drag of model basis, as in the chain. A design with a whole-aircraft polar takes its drag from the polar and its CL(α) from the wing study's lifting line.
2. **Drag tables.** The drag is tabulated against the wing's CL at the cruise speed and includes the exact cruise CL as a breakpoint, so the chain's drag is reproduced at trim.
3. **Propeller tables and inertia.** The two assumed rows let JSBSim's trim test zero throttle without stopping the propeller. Trimmed flight stays inside the data. The propeller as a rod gives an inertia of 2.2 × 10⁻⁴ kg·m² [15]. The inertia used is the larger value that halves a propeller-speed error in each of JSBSim's 0.5 s trim steps at the cruise point. If the motor is many times stronger than the cruise needs, the inertia is raised further: otherwise one step at full throttle, which the trim tries, overshoots so far that the next one stops the propeller for good. In flight, the default design's propeller speed therefore follows the throttle about five times more slowly than a real propeller's would. The added inertia does not turn the aircraft. A spinning propeller makes a pitch rate yaw the aircraft and a yaw rate pitch it, in proportion to its inertia. Two functions take the added inertia's share off the airframe, so the gyroscopic moment that is left is the rod's.

## Sources

1. `aero_lab.solve()` and `aerostudio.endurance`, from Prandtl's lifting line. α = α_eff + CL/(π e AR), and CDi = CL²/(π e AR). See [the endurance guide](endurance.md).
2. `stability.py`, one vortex lattice of the wing and the assumed horizontal tail, with 32 × 8 panels per surface. The two lie in one plane, so the tail takes the wing's downwash midway between the trailing vortices and interpolates between those points. On a trailing vortex itself the lattice's downwash has no limit. See [static margin](static-margin.md).
3. D. P. Raymer, *Aircraft Design: A Conceptual Approach* (AIAA), table of tail volume coefficients.
4. JSBSim 1.3.3 `aircraft/c172p/c172p.xml`, the Cessna 172P: `htailarm` 15.7 ft, `chord` 4.9 ft, and the flight-control ranges.
5. Raymer, table of tail aspect and taper ratios. For most aircraft, horizontal tails are 3–5 and 0.3–0.6, and vertical tails 1.3–2.0 and 0.3–0.6.
6. Raymer, table of dihedral guidelines.
7. Raymer, control-surface sizing. Elevator and rudder chords are 25–50 % of the tail chord. Ailerons run from about 50 to 90 % of the span.
8. R. C. Nelson, *Flight Stability and Automatic Control*, 2nd ed. (McGraw-Hill, 1998), flap-effectiveness chart. τ is about 0.5 for a control surface of 25–30 % of the chord.
9. Nelson (1998), tail contributions to the stability derivatives and the short-period approximation.
10. Helmbold's lift slope for a thin unswept surface, `stability.helmbold_lift_slope()`, at the fin's geometric aspect ratio.
11. Strip theory of an untapered wing, as in B. Etkin and L. D. Reid, *Dynamics of Flight: Stability and Control*, 3rd ed. (Wiley, 1996): Clp = −CLα,w/6, Clβ = −CLα,w Γ/4, Clδa = CLα,w τ c (y2² − y1²)/(S b).
12. Raymer. The tail arm is about 60 % of the fuselage length for a front-engine aircraft.
13. J. Roskam, *Airplane Design Part V*, nondimensional radii of gyration of single-engine propeller aircraft, as tabulated in Raymer. Ixx = m (b R̄x/2)², Iyy = m (L R̄y/2)², Izz = m ((b + L)/2 · R̄z/2)².
14. J. B. Brandt, R. W. Deters, G. K. Ananda, O. D. Dantsker and M. S. Selig, *UIUC Propeller Database*, Vols 1–4, University of Illinois at Urbana-Champaign. The APC Thin Electric 12×8 sweeps at 3,026 and 6,024 rpm are bundled in `aerostudio/data/uiuc_apc/`.
15. APC Propellers' published weight for a 12×8 thin electric propeller, about 1 oz (28 g), treated as a uniform rod across the diameter: I = m D²/12.

No inertia, tail or control measurements of these designs exist. The least certain values are the tail arm (taken from the C172P ratio), τ, the radii of gyration, and the propeller inertia that JSBSim's trim needs.

## Limits

- **Not validated against flight.** The bundle reproduces the Electric endurance chain's cruise point. No flight data checks its dynamics.
- **Lateral-directional values and control power are model or assumed.** They come from the formulas and typical values above. The model has no fuselage, no propeller slipstream or P-factor, no adverse aileron yaw, and no Clr, Cnp, CYp or CYr. Lift, drag and pitch do not depend on sideslip.
- **The lift table is the wing's, at the cruise Reynolds number.** It is linear between data points and constant beyond its ends: JSBSim does not model stall. The drag tables are constant beyond the CL range that the chain covers. The pitching moment is linear in α about the CG, and moving the CG requires regenerating the bundle with another static margin.
- **Endurance stays with the Studio chain.** JSBSim's `electric_engine` gives the maximum shaft power times the throttle, whatever the speed. It draws no battery current and has no pack voltage, so the bundle cannot predict endurance or the motor and controller limits.
- **The air around a very light wing is left out.** The air that a wing moves as it accelerates up and down acts like extra mass. At the least mass that the generator accepts, it weighs 0.7 to 1.5 times as much as the aircraft, for aspect ratios of 5 to 20. Such an aircraft answers a gust or the elevator too quickly in JSBSim.
- **No ground handling.** The aircraft has no contact points, so it starts in the air. Ground reactions are not modelled.
- **One motor.** Designs with several motors are refused.
