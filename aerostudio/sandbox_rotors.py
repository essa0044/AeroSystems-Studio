"""The control laws for aircraft that hang from rotors: a helicopter and a small drone with four propellers.

Both answer to the same wishes. Leaning the aircraft flies it: nose down goes forwards and a bank goes sideways. The
law keeps the attitude that the pilot asks for, and with the holds on it finds that attitude itself.
"""

from dataclasses import replace
from math import atan, cos, hypot, pi, radians, sin, sqrt, tan

from .sandbox_model import FT_PER_M, KT_PER_M_S
from .sandbox_types import Law, Pilot

G = 9.80665
SKIDS_M = 1.95  # from the centre of gravity of the helicopter down to its skids
GLIDE_M_S = 33.0  # the speed at which it comes down slowest without its engine
FLARE_M = 35.0  # the height above the ground at which it then starts to slow down
READINGS = {  # each with the factor that turns it into SI units
    "altitude": ("position/h-sl-ft", 1 / FT_PER_M),
    "height": ("position/h-agl-ft", 1 / FT_PER_M),
    "climb": ("velocities/h-dot-fps", 1 / FT_PER_M),
    "north": ("velocities/v-north-fps", 1 / FT_PER_M),
    "east": ("velocities/v-east-fps", 1 / FT_PER_M),
    "u": ("velocities/u-aero-fps", 1 / FT_PER_M),  # through the air, along the axes of the aircraft
    "v": ("velocities/v-aero-fps", 1 / FT_PER_M),
    "w": ("velocities/w-aero-fps", 1 / FT_PER_M),
    "density": ("atmosphere/rho-slugs_ft3", 1 / 0.0023769),  # over that at sea level
    "pitch": ("attitude/theta-rad", 1.0),
    "bank": ("attitude/phi-rad", 1.0),
    "heading": ("attitude/psi-rad", 1.0),
    "p": ("velocities/p-rad_sec", 1.0),
    "q": ("velocities/q-rad_sec", 1.0),
    "r": ("velocities/r-rad_sec", 1.0),
}


def clip(value, least, most):
    return least if value < least else most if value > most else value


def lean(wish_deg, usual):
    """The angle that the pilot asks for. A stick in the middle asks for that of steady flight."""
    return radians(wish_deg) + usual * (1.0 - clip(abs(wish_deg) / 10.0, 0.0, 1.0))


