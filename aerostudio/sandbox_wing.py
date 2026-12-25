"""The control law for everything with a wing, from a model glider to an airliner.

The Sandbox flies three dozen very different ones, and those that people build, so nothing here is tuned to one of
them. At the start of a flight the law moves the elevator, the ailerons and the rudder for a moment and measures how
fast the aircraft answers. From that it works out how far to move them. The answer grows with dynamic pressure, so the
law scales it as the speed changes.

Around that sits what an autopilot does: height by pitch, speed by throttle and heading by bank. With the throttle
fully open and the speed still falling, or without any engine, the nose looks after the speed and the height has to
give way.
"""

from math import asin, atan, cos, degrees, radians, sin, sqrt

from .sandbox_model import FT_PER_M, KT_PER_M_S
from .sandbox_types import N_PER_LBF, Law, Pilot

G = 9.80665
TEST_S = 0.25  # how long each control is held over to measure its effect
TEST_MOVE = 0.1  # of its full travel
SETTLE_S = 45.0  # flown before the flight begins, so that it begins in steady flight
CLIMB_AT_MOST = 0.12  # of the airspeed, for the height hold
BANK_AT_MOST = 25.0  # degrees, for the heading hold
# Sandbox control thresholds, not aircraft stall angles. Well beyond the range of the
# linear pitch estimate, unload the wing until the flow is near its usual direction.
DEEP_STALL = radians(30)
RECOVERED = radians(12)
# The fleet gives a clean starting range but no flap limits. Use its slow end
# as the threshold for first extension, then allow full travel 20% slower.
# This is a Sandbox teaching rule, not a manufacturer's speed schedule.
FLAP_SLOWDOWN = 0.2


def clip(value, least, most):
    return least if value < least else most if value > most else value


def flap_speed_m_s(craft, share):
    """Calibrated speed at which the airliner autopilot allows the requested extension."""
    return craft.speed_m_s[0] * (1 - FLAP_SLOWDOWN * share)


def flap_command(craft, direct, requested, current, airspeed_m_s):
    """Wait for lower airspeed to extend further. The pilot can always retract."""
    if direct or craft.kind != "Airliners" or requested <= current:
        return requested
    allowed = (1 - airspeed_m_s / craft.speed_m_s[0]) / FLAP_SLOWDOWN
    return min(requested, max(current, allowed))


