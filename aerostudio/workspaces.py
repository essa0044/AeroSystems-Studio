from dataclasses import dataclass


@dataclass(frozen=True)
class Workspace:
    key: str
    panel: str
    group: str  # a sidebar group, or empty for an entry of its own
    label: str  # its name in the sidebar and above the page
    caption: str  # one plain sentence below the name: what one does here
    heading: str = ""  # above the page in place of the name
    guide_topic: str = "Model evidence"
    guide_section: str | None = None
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
        guide_topic="Mass properties",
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
        guide_section="Configuration, component library and architecture",
    ),
    Workspace(
        "systems",
        "experiments",
        "Simulation",
        "Systems lab",
        "Cause a fault and watch power and temperature respond.",
        saveable=True,
        guide_section="Systems lab and trade studies",
        sidebar_order=2,
    ),
    Workspace(
        "cessna",
        "flight",
        "Simulation",
        "Trainer flight",
        "Change the throttle in flight and see how the aircraft responds.",
        guide_topic="Trainer flight",
    ),
    Workspace(
        "survey",
        "survey",
        "Simulation",
        "Survey flight",
        "See how wind pushes a survey aircraft off its line, then plan a mission.",
        guide_section="Survey flight",
        sidebar_order=1,
    ),
    Workspace(
        "library",
        "library",
        "Aircraft",
        "Equipment library",
        "Find equipment with published ratings and install it.",
        guide_topic="Equipment data",
        sidebar_order=1,
    ),
    Workspace(
        "studies",
        "studies",
        "Analysis",
        "Trade studies",
        "Run many variations at once and compare them.",
        guide_topic="Start a study",
        sidebar_order=3,
    ),
    Workspace(
        "aerodynamics",
        "aero",
        "Analysis",
        "Aerodynamics",
        "Work from a wing to flight time, then check the prediction against a real flight.",
        guide_topic="Airfoil measurements",
    ),
    Workspace(
        "structures",
        "structures",
        "Analysis",
        "Structures",
        "Load a beam and see how far it bends.",
        guide_topic="Structural materials",
        sidebar_order=2,
    ),
    Workspace(
        "uncertainty",
        "uncertainty",
        "Analysis",
        "Uncertainty",
        "See how far the results could move when the ratings are not exact.",
        guide_topic="Systems uncertainty",
        sidebar_order=4,
    ),
    Workspace(
        "loads",
        "loads",
        "Aircraft",
        "Electrical loads",
        "Check that the supplies can carry every load, also after a failure.",
        guide_topic="Electrical loads",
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
        guide_topic="First experiments",
        sidebar_order=-1,
    ),
    Workspace(
        "feeder",
        "feeder",
        "Aircraft",
        "DC feeder",
        "Choose a cable and see the voltage that reaches the load.",
        guide_topic="DC feeder",
        sidebar_order=4,
    ),
    Workspace(
        "measured-battery",
        "measured_battery",
        "Analysis",
        "Measured battery",
        "Compare a battery prediction with a recorded discharge.",
        guide_topic="Measured battery lab",
        sidebar_order=1,
    ),
    Workspace(
        "predictions",
        "predictions",
        "Reports",
        "Predictions",
        "Lock a prediction before the test, then add what you measured.",
        guide_topic="Prediction records",
    ),
    Workspace(
        "reconciliation",
        "reconciliation",
        "Reports",
        "Reconciliation",
        "Compare several predictions with their measurements in one report.",
        guide_topic="Reconciliation report",
        sidebar_order=1,
    ),
    Workspace(
        "instructor",
        "instructor",
        "",
        "Instructor",
        "Give each student their own aircraft, then check what they hand in.",
        guide_topic="Assignments and grading",
    ),
)
WORKSPACES_BY_KEY = {workspace.key: workspace for workspace in WORKSPACES}