class Rotorcraft(Law):
    """What the helicopter and the drone share: from the pilot's wishes to a pitch, a bank and a rate of turn."""

    PULL = (0.0, 0.0, -1.0)  # rotors pull up
    SETTLE_S = 60.0  # flown at most before the flight begins, so that it begins in steady flight
    FASTEST = BACKWARDS = 0.0  # m/s through the air
    SLOW = 0.0  # m/s, from where on turns are flown with a bank
    PUSH = 0.0  # m/s², how hard the speed hold speeds up and brakes
    NOSE_FOLLOWS = True  # turns into the flow of the air, as anything with a tail does

    def __init__(self, fdm, craft):
        super().__init__(fdm, craft)
        self.throttle = 0.5
        self.sum_pitch = self.sum_bank = 0.0  # what the speed hold has learnt, in radians

    def running(self):
        return tuple(number not in self.stopped for number in self._all())

    def restart(self):
        self.stopped.clear()

    def _place(self, setup):
        """Set the height and the speed of the start, in level flight to the north."""
        fdm = self.fdm
        fdm["forces/hold-down"] = 1.0  # height, speed and attitude wait while the rotors spin up
        for name, value in (
            ("ic/lat-geod-deg", 37.0),
            ("ic/long-gc-deg", -120.0),
            ("ic/terrain-elevation-ft", 0.0),
            ("ic/psi-true-deg", 0.0),
            ("ic/gamma-deg", 0.0),
            ("ic/h-sl-ft", setup.altitude_m * FT_PER_M),
            ("ic/vc-kts", setup.speed_m_s * KT_PER_M_S),
        ):
            fdm[name] = value
        fdm.run_ic()

    def _wait(self, seconds):
        for _ in range(round(seconds / self.fdm.get_delta_t())):
            self.fdm.run()

    def _settle(self, setup):
        """Let go and fly on until height and speed are steady."""
        fdm = self.fdm
        fdm["forces/hold-down"] = 0.0
        pilot = Pilot(
            hold_altitude_m=setup.altitude_m, hold_speed_m_s=setup.speed_m_s, hold_heading_deg=0.0
        )
        step, calm = fdm.get_delta_t(), 0.0
        for _ in range(round(self.SETTLE_S / step)):
            self.steer(pilot, step)
            fdm.run()
            flying = self._look()
            off = abs(flying["altitude"] - setup.altitude_m) + abs(self._missing(pilot, flying))
            calm = calm + step if off < 0.3 and abs(flying["climb"]) < 0.1 else 0.0
            if calm > 2.0:
                break

    def _look(self):
        fdm = self.fdm
        flying = {name: fdm[place] * factor for name, (place, factor) in READINGS.items()}
        cosine, sine = cos(flying["heading"]), sin(flying["heading"])
        flying["forwards"] = flying["north"] * cosine + flying["east"] * sine
        flying["sideways"] = flying["east"] * cosine - flying["north"] * sine
        # The same through the air, which are not the same with any wind.
        down = flying["v"] * sin(flying["bank"]) + flying["w"] * cos(flying["bank"])
        flying["ahead"] = flying["u"] * cos(flying["pitch"]) + down * sin(flying["pitch"])
        flying["across"] = flying["v"] * cos(flying["bank"]) - flying["w"] * sin(flying["bank"])
        flying["airspeed"] = hypot(flying["ahead"], flying["across"])
        return flying

    def missing(self, pilot, state):
        return self._missing(pilot, self._look())

    def _missing(self, pilot, flying):
        """The speed still to gain. A hover is over a place on the ground, and fast flight is in the air."""
        share = clip(pilot.hold_speed_m_s / 5.0, 0.0, 1.0)
        in_air = flying["ahead"] * sqrt(flying["density"])
        return pilot.hold_speed_m_s - share * in_air - (1 - share) * flying["forwards"]

    def _into_wind(self, flying):
        """The bank that keeps the aircraft over its place while the air moves past from the side."""
        return 0.0

    def _aim(self, pilot, flying, usual, dt_s, landing=False):
        """The pitch and the bank to aim for, in radians, and the rate of turn in rad/s.

        usual holds the pitch and the bank of steady flight at this speed.
        """
        airspeed, along = flying["airspeed"], flying["ahead"]
        # Slowly, the tail turns the nose wherever it should point. Faster, the aircraft banks into its turns.
        pace = min(airspeed, hypot(flying["north"], flying["east"]))
        fast = clip(pace / self.SLOW - 1.0, 0.0, 1.0)
        if landing or not (self.NOSE_FOLLOWS or pilot.hold_heading_deg is not None):
            fast = 0.0
        most = self.PUSH * (1.0 - 0.5 * clip(airspeed / self.FASTEST, 0.0, 1.0))
        if pilot.hold_speed_m_s is None:
            pitch = lean(pilot.pitch_deg, usual[0])
        else:
            missing = self._missing(pilot, flying)
            if abs(missing) < 4.0:
                self.sum_pitch = clip(self.sum_pitch - 0.05 * missing / G * dt_s, -0.3, 0.3)
            pitch = usual[0] + self.sum_pitch - atan(clip(0.5 * missing, -most, most) / G)
        # However the pilot leans on the stick, the speed stays within what the aircraft can take.
        pitch = clip(
            pitch,
            usual[0] - radians(3.0 * (self.FASTEST - along)),
            usual[0] + radians(3.0 * (self.BACKWARDS + along)),
        )
        drift = fast * flying["across"] + (1 - fast) * flying["sideways"]
        still = usual[1] + self._into_wind(flying) + self.sum_bank
        still -= atan(clip(0.5 * drift, -most, most) / G)
        learn, rate = fast < 0.5 and abs(drift) < 4.0, 0.0
        if pilot.hold_heading_deg is not None:
            error = (radians(pilot.hold_heading_deg) - flying["heading"] + pi) % (2 * pi) - pi
            sharp = G * tan(radians(25.0)) / max(airspeed, self.SLOW)
            quickest = fast * sharp + (1 - fast) * 0.6
            rate = clip(0.6 * error, -quickest, quickest)
            bank = fast * (usual[1] + atan(rate * airspeed / G)) + (1 - fast) * still
        elif pilot.bank_deg == 0.0 and pilot.hold_speed_m_s is not None:
            bank = fast * usual[1] + (1 - fast) * still
        else:
            bank, learn = lean(pilot.bank_deg, usual[1]), False
        if learn:
            self.sum_bank = clip(self.sum_bank - 0.05 * drift / G * dt_s, -0.3, 0.3)
        # In fast flight the bank sets the rate of the turn, and the nose follows the flow of the air.
        around = G * tan(clip(flying["bank"] - usual[1], -1.0, 1.0)) / max(airspeed, self.SLOW)
        follow = around + clip(drift / max(airspeed, self.SLOW), -0.6, 0.6)
        return pitch, bank, fast * follow + (1 - fast) * rate + 0.6 * pilot.rudder


