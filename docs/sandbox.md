# Sandbox

Pick an aircraft, fly it, change it, and see what happens. There are 43 to choose from, including a small drone, a weather balloon and a jumbo jet, and you can build your own. Everything runs on your computer, without the internet.

## Start in one minute

1. On **Home**, select **Open the Sandbox**. You are behind a Cessna 172P that is already flying, 1,000 m up at 180 km/h.
2. Press the green button, **Cut the power**, and watch. About a minute later, or at once if you select **Skip to the result**, Studio says: "It glides 8.5 times as far as it comes down, and sinks at 6.0 m/s. From here that is 5.8 km."
3. Choose the **Airbus A320** in the list at the top and press the button again. It glides 14 times as far as it comes down.

Nothing can break. **Start again** gives you a new flight at any time.

## The four steps

**Try** has buttons that make something happen: the engines stop, a gust hits, the wing stalls. Watch, then read the sentence below the picture. The buttons fit the aircraft: a glider has no engines to cut, but it can look for rising air, and a drone can lose a propeller.

**Fly** puts you at the controls, with an autopilot at your side. The **Weather balloon** has no steering. It rises from rest, with a display of height, climb, ground speed and distance north and east of release. Negative distances mean south or west. Use **Change** to add load, adjust the wind or choose a release height.

**Change** has sliders for the aircraft and the weather. They work while it flies.

**Compare** sends two aircraft through the same experiment and shows both in one chart and one table. After a change, compare it with the same aircraft as it was built.

The lists below the picture let you watch from behind, from the side or from the cockpit, make time pass up to ten times faster, and switch from km/h and metres to knots and feet.

## Keys

Click the picture first.

| Key | Aircraft and airships | Gliders | Helicopters and drones |
| --- | --- | --- | --- |
| Left, right | Turn | Turn | Turn |
| Up, down | Climb, sink | Nose up, nose down | Fly forwards, backwards |
| W, S | More power, less power | Nothing | Climb, sink |
| A, D | Rudder left, right | Rudder left, right | Swing the nose left, right |
| Space | Pause, fly on | Pause, fly on | Pause, fly on |

Let go of the arrow keys and the aircraft steadies itself. The power stays where you put it.

In **Fly**, the autopilot looks after the height, the speed and the heading. Untick one of them, and in its place you get the slider for the nose, the power or the bank. **Fly without help** switches the autopilot off, and the stick moves the control surfaces directly. That is much harder.

With help on, the autopilot lowers the nose if the angle of attack exceeds 30°. It resumes normal control at 12°. These are Studio's recovery settings. Each model can stall at a different angle. **Fly without help** leaves recovery to you.

On airliners, the autopilot delays flap extension at high speed. **Flaps** shows the requested setting and how far to slow down. The flaps start to extend below the lowest starting speed in **Change** and can extend fully at 80 % of that speed. You can always retract them. Return the slider to zero to cancel a request. **Fly without help** applies the request directly.

This rule is a teaching assumption. It gives no real aircraft speed limits. Even below the indicated speed, some models can gain height or lose speed unexpectedly. Try slowing the Fokker 100 with and without flaps to see how much of the climb comes from slowing down alone.

The runway starts 400 m north of your starting point and extends 3 km straight ahead. The Boeing 314 and Short S.23 fly over water instead. These are visual references. Studio ends the flight on first contact anywhere and reports how hard it was. It does not simulate floating or rolling to a stop.

## What the sliders change

A slider changes one thing and leaves the rest alone. A real designer could not do that: a larger wing is heavier and needs a larger tail. Most changes come in over a few seconds, while the aircraft flies.

| Slider | What it does in the flight model |
| --- | --- |
| **Load** | Adds weight at the centre of gravity, so the balance stays the same. |
| **Wing area** | Multiplies every force of the air on the aircraft: lift and drag, and also the hold that the tail and the controls have. The weight stays the same. |
| **Power** | Multiplies the thrust. The engines burn no more fuel for it. |
| **Drag** | Multiplies the force that holds the aircraft back. |
| **Balance** | Acts as if the centre of gravity moved forward or aft, in percent of the wing's depth. The further aft, the less the aircraft steadies itself. |
| **Wind**, **Wind from** | Moves all the air. The direction is where the wind comes from. How far an aircraft drifts depends on its controls. |
| **Turbulence** | Shakes the air: light, moderate or severe, after the American standard MIL-F-8785C. |

