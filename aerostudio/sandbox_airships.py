"""Powered airships and a free balloon."""

from math import pi, radians

from .sandbox_model import FT_PER_M, KT_PER_M_S
from .sandbox_types import Law, Pilot

GAS = "buoyant_forces/gas-cell"
R = 3.4071  # of any gas, in the units of the model: lbf ft / (mol °R)


def clip(value, least, most):
    return least if value < least else most if value > most else value


class Balloon(Law):
    """Release the instruments and envelope together. JSBSim computes buoyancy and drag."""

    def begin(self, setup):
        fdm = self.fdm
        fdm["ic/lat-geod-deg"] = 37
        fdm["ic/long-gc-deg"] = -120
        fdm["ic/terrain-elevation-ft"] = 0
        fdm["ic/h-sl-ft"] = setup.altitude_m * FT_PER_M
        fdm["ic/vc-kts"] = 0
        fdm.run_ic()

    def steer(self, pilot, dt_s):
        """A free balloon has no flight controls."""

    def stick(self):
        return 0.0, 0.0, 0.0


class Airship(Law):
    """Flies the Zeppelin NT and the Submarine Scout. Fins steer them, so that they need some speed.

    The gas carries them; pitching the nose up or down makes them climb or sink on the way.
    """

    FULL_TURN = radians(3.0)  # rad/s, for a bank wish of 30 degrees
    TAUT = 9.5  # lbf/ft² inside the hull above the air outside; a slack hull drags twenty times as much

    def __init__(self, fdm, craft):
        super().__init__(fdm, craft)
        self.scout = craft.key == "Submarine_Scout"
        self.sum_throttle = self.throttle = 0.5
        self.sum_pitch = self.sum_rudder = 0.0
        self.trim = 0.4  # how much of the trim water is aft
        self.pace, self.pull = (0.12, 100.0) if self.scout else (0.4, 25.0)
        self.controls = (0.0, 0.0)  # nose up and nose right, each -1 to 1

    def begin(self, setup):
        fdm, step = self.fdm, self.fdm.get_delta_t()
        fdm["forces/hold-down"] = (
            1.0  # height, speed and attitude wait while the engines and the gas settle
        )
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
        if self.scout:
            fdm["inertia/pointmass-weight-lbs[3]"] = fdm["inertia/pointmass-weight-lbs[4]"] = 0.0
            for bag in (0, 1):
                fdm[f"fcs/ballonet-in-valve-cmd-norm[{bag}]"] = 1.0
        for engine in self._all():
            fdm[f"fcs/mixture-cmd-norm[{engine}]"] = 1.0
            fdm[f"fcs/propeller-speed-cmd-norm[{engine}]"] = 1.0
        fdm["propulsion/magneto_cmd"] = 3
        fdm.get_propulsion().init_running(-1)
        self._fill(0.9)
        for _ in range(round(40.0 / step)):
            self._breathe()
            self._power(setup.speed_m_s)
            fdm.run()
        # The crew takes on ballast until the airship neither rises nor sinks.
        fdm["inertia/pointmass-weight-lbs[0]"] += fdm["static-condition/net-lift-lbs"]
        fdm["forces/hold-down"] = 0.0
        pilot = Pilot(
            hold_altitude_m=setup.altitude_m, hold_speed_m_s=setup.speed_m_s, hold_heading_deg=0.0
        )
        for _ in range(round(200.0 / step)):
            self.steer(pilot, step)
            fdm.run()

    def _fill(self, share):
        """Fill the hull for this height: gas for most of it, and air in the two bags inside for the rest."""
        fdm = self.fdm
        heat = fdm["atmosphere/T-R"]
        full = (fdm["atmosphere/P-psf"] + self.TAUT) * fdm[f"{GAS}/max_volume-ft3"] / (R * heat)
        for part, amount in (
            ("", share),
            ("/ballonet[0]", (1 - share) / 2),
            ("/ballonet[1]", (1 - share) / 2),
        ):
            fdm[f"{GAS}{part}/temp-R"] = heat
            fdm[f"{GAS}{part}/contents-mol"] = amount * full

    def _breathe(self):
        """Blow air into the bags inside the hull, or let it out, so that the hull stays taut at any height."""
        if self.scout:
            return  # its bags fill from the propeller's wind and have valves that open by themselves
        fdm = self.fdm
        slack = self.TAUT - (fdm[f"{GAS}/pressure-psf"] - fdm["atmosphere/P-psf"])
        for bag in (0, 1):
            fdm[f"fcs/ballonet-inflation-cmd-norm[{bag}]"] = clip(0.5 * slack, -1.0, 1.0)

    def _power(self, airspeed):
        fdm = self.fdm
        if self.scout:
            fdm["fcs/throttle-cmd-norm"] = self.throttle
            return
        # The propellers keep their speed and turn their blades. This is where they give no thrust.
        idle = clip(0.42 + 0.03 * (airspeed - 16.0), 0.42, 0.82)
        for engine in range(3):
            fdm[f"fcs/thrust-cmd-norm[{engine}]"] = idle + (1.0 - idle) * self.throttle

    def steer(self, pilot, dt_s):
        fdm = self.fdm
        airspeed = fdm["velocities/vc-kts"] / KT_PER_M_S
        if fdm["velocities/u-aero-fps"] < 0:  # a wind from behind can be faster than the airship
            airspeed = -airspeed
        altitude, climb = fdm["position/h-sl-ft"] / FT_PER_M, fdm["velocities/h-dot-fps"] / FT_PER_M
        pitch, heading = fdm["attitude/theta-rad"], fdm["attitude/psi-rad"]
        self._breathe()
        if pilot.hold_speed_m_s is None or pilot.direct:
            self.throttle = self.sum_throttle = clip(pilot.throttle, 0.0, 1.0)
        else:
            missing = pilot.hold_speed_m_s - airspeed
            wish = self.sum_throttle + 0.12 * missing
            if 0.0 < wish < 1.0:
                self.sum_throttle += 0.008 * missing * dt_s
            self.throttle = clip(wish, 0.0, 1.0)
        self._power(airspeed)
        if pilot.direct:
            self._move(pilot.stick_pitch, pilot.rudder + pilot.stick_roll)
            return
        if pilot.hold_altitude_m is None:
            aim = radians(pilot.pitch_deg)
        else:
            speed = max(airspeed, 6.0)
            wish = self.pace / 5 * (pilot.hold_altitude_m - altitude)
            wish = clip(wish, -0.15 * speed, 0.15 * speed)
            missing = clip((wish - climb) / speed, -0.2, 0.2)
            aim = clip(wish / speed + missing + self.sum_pitch, -0.35, 0.35)
            if abs(aim - pitch) < 0.1:
                self.sum_pitch = clip(self.sum_pitch + self.pace / 4 * missing * dt_s, -0.3, 0.3)
        rise = clip(self.pace * (aim - pitch), -self.pace / 8, self.pace / 8)
        rise -= fdm["velocities/q-rad_sec"]
        # The elevator is weak. Water that is pumped fore and aft does the lasting part of the work.
        self.trim = clip(self.trim + self.pace / 20 * self.controls[0] * dt_s, 0.0, 1.0)
        fdm["fcs/static-trim-cmd-norm"] = self.trim
        if self.controls[0] == -1.0 and pitch - aim > 0.2 and fdm["aero/alpha-rad"] > 0.1:
            # A hull wants to stand across the air. Where the fins cannot hold it any more, less speed has to.
            self.throttle = 0.0
            self._power(airspeed)
        turn = pilot.bank_deg / 30.0 * self.FULL_TURN
        if pilot.hold_heading_deg is not None:
            error = (radians(pilot.hold_heading_deg) - heading + pi) % (2 * pi) - pi
            turn = clip(0.15 * error, -self.FULL_TURN, self.FULL_TURN)
        turn += 0.5 * self.FULL_TURN * pilot.rudder - fdm["velocities/r-rad_sec"]
        self.sum_rudder = clip(self.sum_rudder + 4.0 * turn * dt_s, -0.8, 0.8)
        self._move(self.pull * rise, self.sum_rudder + 15.0 * turn)

    def _move(self, up, right):
        fdm = self.fdm
        up, right = self.controls = clip(up, -1.0, 1.0), clip(right, -1.0, 1.0)
        if self.scout:
            fdm["fcs/elevator-cmd-norm"], fdm["fcs/rudder-cmd-norm"] = -up, -right
        else:
            fdm["fcs/pilot/pitch-cmd-norm"], fdm["fcs/pilot/yaw-cmd-norm"] = -up, right

    def stick(self):
        return self.controls[0], 0.0, self.controls[1]