class Helicopter(Rotorcraft):
    """Flies the Cobra. The throttle is the collective: how steeply all blades of the main rotor bite."""

    FASTEST, BACKWARDS, SLOW = 72.0, 15.0, 8.0
    PUSH = 2.6
    HOVER = (
        0.6  # of the travel of the collective: about what a hover needs, for a throttle at one half
    )
    AXES = {"elevator": "pitch", "aileron": "roll", "rudder": "yaw"}
    # What full travel of each control does, in rad/s² and, for the throttle, in m/s²
    ELEVATOR, AILERON, RUDDER, LIFT = -3.3, 7.2, -1.7, 20.0

    def __init__(self, fdm, craft):
        super().__init__(fdm, craft)
        self.base = dict.fromkeys(self.AXES, 0.0)  # the controls in steady flight
        self.sums = dict.fromkeys(self.AXES, 0.0)
        self.sum_throttle = self.throttle

    def begin(self, setup):
        fdm = self.fdm
        self._place(setup)
        fdm["ic/phi-rad"] = self._usual()[1]
        fdm["ic/alpha-rad"] = self._usual()[0]
        fdm.run_ic()
        fdm["fcs/adj/collective-profile"] = 0.0  # straight from the levers to the rotors
        fdm["fcs/adj/center-sensitivity"] = 1.0
        self.restart()
        self.sum_throttle = 0.5 * self._table("collective") / self.HOVER
        for throttle, seconds in ((0.0, 3.0), (self.sum_throttle, 1.0)):
            self._lift(throttle)
            for name, axis in self.AXES.items():
                fdm[f"fcs/{name}-cmd-norm"] = self._table(axis)
            self._wait(seconds)
        self._settle(setup)

    # The model brings a table of steady flight at any height and speed.
    def _table(self, axis):
        return self.fdm[f"fcs/automatic/{axis}-trim-cmd-norm"]

    def _usual(self):
        return [self.fdm[f"ap/afcs/automatic/{angle}-trim-rad"] for angle in ("theta", "phi")]

    def steer(self, pilot, dt_s):
        flying = self._look()
        landing = False
        if pilot.direct:
            self._lift(pilot.throttle)
            self._move("elevator", -pilot.stick_pitch)
            self._move("aileron", pilot.stick_roll)
            self._move("rudder", -pilot.rudder)
            return
        if self.stopped and (pilot.hold_altitude_m, pilot.hold_speed_m_s) != (None, None):
            landing = flying["height"] < FLARE_M
            pilot = self._glide(pilot, flying)
        elif pilot.hold_altitude_m is None:
            self._lift(pilot.throttle)
        else:
            # No more lift than the engine can turn the rotor for
            most = clip((self.fdm["propulsion/engine[0]/rotor-rpm"] - 280.0) / 20.0, 0.0, 1.0)
            climb = clip(0.5 * (pilot.hold_altitude_m - flying["altitude"]), -5.0, 6.0)
            missing = climb - flying["climb"]
            total = clip(self.sum_throttle + 0.6 * missing / self.LIFT * dt_s, 0.0, most)
            self._lift(min(total + 1.5 * missing / self.LIFT, most))
            self.sum_throttle = total
        pitch, bank, turn = self._aim(pilot, flying, self._usual(), dt_s, landing)
        # Low over the ground the tail must not touch it first.
        pitch = min(pitch, radians(3.0 * max(1.0, flying["height"] - SKIDS_M)))
        # From the attitude to rates of rotation, and from those to the controls.
        up = clip(2.0 * (pitch - flying["pitch"]), -0.6, 0.6)
        over = clip(3.0 * (bank - flying["bank"]), -0.8, 0.8)
        tilt = flying["bank"]
        nose = up * cos(tilt) + turn * sin(tilt)
        for name, wanted, rate, effect, damping, gain, sum_gain in (
            ("aileron", over, flying["p"], self.AILERON, 12.6, 4.0, 2.0),
            ("elevator", nose, flying["q"], self.ELEVATOR, 2.3, 5.0, 4.0),
            ("rudder", turn * cos(tilt), flying["r"], self.RUDDER, 0.5, 3.0, 2.0),
        ):
            missing = wanted - rate
            self.sums[name] = clip(self.sums[name] + sum_gain * missing / effect * dt_s, -0.7, 0.7)
            self.base[name] = self._table(self.AXES[name]) + self.sums[name]
            self._move(name, (damping * wanted + gain * missing) / effect)

    def _glide(self, pilot, flying):
        """Come down without the engine, as the air that flows up through the rotor keeps it turning.

        High up, the collective looks after the speed of the rotor. Near the ground the nose comes up, and the speed
        that is left in the aircraft and in the rotor goes into a soft landing.
        """
        above = flying["height"] - SKIDS_M
        if flying["height"] > FLARE_M:
            speed = GLIDE_M_S
            self._lift(0.008 * (self.fdm["propulsion/engine[0]/rotor-rpm"] - 310.0))
        else:
            speed = 4.0
            missing = -max(0.8, 0.3 * above) - flying["climb"]
            self._lift(0.29 + 2.5 * missing / self.LIFT)
        return replace(pilot, hold_speed_m_s=speed)

    def _lift(self, throttle):
        self.throttle = self.sum_throttle = clip(throttle, 0.0, 1.0)
        low, high = min(1.0, 2.0 * self.throttle), max(0.0, 2.0 * self.throttle - 1.0)
        self.fdm["fcs/collective-cmd-norm"] = self.HOVER * low + (1.0 - self.HOVER) * high

    def _move(self, name, share):
        self.fdm[f"fcs/{name}-cmd-norm"] = clip(self.base[name] + share, -1.0, 1.0)

    def stick(self):
        pitch, roll, yaw = (self.fdm[f"fcs/{name}-cmd-norm"] for name in self.AXES)
        return -pitch, roll, -yaw

    def fail(self, number):
        """Take the engine off the rotor, which can go on turning without it."""
        self.stopped.add(number)
        self.fdm["fcs/rpm-governor-active-norm"] = 0.0
        self.fdm["propulsion/engine[0]/clutch-ctrl-norm"] = 0.0

    def restart(self):
        super().restart()
        self.fdm["fcs/rpm-governor-active-norm"] = 1.0
        self.fdm["propulsion/engine[0]/clutch-ctrl-norm"] = 1.0