A glider has no **Power**, and a helicopter has no **Wing area** or **Balance**.

The same start gives the same flight, turbulence included. So when two flights in **Compare** differ, your change did it, and not chance.

## What to trust

The Sandbox shows what happens and why. It does not tell you what a real aircraft would do to the last digit.

- JSBSim, an open-source flight simulator, works out the flight. The aircraft come with it. People made them from public data, some with a program that estimates a flight model from the main dimensions. Many contain guesses, and the files say so.
- Nobody has checked them against flight tests here. Some are plainly off: the empty 747 is about 30 % too heavy, and the Space Shuttle never stalls. Where a model's answer would be nonsense, the button is missing.
- In **Try**, open **Sources and method** to read who made the aircraft and what its model leaves out.
- The autopilot and the experiments are Studio's own. What they say is the model's answer, not a verdict on the real aircraft.
- The land is flat and invented, and the wind is the same everywhere.
- Far from normal flight a model can give up. Studio then says so and ends the flight.

Trust the direction more than the figure: twice the drag, half the glide. Never use the Sandbox to plan a real flight.

### Known limits at the default settings

These are simulated results from Studio 0.5.0 development with JSBSim 1.3.3 on Windows. The figures below help you recognise a questionable result. None is a measured aircraft rating.

| Try | What happened in the model | How to interpret it |
|---|---|---|
| Climb | The Cessna 172P climbed at 6.8 m/s from 1,000 m. The 747 and MD-11 climbed at 21.4 and 24.0 m/s from 8,000 m. | The rates look high. Compare changes on one model and check real climb performance separately. |
| Open the throttle | The A-4 passed Mach 1 in level flight. The Fokker Dr.I reached 202 km/h. | Treat these top speeds as unreliable. |
| Let go of the stick | The Cessna 182 ended in a 44° bank, descending at 15.4 m/s. The F-4N ended in a steep climb. | The way the controls are released can affect the response. This exercise cannot establish the real aircraft's stability. |

