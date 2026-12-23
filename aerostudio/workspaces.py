from dataclasses import dataclass


@dataclass(frozen=True)
class Workspace:
    key: str
    panel: str
    group: str  # a sidebar group, or empty for an entry of its own
    label: str  # its name in the sidebar and above the page
    caption: str  # one plain sentence below the name: what one does here
    heading: str = ""  # above the page in place of the name
    saveable: bool = False
    inspector_mode: str | None = None
    sidebar_order: int = 0
    rebind_on_show: bool = False

    @property
    def title(self):
        return self.heading or self.label


DEFAULT_WORKSPACE = "configuration"
START_WORKSPACE = "home"
GROUPS = ("Aircraft", "Simulation", "Analysis", "Reports")  # the sidebar's groups, in order

# Keep the stack and CLI in their established order. The sidebar groups related workspaces.
WORKSPACES = (
    Workspace(
        DEFAULT_WORKSPACE,
        "editor",
        "Aircraft",
        "Configuration",
        "Place equipment in the aircraft and check its balance.",
        saveable=True,
        inspector_mode="balance",
    ),
    Workspace(
        "architecture",
        "architecture",
        "Aircraft",
        "Architecture",
        "See what powers what. Select a box to edit it.",
        saveable=True,
        inspector_mode="bus",
        sidebar_order=2,
        rebind_on_show=True,
    ),
    Workspace(
        "systems",
        "experiments",
        "Simulation",
        "Systems lab",
        "Cause a fault and watch power and temperature respond.",
        saveable=True,
        sidebar_order=2,
    ),
    Workspace(
        "cessna",
        "flight",
        "Simulation",
        "Trainer flight",
        "Change the throttle in flight and see how the aircraft responds.",
    ),
    Workspace(
        "survey",
        "survey",
        "Simulation",
        "Survey flight",
        "See how wind pushes a survey aircraft off its line, then plan a mission.",
        sidebar_order=1,
    ),
    Workspace(
        "library",
        "library",
        "Aircraft",
        "Equipment library",
        "Find equipment with published ratings and install it.",
        sidebar_order=1,
    ),
    Workspace(
        "studies",
        "studies",
        "Analysis",
        "Trade studies",
        "Run many variations at once and compare them.",
        sidebar_order=3,
    ),
    Workspace(
        "aerodynamics",
        "aero",
        "Analysis",
        "Aerodynamics",
        "Work from a wing to flight time, then check the prediction against a real flight.",
    ),
    Workspace(
        "structures",
        "structures",
        "Analysis",
        "Structures",
        "Load a beam and see how far it bends.",
        sidebar_order=2,
    ),
    Workspace(
        "uncertainty",
        "uncertainty",
        "Analysis",
        "Uncertainty",
        "See how far the results could move when the ratings are not exact.",
        sidebar_order=4,
    ),
    Workspace(
        "loads",
        "loads",
        "Aircraft",
        "Electrical loads",
        "Check that the supplies can carry every load, also after a failure.",
        saveable=True,
        sidebar_order=3,
    ),
    Workspace(
        START_WORKSPACE,
        "home",
        "",
        "Home",
        "New here? Start with the green button. Everything it needs is included.",
        heading="What would you like to do?",
        sidebar_order=-2,
    ),
    Workspace(
        "feeder",
        "feeder",
        "Aircraft",
        "DC feeder",
        "Choose a cable and see the voltage that reaches the load.",
        sidebar_order=4,
    ),
    Workspace(
        "measured-battery",
        "measured_battery",
        "Analysis",
        "Measured battery",
        "Compare a battery prediction with a recorded discharge.",
        sidebar_order=1,
    ),
    Workspace(
        "predictions",
        "predictions",
        "Reports",
        "Predictions",
        "Lock a prediction before the test, then add what you measured.",
    ),
    Workspace(
        "reconciliation",
        "reconciliation",
        "Reports",
        "Reconciliation",
        "Compare several predictions with their measurements in one report.",
        sidebar_order=1,
    ),
    Workspace(
        "instructor",
        "instructor",
        "",
        "Instructor",
        "Give each student their own aircraft, then check what they hand in.",
    ),
    Workspace(
        "sandbox",
        "sandbox",
        "",
        "Sandbox",
        "Pick any aircraft, fly it, change it, and see what happens.",
        sidebar_order=-1,
    ),
)
WORKSPACES_BY_KEY = {workspace.key: workspace for workspace in WORKSPACES}
