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

# Keep the stack and CLI in their established order. The sidebar groups related workspaces.
WORKSPACES = (
    Workspace(
        DEFAULT_WORKSPACE, "editor", "AIRCRAFT", "Configuration", "Aircraft configuration",
        "Equipment placement and mass properties", saveable=True, inspector_mode="balance",
        guide_section="Configuration, component library and architecture",
    ),
    Workspace(
        "architecture", "architecture", "AIRCRAFT", "Architecture", "System architecture",
        "Electrical connections and resource accounting", saveable=True, inspector_mode="bus",
        sidebar_order=1, rebind_on_show=True, guide_section="Configuration, component library and architecture",
    ),
    Workspace(
        "systems", "experiments", "SIMULATION", "Systems lab", "Systems experiment",
        "Electrical and thermal response to a fault or a change in equipment", saveable=True,
        guide_section="Systems lab and trade studies",
    ),
    Workspace(
        "cessna", "flight", "SIMULATION", "Cessna flight", "Cessna 172P flight",
        "Replay a flight computed with the JSBSim reference aircraft",
        identity="Flight model   /   JSBSim c172p", guide_section="Cessna 172P flight and replay",
    ),
    Workspace(
        "survey", "survey", "SIMULATION", "Survey flight", "Survey flight",
        "Compare flight paths across steering methods, formations and wind",
        identity="Flight model   /   Generic fixed-wing survey aircraft", guide_section="Survey flight",
    ),
    Workspace(
        "library", "library", "AIRCRAFT", "Equipment library", "Equipment library",
        "Find installation data, operating conditions and source references",
        guide_topic="Equipment data",
    ),
    Workspace(
        "studies", "studies", "ENGINEERING", "Trade studies", "Systems trade studies",
        "Compare time histories, threshold intervals and bench measurements",
        guide_topic="Start a study",
    ),
    Workspace(
        "aerodynamics", "aero", "ENGINEERING", "Aerodynamics", "Airfoil laboratory",
        "Explore atmospheric conditions and measured E387 wind-tunnel polars",
        guide_topic="Airfoil measurements", identity="Wind-tunnel data   /   UIUC E387",
    ),
    Workspace(
        "structures", "structures", "ENGINEERING", "Structures", "Structures laboratory",
        "Explore bending and deflection of a loaded bench cantilever",
        guide_topic="Structural materials", identity="Mechanics   /   Laboratory fixture",
    ),
    Workspace(
        "uncertainty", "uncertainty", "ENGINEERING", "Uncertainty", "Systems uncertainty",
        "See how uncertainty in equipment ratings affects battery endurance and bay temperature",
        guide_topic="Systems uncertainty",
    ),
    Workspace(
        "loads", "loads", "AIRCRAFT", "Electrical loads", "Electrical load analysis",
        "Compare main and essential bus loads, source failures and emergency endurance",
        guide_topic="Electrical loads", saveable=True, sidebar_order=2,
    ),
)
WORKSPACES_BY_KEY = {workspace.key: workspace for workspace in WORKSPACES}