In a [separate Cessna 172P check](model-evidence.md#cessna-172p-climb-check) at 2,400 lb near 2,000 ft, the model climbed about 34% faster than the handbook figure. The default flight starts lighter and faster, so this difference cannot be applied as a correction to the default climb.

Start a fresh flight for each comparison. In a storm, the time taken to settle and the gusts can differ between platforms even with the same seed. To isolate a crosswind, set turbulence to zero first.

## Build your own

1. Select **Build your own…** and choose a design to start from, such as a model glider or an airliner.
2. Change its span, wing area, mass or engines. **Sweep** sets how far the wing leans back, measured a quarter of the way from its leading edge. A line says at once how slowly it can fly, how far it glides and how well it climbs. A warning says what will go wrong.
3. Give it a name and select **Fly it**, with or without a warning. It stays in the list under **Your own**.
4. To change it or to delete it, choose it in the list and select **Build your own…** again.

Studio works out the rest, such as the length of the body, from what is usual for that kind of aircraft. The result is an estimate from textbook formulas, not a wind-tunnel test.

## Compare the trainers

1. Choose **Cessna 172P Skyhawk** and open **Compare**.
2. Under **Compare with**, choose **Piper J-3 Cub**. Under **Both do this**, select **Trainer throttle step**. Press **Compare**.
3. Switch the chart between **Throttle** and **Height from the start**. After 5 seconds both throttle commands drop by 15 percentage points. At 40 seconds the Cessna has lost about 82 m and the Cub about 37 m.

This repeats [Trainer flight's comparison](trainer-flight.md#compare-the-throttle-step). Both aircraft start at 3,000 ft in calm air with their standard loads, at 95 and 65 knots respectively. The controls stay at trim apart from the throttle step. For a second comparison, choose **Trainer crosswind** and press **Compare**. Both keep all controls at trim. A wind from the west builds from calm to 10 knots between 5 and 10 seconds. On the **Bank** chart the Cessna reaches about 1.0° and the Cub 0.2°. By 40 seconds they have moved about 58 m and 17 m east respectively.

Both comparisons use fixed settings. Your settings in **Change** stay in place for the live flight. Use **Trainer flight** to choose a different wind strength or try the Cessna's wings-level controller.

## Save a flight

In **Fly**, open **Save this flight** and select **Save as CSV…**. A spreadsheet can open the file. It has a row for every tenth of a second, in metres, seconds, kilograms and newtons. A flight longer than half an hour keeps every second row. The same button in **Compare** saves both flights in one file. Changing the aircraft, experiment or setup clears the old results. Press **Compare** to run again. Changing just the chart keeps the results.

Comparison CSVs keep the original flight columns first. Each row also identifies the experiment and aircraft and records that run's starting altitude, calibrated airspeed, load, balance, wing, thrust and drag factors. Wind columns give the target speed in m/s, direction from true north in degrees, initial turbulence fraction and any ramp times in seconds. A blank direction means calm air. A blank ramp means no scheduled wind ramp. The trainer cases record their fixed settings even when **Change** shows different values. The crosswind target is 10 kt (5.14 m/s) from 270°, reached over seconds 5–10.

For **Build your own…**, `design_json` preserves the original design even if you later change it under the same name. The field is empty for fleet aircraft. The CSV also records the Studio and JSBSim versions. The Windows package adds its build number and commit when its **Build information.txt** is available and matches the Studio version. Those two fields stay blank when running from source.

## Three lessons

For teachers. Let students write down a guess before each comparison. The figures are Studio's own, with km/h and m chosen below the picture. Select **Undo all changes** before you start a new lesson.

### Why does a steep turn feel heavy?

1. Choose the **Cessna 172P Skyhawk**. In **Compare**, choose the **Boeing 747-400** and **Turn steeply**. Select **Compare**.
2. Read the load and the size of the circle.

Both wings carry 2.0 times the weight. But the Cessna's circle is 315 m across and takes 19 s, and the 747's is 5.6 km across and takes 81 s. The load depends only on the bank: at 60° it is twice the weight for every aircraft. The circle depends on the speed.

### How slowly can it fly?

1. Choose the **Cessna 172P Skyhawk**. In **Change**, set **Wing area** to 200 %.
2. In **Compare**, choose **The same as built** and **Stall it**. Select **Compare**.
3. Undo the change, set **Load** to 200 kg and compare again.

As built, the Cessna's wing gives up at 88 km/h. With twice the wing it is 61 km/h, and with the load 97 km/h. The nose is 15° up each time: a wing stalls at an angle, not at a speed. Lift grows with the wing's area and with the square of the speed, so twice the area divides the speed by 1.4, the root of two.

### How far does it glide?

1. Choose the **Cessna 172P Skyhawk**. In **Change**, set **Drag** to 200 %.
2. In **Compare**, choose **The same as built** and **Cut the power**. Select **Compare**.
3. Undo the change and compare with the **Airbus A320**.

As built, the Cessna glides 8.5 times as far as it comes down. With twice the drag it is 4.2 times. The airliner, about 75 times as heavy, manages 14 times. What counts is how much lift the wing gives for each bit of drag, not how light the aircraft is.

To go on: compare the Cessna with **The same as built** in **Let go of the stick**, and move **Balance** aft in steps. At 20 % it still comes back to steady flight by itself. Beyond that its height swings more and more, and at 30 % Studio finds no steady flight to start from.

### How far does the wind carry it?

1. Choose the **Weather balloon**. In **Change**, set a wind speed and direction, then open **Compare** and choose **Drift** with **The same as built**. Select **Compare**.
2. Read the north and east displacement from the start after 60 seconds, and the change in height. Repeat with the wind from another direction.
3. Try the same experiment with the **Cessna 172R Skyhawk** or **Mini SGS model glider**. The winged aircraft use their usual flight holds while the balloon drifts freely. Their ground displacement also includes their motion through the air.

Try 18 km/h (5 m/s) from 270° true, the west. At the usual release height the balloon travels about 287 m east in the first minute. It starts at rest and the wind builds after release. **The same as built** shows the calm flight. The **East** and **North** charts show displacement from the start in metres or feet.

## The aircraft

What each aircraft is, and what is worth trying with it.

### Light aircraft

- **Cessna 172P Skyhawk.** The best-known trainer. Raise the nose until it stalls, then lower it to recover.
- **Cessna 172R Skyhawk.** A later Skyhawk. Compare its climb and stall with the 172P at the same height.
- **Piper J-3 Cub.** A light two-seater from the 1930s. Let the wind blow and see how far it drifts.
- **Cessna 182 Skylane.** The stronger brother of the 172. Add a heavy load and see what 230 hp can still do.
- **Piper Cherokee 180.** A four-seater with a low wing. Cut the engine and compare its glide with a Cessna's.
- **Cessna 310.** A light twin. Cut one engine and see how much rudder it takes to fly straight.
- **Pilatus PC-7.** A trainer with a turboprop engine. Turn it steeply and watch the load on the pilot.
- **Beechcraft T-6A Texan II.** A fast trainer. Point the nose up and see how long it can keep climbing.

### Gliders

- **Mini SGS model glider.** An eight-foot model sailplane. Try a gentle crosswind and watch how far it drifts.
- **Schweizer SGS 1-36 Sprite.** A single-seat glider. Try different speeds and find the one that loses least height.
- **Schweizer SGS 2-33.** A two-seat training glider. Open the airbrakes and see how much sooner it comes down.
- **Schweizer SGS 1-26.** A small glider from the 1950s. Give it load for a pilot and see what the weight changes.

### Airliners

- **Airbus A320.** A short-haul airliner. Move the balance far back and see how the nose behaves.
- **Boeing 737-300.** A short-haul airliner. Cut one engine and see what it takes to keep flying straight.
- **Boeing 747-400.** The jumbo jet. Cut one of its four engines and see how calmly it flies on.
- **Concorde.** The supersonic airliner. Open the throttle: after two minutes it passes Mach 1.
- **Boeing 787-8 Dreamliner.** A long-haul airliner. Add drag and see how much more thrust the same speed costs.
- **McDonnell Douglas MD-11.** Three engines, one of them in the tail. Cut one and see what the other two can still do.
- **Fokker 100.** A 100-seat jet with engines at the tail. Open the speed brake and come down fast.
- **Bombardier Global 5000.** A business jet for very long flights. Cut both engines and see how far it glides.

### Transports and flying boats

- **de Havilland Twin Otter.** A bush plane for short airfields. Lower the flaps and see how slowly it can fly.
- **Boeing 314 Clipper.** A flying boat that crossed oceans in 1939. Cut one of its four engines and fly on.
- **Short Empire flying boat.** A flying boat of the 1930s. Compare it with the Boeing Clipper, twice as heavy.
- **North American OV-10 Bronco.** A twin with two tail booms. Cut one engine and see what it takes to fly straight.

### Fast jets

- **F-16A Fighting Falcon.** A jet that answers at once. Turn it steeply and watch the load on the pilot grow.
- **F-15 Eagle.** Two strong engines. Open the throttle, raise the nose and see how steeply it can climb.
- **F-4N Phantom II.** A heavy jet with two engines. Lower gear and flaps and see how much thrust it needs.
- **F-104C Starfighter.** A long body on a tiny wing. Give it a bigger wing and see how slowly it can then fly.
- **T-38 Talon.** A slim trainer that can pass Mach 1. Slow it down and see why short wings need speed.
- **A-4 Skyhawk.** A small jet with a delta wing. Give it a heavy load and see how its turns suffer.
- **T-37 Tweet.** A gentle trainer with two seats side by side. A good first jet to stall and recover.
- **F-80C Shooting Star.** A jet from the 1940s with a slow engine. Open the throttle at once and wait for the push.

### Helicopters and drones

- **Bell AH-1S Cobra.** A helicopter with two blades. Hover, then lean it forward and feel it pick up speed.
- **F450 quadcopter.** A small drone with four propellers. Let the wind blow and see how it leans to stay put.

### Airships

- **Zeppelin NT.** A modern airship. Let the wind blow and see how strongly it pushes such a big hull.
- **SS Zero airship (1916).** A small airship from 1916. Give it more load and see whether the gas can still lift it.

### Balloons

- **Weather balloon.** A free balloon carrying a weather sensor. Try a gust or rising air and watch how its height changes.

### Historic aircraft

- **Sopwith Camel.** A biplane from 1917 with a heavy spinning engine. Turn left, then right, and compare.
- **Fokker Dr.I triplane.** Three short wings from 1917. Turn it steeply and see how quickly it loses speed.
- **North American L-17 Navion.** A four-seater from the 1940s. Lower the gear and see how much more power it then needs.

### Research and space

- **Space Shuttle orbiter.** It came home from space as a glider of 100 tonnes. See how steeply it comes down.
- **North American X-15.** A rocket plane whose fuel is spent. Steer the steep glide home and compare with a glider.
- **Martin Marietta X-24B.** Its flat body does the work of a wing. Cut the drag and see how much further it glides.
