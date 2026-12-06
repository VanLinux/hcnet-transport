"""Reparto reproducible entre carriles permitidos y recursos (ramal, carril, fase)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from math import isclose, isfinite

from hcnet.domain.calibration import empirical_multiplier
from hcnet.domain.models import (
    IntersectionProject,
    LaneAllocation,
    LaneAllocationRow,
    LaneGroupInput,
    MovementInput,
)

METHOD_LABELS = {
    "balanced": "Automático (equilibrado)",
    "uniform": "Uniforme",
    "manual": "Manual (aforo por carril)",
    "fixed": "Reparto fijo de la situación actual",
}
FRACTION_TOLERANCE = 1e-6
LP_TOLERANCE = 1e-10


@dataclass(frozen=True, slots=True)
class LaneMovement:
    group: LaneGroupInput
    demand: MovementInput

    @property
    def key(self) -> tuple[str, str]:
        return self.group.identifier, self.demand.destination

    @property
    def lanes(self) -> tuple[int, ...]:
        return tuple(sorted(self.group.lane_indices))

    @property
    def label(self) -> str:
        return f"{self.group.origin_branch} → {self.demand.destination} ({self.group.identifier})"


def lane_movements(project: IntersectionProject) -> list[LaneMovement]:
    movements = []
    for group in project.lane_groups:
        demand = group.movements or (
            MovementInput(
                "/".join(group.destination_branches),
                group.volume_veh_h, group.peak_hour_factor, group.heavy_vehicles_percent,
            ),
        )
        movements.extend(LaneMovement(group, move) for move in demand if move.enabled)
    return movements


def lane_usage(movements: list[LaneMovement]) -> dict[tuple[str, int], list[LaneMovement]]:
    uses = defaultdict(list)
    for move in movements:
        for lane in dict.fromkeys(move.lanes):
            uses[move.group.origin_branch, lane].append(move)
    return dict(uses)


def physical_groups(project: IntersectionProject) -> set[str]:
    """Grupos con recursos realmente compartidos o con reparto explícito."""
    moves = lane_movements(project)
    uses = lane_usage(moves)
    return {
        move.group.identifier for users in uses.values() if len(users) > 1 for move in users
    } | {
        move.group.identifier for move in moves
        if move.demand.destination in project.lane_allocations.get(move.group.identifier, {})
        and len(move.lanes) > 1
    }


def _simplex(
    constraints: list[tuple[list[float], float]], variables: int,
) -> list[float]:
    """Maximiza la primera variable a partir de una base factible de holguras."""
    count = len(constraints)
    width = variables + count
    rows = [values + [float(i == j) for j in range(count)] + [rhs]
            for i, (values, rhs) in enumerate(constraints)]
    objective = [-1.0] + [0.0] * width
    basis = list(range(variables, width))
    for _ in range(20_000):
        # Regla de Bland. El empate de salida se resuelve por índice de la variable básica.
        pivot = next((i for i, value in enumerate(objective[:-1]) if value < -LP_TOLERANCE),
                     None)
        if pivot is None:
            solution = [0.0] * variables
            for index, row in zip(basis, rows, strict=True):
                if index < variables:
                    solution[index] = max(0.0, row[-1])
            return solution
        candidates = [(max(0.0, row[-1]) / row[pivot], basis[i], i)
                      for i, row in enumerate(rows) if row[pivot] > LP_TOLERANCE]
        if not candidates:
            break
        limit = min(value for value, _, _ in candidates)
        _, _, leaving = min((item for item in candidates if item[0] <= limit + LP_TOLERANCE),
                            key=lambda item: item[1])
        row = rows[leaving]
        divisor = row[pivot]
        row[:] = [value / divisor for value in row]
        basis[leaving] = pivot
        for other in (*rows, objective):
            if other is not row:
                multiplier = other[pivot]
                if abs(multiplier) > LP_TOLERANCE:
                    other[:] = [a - multiplier * b for a, b in zip(other, row, strict=True)]
                other[pivot] = 0.0
    raise ValueError("El reparto equilibrado no convergió. Selecciona Uniforme explícitamente.")


def _balance(moves, fractions, loads, automatic):  # noqa: ANN001, ANN202
    """Reduce el máximo X en un ramal. El reparto uniforme inicia la búsqueda."""
    adjustable = [(m, lane) for m in moves if m.key in automatic and m.demand.volume > 0
                  for lane in m.lanes[:-1]]
    if not adjustable:
        return
    resources = sorted({(lane, m.group.signal_phase) for m in moves for lane in m.lanes})
    initial = {
        k: sum(fractions[m.key][k[0]] * loads[m.key, k[0]] for m in moves
               if k[1] == m.group.signal_phase and k[0] in m.lanes)
        for k in resources
    }
    largest = max(initial.values(), default=0.0)
    scale = max(largest, 1.0)
    n = 1 + 2 * len(adjustable)
    constraints = []
    for lane, phase in resources:
        row = [1.0]
        for move, shift in adjustable:
            change = 0.0
            if phase == move.group.signal_phase and lane in (shift, move.lanes[-1]):
                change = loads[move.key, lane] / scale * (1 if lane == shift else -1)
            row.extend((change, -change))
        constraints.append((row, (largest - initial[lane, phase]) / scale))
    for move in moves:
        columns = [i for i, (m, _) in enumerate(adjustable) if move.key == m.key]
        if not columns:
            continue
        anchor = [0.0] * n
        for i in columns:
            row = [0.0] * n
            row[1 + 2 * i:3 + 2 * i] = [-1.0, 1.0]
            anchor[1 + 2 * i:3 + 2 * i] = [1.0, -1.0]
            constraints.append((row, 1 / len(move.lanes)))
        constraints.append((anchor, 1 / len(move.lanes)))
    solution = _simplex(constraints, n)
    for i, (move, lane) in enumerate(adjustable):
        shift = solution[1 + 2 * i] - solution[2 + 2 * i]
        fractions[move.key][lane] += shift
        fractions[move.key][move.lanes[-1]] -= shift
    for move in moves:
        shares = fractions[move.key]
        if not all(-FRACTION_TOLERANCE <= p <= 1 + FRACTION_TOLERANCE
                   for p in shares.values()):
            raise ValueError("Reparto equilibrado fuera de tolerancia. Selecciona Uniforme.")
        if move.key in automatic:
            total = sum(max(0.0, p) for p in shares.values())
            fractions[move.key] = {i: max(0.0, p) / total for i, p in shares.items()}
    peak = max(sum(fractions[m.key][lane] * loads[m.key, lane] for m in moves
                   if phase == m.group.signal_phase and lane in m.lanes)
               for lane, phase in resources)
    if peak > largest - solution[0] * scale + FRACTION_TOLERANCE * scale:
        raise ValueError("Reparto equilibrado fuera de tolerancia. Selecciona Uniforme.")


def distribute_lanes(
    project: IntersectionProject,
    rates: dict[tuple[str, str, int], float],
) -> tuple[LaneAllocationRow, ...]:
    moves = sorted(lane_movements(project), key=lambda m: (m.group.origin_branch, *m.key))
    by_origin = defaultdict(list)
    by_od = defaultdict(list)
    for move in moves:
        by_origin[move.group.origin_branch, move.group.signal_phase].append(move)
        by_od[move.group.origin_branch, move.demand.destination].append(move)
    configurations = project.lane_allocations
    for repeated in by_od.values():
        positive = [m for m in repeated if m.demand.volume > 0]
        if len(positive) > 1 and any(
            not configurations.get(m.key[0], {}).get(m.key[1], LaneAllocation()).confirmed_split
            for m in positive
        ):
            raise ValueError(
                f"{positive[0].group.origin_branch} → {positive[0].demand.destination}: "
                "demanda capturada en varios grupos. Corrige el duplicado o confirma en "
                "cada grupo que son aforos parciales independientes."
            )
    fractions = {}
    methods = {}
    sources = {}
    automatic = set()
    physical = physical_groups(project)
    loads = {}
    for move in moves:
        group, demand = move.group, move.demand
        branch = project.branch(group.origin_branch)
        if not branch or not move.lanes or any(not 1 <= i <= branch.inbound_lanes
                                               for i in move.lanes):
            raise ValueError(f"{move.label}: revisa los carriles permitidos.")
        if group.identifier in physical and "/" in demand.destination:
            raise ValueError(f"{group.label}: captura los aforos por destino para repartir.")
        profile = configurations.get(move.key[0], {}).get(move.key[1])
        method = profile.method if profile else "balanced"
        if method not in METHOD_LABELS:
            raise ValueError(f"{move.label}: método de reparto inválido.")
        if method in ("manual", "fixed"):
            shares = profile.shares
            if method == "manual" and profile.reference_volume is not None and not isclose(
                profile.reference_volume, demand.volume, rel_tol=FRACTION_TOLERANCE,
                abs_tol=FRACTION_TOLERANCE,
            ):
                raise ValueError(
                    f"{move.label}: el aforo total cambió desde la captura por carril. "
                    "Revisa y confirma el reparto."
                )
            if (
                not set(shares) <= set(move.lanes)
                or not all(isfinite(p) and 0 <= p <= 1 for p in shares.values())
                or not isclose(sum(shares.values()), 1.0, abs_tol=FRACTION_TOLERANCE, rel_tol=0)
            ):
                raise ValueError(
                    f"{move.label}: las proporciones deben sumar 100 %, ser no negativas "
                    "y corresponder a carriles permitidos."
                )
            total = sum(shares.values())
            fractions[move.key] = {i: shares.get(i, 0) / total for i in move.lanes}
        else:
            fractions[move.key] = dict.fromkeys(move.lanes, 1 / len(move.lanes))
        if method == "balanced" and group.identifier in physical:
            automatic.add(move.key)
        methods[move.key] = method
        sources[move.key] = (
            profile.source.strip() if profile and method in ("manual", "fixed") else ""
        ) or ("Manual sin aforo declarado" if method == "manual" else "Estimado")
        for i in move.lanes:
            rate = rates[*move.key, i]
            loads[move.key, i] = demand.volume / demand.phf / rate * (
                project.cycle_length_s / group.effective_green_s
            )
    for arm in by_origin.values():
        _balance(arm, fractions, loads, automatic)
    return tuple(
        LaneAllocationRow(
            move.group.identifier, move.group.origin_branch, move.demand.destination, lane,
            move.group.signal_phase, move.demand.operation, p, move.demand.volume * p,
            move.demand.volume / move.demand.phf * p, rates[*move.key, lane],
            methods[move.key], sources[move.key],
        )
        for move in moves for lane, p in fractions[move.key].items()
    )


def lane_rates(project: IntersectionProject) -> dict[tuple[str, str, int], float]:
    """Tasas vehiculares de descarga por movimiento y carril, antes de aplicar verde."""
    from hcnet.domain.calculations import adjustment_factors

    rates = {}
    for m in lane_movements(project):
        g = m.group
        factors = adjustment_factors(g)
        heavy = 1 / (1 + m.demand.heavy_percent / 100 * (g.heavy_vehicle_equivalency - 1))
        for lane in m.lanes:
            empirical = empirical_multiplier(
                (lane,), tuple(f for f in g.empirical_factors if f.lane in (None, lane)),
                g.field_calibration,
            )
            rate = (g.base_saturation_flow_pc_h_ln * factors.product / factors.heavy_vehicles
                    / factors.empirical / factors.lane_utilization * heavy * empirical)
            if not isfinite(rate) or rate <= 0:
                raise ValueError(f"{m.label}: tasa de descarga del carril {lane} no válida.")
            rates[*m.key, lane] = rate
    return rates
