"""Entidades persistentes del proyecto HCNet Transport."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any
from uuid import uuid4

from hcnet import __version__
from hcnet.domain.calibration import EmpiricalFactor, FieldCalibration
from hcnet.domain.roundabout import RoundaboutInput
from hcnet.domain.transit import TransitLineInput

SCHEMA_VERSION = 10
AZIMUTHS = dict(zip(
    ("Norte", "Noreste", "Oriente", "Sureste", "Sur", "Suroeste", "Poniente", "Noroeste"),
    range(0, 360, 45), strict=True,
))


def _identifier() -> str:
    return uuid4().hex[:12]


@dataclass(frozen=True, slots=True)
class MovementInput:
    destination: str
    volume: float = 0
    phf: float = 1
    heavy_percent: float = 0
    enabled: bool = True
    operation: str = "Protegido"


@dataclass(frozen=True, slots=True)
class LaneAllocation:
    """Proporciones por carril físico (0–1), con su procedencia."""

    method: str = "balanced"
    shares: dict[int, float] = field(default_factory=dict)
    source: str = ""
    confirmed_split: bool = False
    reference_volume: float | None = None


@dataclass(frozen=True, slots=True)
class PhaseInput:
    number: int
    green: float
    yellow: float
    all_red: float
    effective_source: str = "legacy"
    effective_value: float | None = None
    lost_time: float | None = None

    @property
    def duration(self) -> float:
        return self.green + self.yellow + self.all_red


@dataclass(slots=True)
class Scenario:
    name: str
    baseline_key: str
    settings: dict[str, Any]
    baseline: dict[str, Any]
    plan: SignalOptimizationResult


@dataclass(slots=True)
class LaneGroupInput:
    """Datos de entrada de un grupo de carriles.

    Los volúmenes están expresados en veh/h, los tiempos en segundos y las
    longitudes en metros. Los factores sin dimensiones se introducen como
    fracciones, no como porcentajes.
    """

    identifier: str = field(default_factory=_identifier)
    origin_branch: str = "A"
    destination_branches: tuple[str, ...] = ("C",)
    lane_indices: tuple[int, ...] = (1,)
    signal_phase: int = 1
    approach: str = "Norte"
    movement: str = "Directo"
    volume_veh_h: float = 450.0
    lanes: int = 1
    effective_green_s: float = 35.0
    peak_hour_factor: float = 0.92
    base_saturation_flow_pc_h_ln: float = 1900.0
    heavy_vehicles_percent: float = 2.0
    heavy_vehicle_equivalency: float = 2.0
    lane_width_m: float = 3.6
    grade_percent: float = 0.0
    lane_utilization_factor: float = 1.0
    parking_maneuvers_h: float = 0.0
    bus_blockages_h: float = 0.0
    area_type_factor: float = 1.0
    turn_factor: float = 1.0
    progression_factor: float = 1.0
    incremental_delay_factor: float = 0.5
    upstream_filtering_factor: float = 1.0
    initial_queue_delay_s_veh: float = 0.0
    free_flow_speed_kmh: float = 40.0
    approach_length_m: float = 150.0
    average_vehicle_spacing_m: float = 7.5
    notes: str = ""
    movements: tuple[MovementInput, ...] = ()
    empirical_factors: tuple[EmpiricalFactor, ...] = ()
    field_calibration: FieldCalibration | None = None

    def __post_init__(self) -> None:
        if self.lanes > 1 and self.lane_indices == (1,):
            self.lane_indices = tuple(range(1, self.lanes + 1))

    @property
    def label(self) -> str:
        destinations = "/".join(self.destination_branches)
        route = f"{self.origin_branch} → {destinations}" if destinations else self.movement
        return f"{route} · carril{'es' if len(self.lane_indices) != 1 else ''} " + ", ".join(
            str(item) for item in self.lane_indices
        )


@dataclass(slots=True)
class BranchInput:
    """Geometría básica de un ramal de la intersección."""

    code: str
    name: str
    position: str
    inbound_lanes: int = 2
    outbound_lanes: int = 2
    azimuth_deg: float | None = None

    @property
    def azimuth(self) -> float:
        if self.azimuth_deg is not None:
            return self.azimuth_deg
        return AZIMUTHS.get(self.position, {"A": 0, "B": 90, "C": 180, "D": 270}.get(
            self.code, 0
        ))

    @property
    def label(self) -> str:
        return f"{self.code} · {self.name}" if self.name else self.code

    @property
    def approach_label(self) -> str:
        return self.name.strip() or self.position.strip() or self.code


def default_branches() -> list[BranchInput]:
    return [
        BranchInput("A", "Norte", "Norte", 3, 3),
        BranchInput("B", "Oriente", "Oriente", 3, 3),
        BranchInput("C", "Sur", "Sur", 3, 3),
        BranchInput("D", "Poniente", "Poniente", 3, 3),
    ]


@dataclass(slots=True)
class SignalHeadInput:
    """Cabeza o grupo semafórico instalado en un ramal."""

    identifier: str = field(default_factory=_identifier)
    name: str = "Semáforo 1"
    branch_code: str = "A"
    signal_type: str = "Vehicular circular"
    signal_phase: int = 1
    controlled_group_ids: tuple[str, ...] = ()
    control_group: str = ""


@dataclass(slots=True)
class IntersectionProject:
    """Proyecto de análisis de una intersección semaforizada."""

    name: str = "Intersección sin nombre"
    location: str = ""
    analyst: str = ""
    study_date: str = field(default_factory=lambda: date.today().isoformat())
    cycle_length_s: float = 90.0
    analysis_period_h: float = 0.25
    branch_count: int = 4
    branches: list[BranchInput] = field(default_factory=default_branches)
    lane_groups: list[LaneGroupInput] = field(default_factory=list)
    signal_heads: list[SignalHeadInput] = field(default_factory=list)
    optimization_method: str = "Webster"
    signal_lost_time_s: float = 4.0
    minimum_green_s: float = 10.0
    yellow_time_s: float = 3.0
    all_red_time_s: float = 1.0
    public_transport: TransitLineInput = field(default_factory=TransitLineInput)
    transit_engineering: dict[str, Any] = field(default_factory=dict)
    roundabout_engineering: dict[str, Any] = field(default_factory=dict)
    roundabout: RoundaboutInput = field(default_factory=RoundaboutInput)
    calculated_modules: tuple[str, ...] = ()
    signal_optimization: SignalOptimizationResult | None = None
    last_evaluated: dict[str, Any] | None = None
    phases: list[PhaseInput] = field(default_factory=list)
    lane_allocations: dict[str, dict[str, LaneAllocation]] = field(default_factory=dict)
    scenarios: list[Scenario] = field(default_factory=list)
    study_settings: dict[str, Any] = field(default_factory=dict)
    studies: dict[str, Any] = field(default_factory=dict)
    workspace: str = "signal"
    notes: str = ""

    @property
    def active_branches(self) -> list[BranchInput]:
        return self.branches[: self.branch_count]

    def branch(self, code: str) -> BranchInput | None:
        matches = [branch for branch in self.active_branches if branch.code == code]
        return matches[0] if len(matches) == 1 else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "application": "HCNet Transport",
            "application_version": __version__,
            "project": asdict(self),
        }

    @classmethod
    def from_dict(
        cls, payload: dict[str, Any], *, recovered_accesses: list[str] | None = None,
    ) -> IntersectionProject:
        schema_version = payload.get("schema_version", SCHEMA_VERSION)
        try:
            schema_version = int(schema_version)
        except (TypeError, ValueError) as exc:
            raise ValueError("'schema_version' debe ser un número entero.") from exc
        if schema_version > SCHEMA_VERSION:
            raise ValueError(
                "El proyecto fue creado con un esquema más reciente que esta versión "
                "de HCNet. Actualiza la aplicación antes de abrirlo."
            )

        project_data = payload.get("project", payload)
        if not isinstance(project_data, dict):
            raise ValueError("El archivo no contiene un objeto de proyecto válido.")

        data = dict(project_data)
        raw_groups = data.pop("lane_groups", [])
        raw_branches = data.pop("branches", None)
        raw_heads = data.pop("signal_heads", [])
        raw_public_transport = data.pop("public_transport", None)
        raw_roundabout = data.pop("roundabout", None)
        raw_calculations = data.pop("calculated_modules", [])
        raw_optimization = data.pop("signal_optimization", None)
        raw_phases = data.pop("phases", [])
        raw_scenarios = data.pop("scenarios", [])
        allocations = _parse_lane_allocations(data.pop("lane_allocations", {}))
        if not isinstance(raw_phases, list) or not isinstance(raw_scenarios, list):
            raise ValueError("Las fases y escenarios deben ser listas.")
        scenarios = []
        for raw in raw_scenarios:
            if not isinstance(raw, dict):
                raise ValueError("Escenario inválido.")
            plan = SignalOptimizationResult.from_dict(raw.get("plan"))
            if (
                plan is None
                or not isinstance(raw.get("baseline"), dict)
                or not isinstance(raw.get("settings"), dict)
                or not isinstance(raw.get("baseline_key"), str)
            ):
                raise ValueError("Faltan datos del escenario.")
            scenarios.append(Scenario(
                str(raw.get("name", plan.method)), raw["baseline_key"], dict(raw["settings"]),
                dict(raw["baseline"]), plan,
            ))
        if not isinstance(raw_calculations, list):
            raise ValueError("Los módulos calculados deben ser una lista.")
        if not isinstance(raw_groups, list):
            raise ValueError("'lane_groups' debe ser una lista.")
        if raw_branches is not None and not isinstance(raw_branches, list):
            raise ValueError("'branches' debe ser una lista.")
        if not isinstance(raw_heads, list):
            raise ValueError("'signal_heads' debe ser una lista.")

        allowed_project = set(cls.__dataclass_fields__)
        clean_project = {key: value for key, value in data.items() if key in allowed_project}
        _convert_values(
            clean_project,
            strings=(
                "name",
                "location",
                "analyst",
                "study_date",
                "optimization_method",
                "workspace",
                "notes",
            ),
            integers=("branch_count",),
            floats=(
                "cycle_length_s",
                "analysis_period_h",
                "signal_lost_time_s",
                "minimum_green_s",
                "yellow_time_s",
                "all_red_time_s",
            ),
        )
        for key in ("study_settings", "studies", "transit_engineering", "roundabout_engineering"):
            if key in clean_project and not isinstance(clean_project[key], dict):
                raise ValueError(f"{key}: se esperaba un objeto.")
        branches = _parse_branches(raw_branches)
        branch_count = int(clean_project.get("branch_count", 4))
        active = branches[:branch_count]
        allowed_group = set(LaneGroupInput.__dataclass_fields__)
        groups = []
        for raw_group in raw_groups:
            if not isinstance(raw_group, dict):
                raise ValueError("Cada grupo de carriles debe ser un objeto.")
            clean_group = {key: value for key, value in raw_group.items() if key in allowed_group}
            if clean_group.get("approach") is None:
                clean_group["approach"] = ""
            _convert_values(
                clean_group,
                strings=("identifier", "origin_branch", "approach", "movement", "notes"),
                integers=("lanes", "signal_phase"),
                floats=(
                    "volume_veh_h",
                    "effective_green_s",
                    "peak_hour_factor",
                    "base_saturation_flow_pc_h_ln",
                    "heavy_vehicles_percent",
                    "heavy_vehicle_equivalency",
                    "lane_width_m",
                    "grade_percent",
                    "lane_utilization_factor",
                    "parking_maneuvers_h",
                    "bus_blockages_h",
                    "area_type_factor",
                    "turn_factor",
                    "progression_factor",
                    "incremental_delay_factor",
                    "upstream_filtering_factor",
                    "initial_queue_delay_s_veh",
                    "free_flow_speed_kmh",
                    "approach_length_m",
                    "average_vehicle_spacing_m",
                ),
            )
            lanes = int(clean_group.get("lanes", 1))
            origin = clean_group.get("origin_branch", "").strip()
            if "origin_branch" not in clean_group:
                origin = _legacy_origin(clean_group["approach"], active)
                if not clean_group["approach"].strip() and raw_branches is None:
                    # Los archivos anteriores a la geometría tenían Norte como valor implícito.
                    origin = "A"
            clean_group["origin_branch"] = origin
            if "destination_branches" in clean_group:
                clean_group["destination_branches"] = tuple(
                    str(value) for value in clean_group["destination_branches"]
                )
            else:
                clean_group["destination_branches"] = _legacy_destinations(
                    origin,
                    str(clean_group.get("movement", "Directo")),
                    [branch.code for branch in branches],
                )
            if "lane_indices" in clean_group:
                clean_group["lane_indices"] = tuple(
                    int(value) for value in clean_group["lane_indices"]
                )
            else:
                clean_group["lane_indices"] = tuple(range(1, lanes + 1))
            clean_group["movements"] = tuple(
                MovementInput(**movement) for movement in clean_group.get("movements", ())
            )
            clean_group["empirical_factors"] = tuple(
                EmpiricalFactor(**item) for item in clean_group.get("empirical_factors", ())
            )
            field_calibration = clean_group.get("field_calibration")
            if field_calibration is not None:
                clean_group["field_calibration"] = FieldCalibration(**field_calibration)
            group = LaneGroupInput(**clean_group)
            branch = [item for item in active if item.code == origin]
            if not group.approach.strip() and len(branch) == 1:
                group.approach = branch[0].approach_label
                if recovered_accesses is not None:
                    recovered_accesses.append(group.label)
            groups.append(group)

        heads = _parse_signal_heads(raw_heads)
        public_transport = (
            TransitLineInput.empty() if raw_public_transport is None
            else TransitLineInput.from_dict(raw_public_transport)
        )
        if len(branches) >= branch_count:
            branches.extend(
                fallback for fallback in default_branches()
                if all(item.code != fallback.code for item in branches)
            )
        return cls(
            branches=branches[:4],
            lane_groups=groups,
            signal_heads=heads,
            public_transport=public_transport,
            roundabout=RoundaboutInput.from_dict(raw_roundabout),
            calculated_modules=tuple(raw_calculations),
            signal_optimization=SignalOptimizationResult.from_dict(raw_optimization),
            phases=[_parse_phase(phase) for phase in raw_phases],
            scenarios=scenarios,
            lane_allocations=allocations,
            branch_count=branch_count,
            **{key: value for key, value in clean_project.items() if key != "branch_count"},
        )


def _parse_phase(raw: Any) -> PhaseInput:
    try:
        return PhaseInput(
            int(raw["number"]), float(raw["green"]), float(raw["yellow"]), float(raw["all_red"]),
            str(raw.get("effective_source", "legacy")),
            None if raw.get("effective_value") is None else float(raw["effective_value"]),
            None if raw.get("lost_time") is None else float(raw["lost_time"]),
        )
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("La fase semafórica guardada está incompleta.") from exc


def _parse_lane_allocations(raw: Any) -> dict[str, dict[str, LaneAllocation]]:
    try:
        return {
            group: {
                destination: LaneAllocation(
                    method=str(item.get("method", "balanced")),
                    shares={int(lane): float(share) for lane, share in
                            item.get("shares", {}).items()},
                    source=str(item.get("source", "")),
                    confirmed_split=item.get("confirmed_split", False) is True,
                    reference_volume=(None if item.get("reference_volume") is None
                                      else float(item["reference_volume"])),
                )
                for destination, item in moves.items()
            }
            for group, moves in raw.items()
        }
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("El reparto por carril guardado tiene un formato inválido.") from exc


def _parse_branches(raw: list[dict[str, Any]] | None) -> list[BranchInput]:
    if raw is None:
        return default_branches()
    branches: list[BranchInput] = []
    allowed = set(BranchInput.__dataclass_fields__)
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Cada ramal debe ser un objeto.")
        clean = {key: value for key, value in item.items() if key in allowed}
        _convert_values(
            clean,
            strings=("code", "name", "position"),
            integers=("inbound_lanes", "outbound_lanes"),
        )
        if clean.get("azimuth_deg") is not None:
            clean["azimuth_deg"] = float(clean["azimuth_deg"])
        branches.append(BranchInput(**clean))
    return branches


def _parse_signal_heads(raw: list[dict[str, Any]]) -> list[SignalHeadInput]:
    heads: list[SignalHeadInput] = []
    allowed = set(SignalHeadInput.__dataclass_fields__)
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Cada semáforo debe ser un objeto.")
        clean = {key: value for key, value in item.items() if key in allowed}
        _convert_values(
            clean,
            strings=("identifier", "name", "branch_code", "signal_type", "control_group"),
            integers=("signal_phase",),
        )
        if "controlled_group_ids" in clean:
            clean["controlled_group_ids"] = tuple(
                str(value) for value in clean["controlled_group_ids"]
            )
        heads.append(SignalHeadInput(**clean))
    return heads


def _legacy_origin(approach: str, branches: list[BranchInput]) -> str:
    normalized = approach.strip().casefold()
    if not normalized:
        return ""
    for names in ((b.code for b in branches), (b.name for b in branches),
                  (b.position for b in branches)):
        matches = [
            branch.code for branch, name in zip(branches, names, strict=True)
            if name.strip().casefold() == normalized
        ]
        if matches:
            return matches[0] if len(matches) == 1 else ""
    return ""


def _legacy_destinations(origin: str, movement: str, codes: list[str]) -> tuple[str, ...]:
    if origin not in codes or len(codes) < 3:
        return tuple(code for code in codes if code != origin)[:1]
    index = codes.index(origin)
    left = codes[(index + 1) % len(codes)]
    straight = codes[(index + 2) % len(codes)]
    right = codes[(index - 1) % len(codes)]
    normalized = movement.lower()
    if "izquierda" in normalized:
        return (left,)
    if "directo" in normalized and "derecha" in normalized:
        return tuple(dict.fromkeys((straight, right)))
    if "directo" in normalized:
        return (straight,)
    if "derecha" in normalized:
        return (right,)
    return tuple(code for code in codes if code != origin)


def _convert_values(
    data: dict[str, Any],
    *,
    strings: tuple[str, ...] = (),
    integers: tuple[str, ...] = (),
    floats: tuple[str, ...] = (),
) -> None:
    """Convierte datos JSON conocidos y produce errores comprensibles."""

    key = ""
    try:
        for key in strings:
            if key in data:
                if data[key] is None:
                    raise TypeError
                data[key] = str(data[key])
        for key in integers:
            if key in data:
                data[key] = int(data[key])
        for key in floats:
            if key in data:
                data[key] = float(data[key])
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"El campo '{key}' tiene un tipo o valor inválido.") from exc


@dataclass(frozen=True, slots=True)
class AdjustmentFactors:
    lane_width: float
    heavy_vehicles: float
    grade: float
    parking: float
    bus_blockage: float
    lane_utilization: float
    area_type: float
    turn: float
    empirical: float = 1.0

    @property
    def product(self) -> float:
        return (
            self.lane_width
            * self.heavy_vehicles
            * self.grade
            * self.parking
            * self.bus_blockage
            * self.lane_utilization
            * self.area_type
            * self.turn
            * self.empirical
        )


@dataclass(frozen=True, slots=True)
class LaneGroupResult:
    identifier: str
    label: str
    demand_flow_rate_veh_h: float
    factors: AdjustmentFactors
    saturation_flow_veh_h: float
    capacity_veh_h: float
    degree_of_saturation: float
    uniform_delay_s_veh: float | None
    incremental_delay_s_veh: float | None
    initial_queue_delay_s_veh: float | None
    control_delay_s_veh: float | None
    level_of_service: str
    red_arrivals_veh_cycle: float | None
    residual_demand_veh: float | None
    average_queue_veh: float | None
    queue_95_veh: float | None
    queue_95_m: float | None
    free_flow_travel_time_s: float
    travel_time_s: float | None
    warnings: tuple[str, ...] = ()
    uses_physical_lanes: bool = False


@dataclass(frozen=True, slots=True)
class LaneAllocationRow:
    group_id: str
    origin: str
    destination: str
    lane: int
    phase: int
    operation: str
    fraction: float
    observed: float
    adjusted: float
    saturation_flow: float
    method: str
    source: str


@dataclass(frozen=True, slots=True)
class PhysicalLaneResult:
    origin: str
    lane: int
    phase: int
    green_s: float
    observed: float
    adjusted: float
    storage_m: float
    capacity: float
    saturation: float
    delay: float | None
    queue_95_m: float | None
    los: str
    conditional: bool


@dataclass(frozen=True, slots=True)
class MovementServiceResult:
    group_id: str
    origin: str
    destination: str
    phase: int
    adjusted: float
    capacity: float
    saturation: float
    delay: float | None
    attributed_queue_95_m: float | None


@dataclass(frozen=True, slots=True)
class IntersectionResult:
    lane_groups: tuple[LaneGroupResult, ...]
    total_entering_volume_veh_h: float
    weighted_control_delay_s_veh: float | None
    level_of_service: str
    critical_degree_of_saturation: float
    critical_lane_group: str
    maximum_queue_95_m: float | None
    weighted_travel_time_s: float | None
    warnings: tuple[str, ...] = ()
    physical_lanes: tuple[PhysicalLaneResult, ...] = ()
    lane_distribution: tuple[LaneAllocationRow, ...] = ()
    movement_service: tuple[MovementServiceResult, ...] = ()

    @property
    def conditional(self) -> bool:
        return self.weighted_control_delay_s_veh is None


@dataclass(frozen=True, slots=True)
class SignalPhaseResult:
    phase_number: int
    critical_flow_ratio: float
    green_s: float
    yellow_s: float
    all_red_s: float
    start_s: float
    end_s: float
    effective_green_s: float | None = None
    effective_source: str = "legacy"
    lost_time_s: float | None = None


@dataclass(frozen=True, slots=True)
class SignalOptimizationResult:
    method: str
    cycle_length_s: float
    total_critical_flow_ratio: float
    phases: tuple[SignalPhaseResult, ...]
    warnings: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: Any) -> SignalOptimizationResult | None:
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ValueError("El plan semafórico debe ser un objeto.")
        try:
            return cls(
                str(raw["method"]), float(raw["cycle_length_s"]),
                float(raw["total_critical_flow_ratio"]),
                tuple(SignalPhaseResult(**phase) for phase in raw["phases"]),
                tuple(raw.get("warnings", [])),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("El plan semafórico guardado está incompleto.") from exc