class Multirotor(Rotorcraft):
    """Flies the drone. The throttle is the lift of the four motors together: one half carries the weight."""

    FASTEST, BACKWARDS, SLOW = 25.0, 25.0, 4.0
    PUSH = 3.5
    NOSE_FOLLOWS = False
    HOVER = 0.41  # of full power, near sea level
    DRAG = 0.0161 * 1.225 / 2 / 13.73  # over the weight, at 1 m/s
    MOTORS = {  # where each one sits, and whether more of it rolls right, pitches up and yaws right
        "FR": (-1, 1, 1),
        "AL": (1, -1, 1),
        "FL": (1, 1, -1),
        "AR": (-1, -1, -1),
    }
    MOST = 0.08  # of full power, for a turn about one axis

    def __init__(self, fdm, craft):
        super().__init__(fdm, craft)
        self.sum_lift = 1.0  # over the weight
        self.turns = [
            0.0,
            0.0,
            0.0,
        ]  # what the motors do to roll, pitch and yaw, each of full power

    def begin(self, setup):
        fdm = self.fdm
        fdm["fcs/ScasEngage"] = 0.0  # the stabiliser of the model would work against this one
        self._place(setup)
        fdm["ic/alpha-rad"] = self._usual(self._look())[0]
        fdm.run_ic()
        self._turn(self.HOVER)
        self._wait(1.0)
        self._settle(setup)

    def _usual(self, flying):
        """The lean at which the rotors pull against the drag."""
        return [-self._against(flying, "ahead"), 0.0]

    def _into_wind(self, flying):
        return self._against(flying, "across")

    def _against(self, flying, way):
        return atan(self.DRAG * flying["density"] * flying["airspeed"] * flying[way])

    def steer(self, pilot, dt_s):
        flying = self._look()
        if pilot.direct:
            # Nobody can fly four motors by hand. The stick asks for a rate of rotation, and nothing levels the drone.
            over, up, turn = 2.0 * pilot.stick_roll, 2.0 * pilot.stick_pitch, 2.0 * pilot.rudder
        else:
            pitch, bank, turn = self._aim(pilot, flying, self._usual(flying), dt_s)
            up = clip(3.0 * (pitch - flying["pitch"]), -2.0, 2.0)
            over = clip(3.0 * (bank - flying["bank"]), -2.0, 2.0)
        if pilot.hold_altitude_m is None or pilot.direct:
            lift = self.sum_lift = 2.0 * pilot.throttle
        else:
            climb = clip(0.8 * (pilot.hold_altitude_m - flying["altitude"]), -3.0, 4.0)
            missing = climb - flying["climb"]
            self.sum_lift = clip(self.sum_lift + missing / G * dt_s, 0.3, 2.0)
            lift = self.sum_lift + 2.5 * missing / G
        self.throttle = clip(lift / 2.0, 0.0, 1.0)
        # The rotors of a leaning drone must pull harder for the same lift, and so must they in thin air.
        upright = clip(cos(flying["pitch"]) * cos(flying["bank"]), 0.5, 1.0)
        pull = clip(2.0 * self.throttle / upright, 0.1, 3.0) / flying["density"]
        self.turns = [
            clip(gain * (wanted - flying[rate]), -self.MOST, self.MOST)
            for gain, wanted, rate in ((0.016, over, "p"), (0.016, up, "q"), (0.06, turn, "r"))
        ]
        self._turn(self.HOVER * sqrt(pull))

    def _turn(self, power):
        """Share the power out so that the four motors together turn the drone."""
        for number, (name, sides) in enumerate(self.MOTORS.items()):
            share = power + sum(side * turn for side, turn in zip(sides, self.turns))
            share = 0.0 if number in self.stopped else clip(share, 0.0, 1.0)
            self.fdm[f"fcs/cmd{name}_ext_nd"] = share

    def stick(self):
        roll, pitch, yaw = (turn / self.MOST for turn in self.turns)
        return pitch, roll, yaw

    def fail(self, number):
        self.stopped.add(number)