class Wing(Law):
    def __init__(self, fdm, craft):
        super().__init__(fdm, craft)
        self.engines = craft.engines  # none for the X-15 and its like, which come home without them
        self.throttles = [f"fcs/throttle-cmd-norm[{n}]" for n in self._all()]
        own = {name for name, _ in craft.settings}
        self.mixtures = {f"fcs/mixture-cmd-norm[{n}]" for n in self._all()} - own
        # A big aircraft turns slowly. This is the pace at which the law asks it to, in rad/s.
        span = fdm["metrics/bw-ft"] / FT_PER_M
        self.pace = clip(6.5 / sqrt(max(span, 1.0)), 0.8, 3.0)
        self.effect = {"elevator": 0.0, "aileron": 0.0, "rudder": 0.0}  # rad/s² for full travel
        self.pressure = 1.0  # the dynamic pressure at which that was measured
        self.base = dict.fromkeys(self.effect, 0.0)  # where the controls were in trim
        self.sums = dict.fromkeys(self.effect, 0.0)
        self.stiffness = 0.0  # rad/s² for each radian of angle of attack; stable is negative
        self.damping = 0.0  # rad/s² for each rad/s of pitching
        self.roll_damping = 0.0  # the same for rolling
        self.alpha = 0.0  # the angle of attack at which that was measured
        self.sum_throttle = 0.0
        self.since_lean = 0.0  # seconds
        self.push_g = 0.1  # the acceleration that full throttle gives, over g
        self.excess = 0.0  # smoothed climb angle that the thrust to spare would give
        self.last_speed = None
        self.recovering = False

    # Start
    def begin(self, setup):
        fdm = self.fdm
        for name, value in (
            ("ic/lat-geod-deg", 37.0),
            ("ic/long-gc-deg", -120.0),
            ("ic/terrain-elevation-ft", 0.0),
            ("ic/psi-true-deg", 0.0),
            ("ic/gamma-deg", 0.0 if self.engines else -3.0),
            ("ic/h-sl-ft", setup.altitude_m * FT_PER_M),
            ("ic/vc-kts", setup.speed_m_s * KT_PER_M_S),
        ):
            fdm[name] = value
        if self.craft.gear:
            fdm["gear/gear-cmd-norm"] = 0.0
            fdm["gear/gear-pos-norm"] = 0.0
        self.lift_off()
        for number in self._all():
            fdm[f"fcs/advance-cmd-norm[{number}]"] = 1.0
        for name, value in self.craft.settings:
            fdm[name] = value
        self.throttle = self.sum_throttle = 0.6 if self.engines else 0.0
        for name in self.throttles:
            fdm[name] = self.throttle
        self.lean()
        fdm.run()  # so that the engines start with these commands
        for number in self._all():
            fdm.get_propulsion().get_engine(number).init_running()
        self.measure()
        pilot = Pilot(
            hold_altitude_m=setup.altitude_m if self.engines else None,
            hold_speed_m_s=setup.speed_m_s,
            hold_heading_deg=0.0,
        )
        step = fdm.get_delta_t()
        for _ in range(round(SETTLE_S / step)):
            self.steer(pilot, step)
            fdm.run()
            # Without engines it sinks all the while, and would settle in denser air than it starts in.
            if not self.engines:
                fdm["position/h-sl-ft"] = setup.altitude_m * FT_PER_M

    def lift_off(self):
        """Find the angle of attack at which the wing carries the weight, so that the flight starts without a drop."""
        fdm = self.fdm
        least, most = -5.0, 14.0
        for _ in range(12):
            fdm["ic/alpha-deg"] = (least + most) / 2
            fdm.run_ic()
            if fdm["forces/fwz-aero-lbs"] < fdm["inertia/weight-lbs"]:
                least = fdm["ic/alpha-deg"]
            else:
                most = fdm["ic/alpha-deg"]
        self.alpha = fdm["aero/alpha-rad"]
        self.stiffness = self._slope("ic/alpha-deg", degrees(self.alpha), 1.5) / radians(1.0)
        self.damping = self._slope("ic/q-rad_sec", 0.0, 0.05)
        self.roll_damping = self._slope("ic/p-rad_sec", 0.0, 0.05, "l", "ixx")

    def _slope(self, name, middle, step, moment="m", inertia="iyy"):
        """How a moment, over the inertia, changes with one of the conditions at the start."""
        fdm = self.fdm
        moments = []
        for value in (middle - step, middle + step, middle):
            fdm[name] = value
            fdm.run_ic()
            moments.append(
                fdm[f"moments/{moment}-aero-lbsft"] / fdm[f"inertia/{inertia}-slugs_ft2"]
            )
        return (moments[1] - moments[0]) / (2 * step)

    def lean(self):
        """Set the mixture of piston engines for the air pressure, as a pilot leans it with height."""
        ratio = self.fdm["atmosphere/P-psf"] / 2116.2
        for name in self.mixtures:
            self.fdm[name] = clip(1.15 * ratio, 0.2, 1.0)  # where JSBSim's engines give most power

    def measure(self):
        """Move each control one way and then the other, and see how the aircraft starts to turn."""
        fdm = self.fdm
        steps = max(1, round(TEST_S / fdm.get_delta_t()))
        for name, rate in (
            ("elevator", "velocities/q-rad_sec"),
            ("aileron", "velocities/p-rad_sec"),
            ("rudder", "velocities/r-rad_sec"),
        ):
            command = f"fcs/{name}-cmd-norm"
            rates, alphas, means = [fdm[rate]], [], []
            for sign in (1, -1):
                fdm[command] = self.base[name] + sign * TEST_MOVE
                alpha = mean = 0.0
                for _ in range(steps):
                    fdm.run()
                    alpha += fdm["aero/alpha-rad"] / steps
                    mean += fdm[rate] / steps
                rates.append(fdm[rate])
                alphas.append(alpha)
                means.append(mean)
            fdm[command] = self.base[name]
            gained = (2 * rates[1] - rates[0] - rates[2]) / TEST_S
            if name == "elevator":  # what the aircraft's own stability has already taken back
                gained -= self.stiffness * (alphas[0] - alphas[1])
                gained -= self.damping * (means[0] - means[1])
            if name == "aileron":  # what the air on the wings has already braked
                gained -= self.roll_damping * (means[0] - means[1])
            self.effect[name] = gained / (2 * TEST_MOVE)
        self.pressure = max(1.0, fdm["aero/qbar-psf"])

    # Flight
    def steer(self, pilot, dt_s):
        fdm = self.fdm
        flying = {n: fdm[p] for n, p in READINGS.items()}
        speed = max(1.0, flying["speed"] / FT_PER_M)
        pitch, bank = flying["pitch"], flying["bank"]
        self._throttle(pilot, flying, speed, dt_s)
        self.since_lean += dt_s
        if self.since_lean >= 1.0:
            self.since_lean = 0.0
            self.lean()
        flaps = flap_command(
            self.craft,
            pilot.direct,
            pilot.flaps,
            fdm["fcs/flap-pos-norm"],
            flying["airspeed"] / KT_PER_M_S,
        )
        for name, value in (
            ("fcs/flap-cmd-norm", flaps),
            ("gear/gear-cmd-norm", float(pilot.gear_down)),
            ("fcs/speedbrake-cmd-norm", pilot.speedbrake),
            ("fcs/spoiler-cmd-norm", pilot.speedbrake),
        ):
            fdm[name] = value
        if pilot.direct:
            self.recovering = False
            self._move("elevator", self._toward("elevator", pilot.stick_pitch))
            self._move("aileron", self._toward("aileron", pilot.stick_roll))
            self._move("rudder", self._toward("rudder", pilot.rudder))
            return
        room = clip(self.pressure / max(1.0, flying["pressure"]), 0.2, 5.0)
        pace = self.pace
        slope, lean = cos(pitch), cos(clip(bank, -1.2, 1.2))
        # Each control follows a wished rate of rotation. The wishes come from the attitude, height or heading.
        self.recovering = flying["alpha"] > (RECOVERED if self.recovering else DEEP_STALL)
        if self.recovering:
            # The sinking flight path would otherwise call for still more lift. Bring
            # the nose down first, without carrying the old pull into the recovery.
            self.sums["elevator"] = 0.0
            wish = -0.2 * pace
        elif self._on_pitch(pilot):
            tilting = clip(
                0.6 * pace * (radians(pilot.pitch_deg) - pitch), -0.12 * pace, 0.12 * pace
            )
            wish = (tilting + flying["r"] * sin(bank)) / lean
        else:
            lift = self._lift_wish(pilot, flying, speed)  # in weights
            wish = G / speed * (lift - slope * cos(bank))
        # A stable aircraft pulls back to the angle of attack that it is trimmed for and resists being turned. This
        # much elevator makes up for both, and the rest of the loop only looks after what is left.
        steady = 0.0
        if not self.recovering and abs(self.effect["elevator"]) > 0.02:
            off = clip(flying["alpha"] - self.alpha, -0.35, 0.35)
            steady = -(self.stiffness * off + self.damping * wish) / self.effect["elevator"]
        gain = min(2.6 * pace, 5.0)
        self._follow("elevator", wish - flying["q"], gain, 0.35 * gain**2, room, dt_s, steady)
        error = radians(self._bank_wish(pilot, flying, speed)) - bank
        wish = clip(0.6 * pace * error, -0.3 * pace, 0.3 * pace)
        steady = 0.0
        if abs(self.effect["aileron"]) > 0.02:
            steady = -self.roll_damping * wish / self.effect["aileron"]
        self._follow("aileron", wish - flying["p"], 1.6 * pace, 0.7 * pace**2, room, dt_s, steady)
        # The rudder keeps the air coming from straight ahead and the turn at the rate that the bank gives.
        turn = G / speed * sin(bank) * slope
        wish = turn + 0.4 * pace * clip(flying["beta"], -0.2, 0.2)
        push = self._toward("rudder", pilot.rudder)
        self._follow("rudder", wish - flying["r"], 0.6 * pace, 0.2 * pace**2, room, dt_s, push)

    def stick(self):
        return tuple(self._toward(name, self.fdm[f"fcs/{name}-cmd-norm"]) for name in self.effect)

    def _follow(self, name, missing, gain, sum_gain, room, dt_s, push=0.0):
        """Move a control so that a rate of rotation gains what is missing, and add up what stays missing."""
        effect = self.effect[name] / room
        if abs(effect) < 0.02:  # the aircraft hardly has this control
            self._move(name, push)
            return
        most = abs(effect)  # what the control can do at all, in rad/s²
        # Limit the combined steady elevator command. Its estimate alone can point
        # the wrong way at low speed (PC-7), costing the loop half its travel.
        bias = push * effect if name == "elevator" else 0.0
        self.sums[name] = clip(
            self.sums[name] + sum_gain * missing * dt_s, -most - bias, most - bias
        )
        self._move(name, (gain * missing + self.sums[name]) / effect + push)

    def _toward(self, name, share):
        """A share of full travel in the direction that turns the aircraft the positive way."""
        return share if self.effect[name] >= 0 else -share

    def _move(self, name, share):
        self.fdm[f"fcs/{name}-cmd-norm"] = clip(self.base[name] + share, -1.0, 1.0)

    def _throttle(self, pilot, flying, speed, dt_s):
        """Hold the speed with the throttle, or take the pilot's setting."""
        airspeed = max(1.0, flying["airspeed"] / KT_PER_M_S)
        gaining = 0.0 if self.last_speed is None else (airspeed - self.last_speed) / dt_s
        self.last_speed = airspeed
        climbing = clip(flying["climb"] / FT_PER_M / speed, -1.0, 1.0)
        # Over about a second: gusts and noise are not thrust.
        excess = clip(gaining * speed / airspeed / G, -1.0, 1.0) + climbing
        self.excess += (excess - self.excess) * min(1.0, dt_s)
        powered = self._powered()
        if powered and self.throttle > 0.2:
            push = self.thrust_n() / (self.fdm["inertia/weight-lbs"] * N_PER_LBF) / self.throttle
            self.push_g += (clip(push, 0.05, 1.5) - self.push_g) * min(1.0, 0.5 * dt_s)
        if pilot.hold_speed_m_s is None:
            self.throttle = self.sum_throttle = clip(pilot.throttle, 0.0, 1.0)
        elif powered:  # if not, the throttle waits for the moment when an engine runs again
            error = clip(pilot.hold_speed_m_s - airspeed, -10.0, 10.0)
            most = self.push_g * G  # m/s² for full throttle
            gain = 0.12 * self.pace / most
            self.sum_throttle = clip(self.sum_throttle + 0.07 * gain * error * dt_s, 0.0, 1.0)
            # What the climb takes, before the speed falls. It is the wished climb and not the real one: an aircraft
            # that sinks with its throttle open has to keep it open. Half of it, because an engine gives more for
            # each bit of throttle than push_g says: the first bit only keeps it turning.
            if pilot.hold_altitude_m is not None:
                climbing = self._climb_wish(pilot, flying, speed)
            uphill = clip(0.5 * climbing / self.push_g, -0.5, 0.5)
            self.throttle = clip(self.sum_throttle + gain * error + uphill, 0.0, 1.0)
        for name in self.throttles:
            self.fdm[name] = self.throttle

    def _powered(self):
        """Whether there is an engine that has not failed."""
        return len(self.stopped) < self.engines

    def _on_pitch(self, pilot):
        """Whether the pilot sets the nose, and not the height or, without engines, the speed."""
        return pilot.hold_altitude_m is None and (pilot.hold_speed_m_s is None or self._powered())

    def _climb_wish(self, pilot, flying, speed):
        """The angle of the flight path that leads to the held height."""
        below = pilot.hold_altitude_m - flying["altitude"] / FT_PER_M
        return clip(0.09 * self.pace * below / speed, -CLIMB_AT_MOST, CLIMB_AT_MOST)

    def _lift_wish(self, pilot, flying, speed):
        """The lift, in weights, that bends the flight path towards the wished height or speed."""
        climbing = asin(clip(flying["climb"] / FT_PER_M / speed, -1.0, 1.0))
        angle = 0.0
        if pilot.hold_altitude_m is not None:
            angle = self._climb_wish(pilot, flying, speed)
        if pilot.hold_speed_m_s is not None:
            missing = pilot.hold_speed_m_s - flying["airspeed"] / KT_PER_M_S
            for_speed = clip(self.excess - clip(0.12 * missing, -2.0, 2.0) / G, -0.6, 0.6)
            if not self._powered():
                angle = for_speed
            elif self.throttle > 0.98:
                angle = min(angle, for_speed)
            elif self.throttle < 0.02:
                angle = max(angle, for_speed)
        bend = clip(0.35 * self.pace * (angle - climbing) * speed / G, -0.5, 1.0)
        return clip((cos(climbing) + bend) / cos(clip(flying["bank"], -1.2, 1.2)), -0.5, 3.0)

    def _bank_wish(self, pilot, flying, speed):
        if pilot.hold_heading_deg is None:
            return pilot.bank_deg
        error = (pilot.hold_heading_deg - degrees(flying["heading"]) + 180) % 360 - 180
        rate = radians(clip(0.15 * error, -6.0, 6.0))
        return clip(degrees(atan(rate * speed / G)), -BANK_AT_MOST, BANK_AT_MOST)


READINGS = {
    "speed": "velocities/vt-fps",
    "airspeed": "velocities/vc-kts",
    "climb": "velocities/h-dot-fps",
    "altitude": "position/h-sl-ft",
    "pressure": "aero/qbar-psf",
    "pitch": "attitude/theta-rad",
    "bank": "attitude/phi-rad",
    "heading": "attitude/psi-rad",
    "alpha": "aero/alpha-rad",
    "beta": "aero/beta-rad",
    "p": "velocities/p-rad_sec",
    "q": "velocities/q-rad_sec",
    "r": "velocities/r-rad_sec",
}
