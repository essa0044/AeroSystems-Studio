from dataclasses import dataclass


@dataclass(frozen=True)
class Workspace:
    key: str
    panel: str
    group: str
    label: str
    title: str
    caption: str
    guide_topic: str = "Model evidence"
    guide_section: str | None = None
    saveable: bool = False
    inspector_mode: str | None = None
    identity: str | None = None
    sidebar_order: int = 0
    rebind_on_show: bool = False


DEFAULT_WORKSPACE = "configuration"
START_WORKSPACE = "home"

# Keep the stack and CLI in their established order. The sidebar groups related workspaces.
WORKSPACES = (
    Workspace(
        DEFAULT_WORKSPACE,
        "editor",
        "AIRCRAFT",
        "Configuration",
        "Aircraft configuration",
        "Equipment placement, centre of gravity and pitch inertia",
        saveable=True,
        inspector_mode="balance",
        guide_topic="Mass properties",
    ),
    Workspace(
        "architecture",
        "architecture",
        "AIRCRAFT",
        "Architecture",
        "System architecture",
        "Electrical connections and resource accounting",
        saveable=True,
        inspector_mode="bus",
        sidebar_order=1,
        rebind_on_show=True,
        guide_section="Configuration, component library and architecture",
    ),
    Workspace(
        "systems",
        "experiments",
        "SIMULATION",
        "Systems lab",
        "Systems experiment",
        "Electrical and thermal response to a fault or a change in equipment",
        saveable=True,
        guide_section="Systems lab and trade studies",
    ),
    Workspace(
        "cessna",
        "flight",
        "SIMULATION",
        "Trainer flight",
        "Trainer flight",
        "Fly two reference aircraft and compare their response to a throttle change",
        guide_topic="Trainer flight",
    ),
    Workspace(
        "survey",
        "survey",
        "SIMULATION",
        "Survey flight",
        "Survey flight",
        "Compare flight paths across steering methods, formations and wind",
        identity="Flight model   /   Generic fixed-wing survey aircraft",
        guide_section="Survey flight",
    ),
    Workspace(
        "library",
        "library",
        "AIRCRAFT",
        "Equipment library",
        "Equipment library",
        "Find installation data, operating conditions and source references",
        guide_topic="Equipment data",
    ),
    Workspace(
        "studies",
        "studies",
        "ENGINEERING",
        "Trade studies",
        "Systems trade studies",
        "Compare time histories, threshold intervals and bench measurements",
        guide_topic="Start a study",
    ),
    Workspace(
        "aerodynamics",
        "aero",
        "ENGINEERING",
        "Aerodynamics",
        "Airfoil laboratory",
        "Explore atmospheric conditions and measured E387 wind-tunnel polars",
        guide_topic="Airfoil measurements",
        identity="Wind-tunnel data   /   UIUC E387",
    ),
    Workspace(
        "structures",
        "structures",
        "ENGINEERING",
        "Structures",
        "Structures laboratory",
        "Explore bending and deflection of a loaded bench cantilever",
        guide_topic="Structural materials",
        identity="Mechanics   /   Laboratory fixture",
    ),
    Workspace(
        "uncertainty",
        "uncertainty",
        "ENGINEERING",
        "Uncertainty",
        "Systems uncertainty",
        "See how uncertainty in equipment ratings affects battery endurance and bay temperature",
        guide_topic="Systems uncertainty",
    ),
    Workspace(
        "loads",
        "loads",
        "AIRCRAFT",
        "Electrical loads",
        "Electrical load analysis",
        "Compare main and essential bus loads, source failures and emergency endurance",
        guide_topic="Electrical loads",
        saveable=True,
        sidebar_order=2,
    ),
    Workspace(
        START_WORKSPACE,
        "home",
        "START",
        "Experiments",
        "Choose an experiment",
        "Compare aircraft predictions with measurements or try a worked case.",
        guide_topic="First experiments",
        identity="AeroSystems Studio",
    ),
    Workspace(
        "feeder",
        "feeder",
        "AIRCRAFT",
        "DC feeder",
        "DC feeder",
        "Trace voltage, current and losses from a source to a regulated load",
        guide_topic="DC feeder",
        sidebar_order=3,
    ),
    Workspace(
        "measured-battery",
        "measured_battery",
        "ENGINEERING",
        "Measured battery",
        "Measured battery lab",
        "Check a discharge prediction against a recorded cell test and share the result",
        guide_topic="Measured battery lab",
        identity="Test data   /   Battery discharge",
    ),
    Workspace(
        "predictions",
        "predictions",
        "ENGINEERING",
        "Predictions",
        "Prediction records",
        "Freeze a prediction before a test, then compare measurements with it",
        guide_topic="Prediction records",
        identity="Evidence   /   Prediction records",
    ),
    Workspace(
        "reconciliation",
        "reconciliation",
        "ENGINEERING",
        "Reconciliation",
        "Reconciliation report",
        "Compare measurements with predictions across test conditions and report the differences",
        guide_topic="Reconciliation report",
        identity="Evidence   /   Reconciliation report",
    ),
    Workspace(
        "instructor",
        "instructor",
        "ENGINEERING",
        "Instructor",
        "Assignments and grading",
        "Give each student their own aircraft values, then re-run and check what they hand in",
        guide_topic="Assignments and grading",
        identity="Teaching   /   Assignments and grading",
    ),
)
WORKSPACES_BY_KEY = {workspace.key: workspace for workspace in WORKSPACES}
