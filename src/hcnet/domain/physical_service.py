"""Capacidad por intervalo, almacenamiento único por carril y cotas sin bloqueo."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from math import isclose

from hcnet.domain.models import (
    IntersectionProject,
    LaneAllocationRow,
    LaneGroupInput,
    LaneGroupResult,
    MovementServiceResult,
    PhysicalLaneResult,
)

DELAY_COMPONENTS = (
    "uniform_delay_s_veh", "incremental_delay_s_veh", "initial_queue_delay_s_veh",
    "control_delay_s_veh",
)
QUEUE_COMPONENTS = (
    "red_arrivals_veh_cycle", "residual_demand_veh", "average_queue_veh", "queue_95_veh",
)


def evaluate_physical_lanes(
    project: IntersectionProject,
    distribution: tuple[LaneAllocationRow, ...],
    selected: set[str],
    delay_model: str,
) -> tuple[
    dict[str, LaneGroupResult], tuple[PhysicalLaneResult, ...], tuple[MovementServiceResult, ...],
]:
    from hcnet.domain.calculations import calculate_lane_group

    groups = {g.identifier: g for g in project.lane_groups}
    by_lane = defaultdict(list)
    for move in distribution:
        if move.group_id in selected:
            by_lane[move.origin, move.lane].append(move)

    per_group = defaultdict(list)
    physical = []
    for (origin, lane), turns in by_lane.items():
        location = f"Ramal {origin}, carril {lane}"
        sources = [groups[m.group_id] for m in turns]
        for attr, label in (
            ("approach_length_m", "longitud"), ("lane_width_m", "ancho"),
        ):
            if any(not isclose(getattr(g, attr), getattr(sources[0], attr), abs_tol=1e-6)
                   for g in sources):
                raise ValueError(f"{location}: unifica {label} para el carril físico.")
        phases = defaultdict(list)
        for turn in turns:
            phases[turn.phase].append(turn)
        conditional = sum(any(t.adjusted > 0 for t in users) for users in phases.values()) > 1
        greens = {}
        for phase, users in phases.items():
            green = groups[users[0].group_id].effective_green_s
            if any(not isclose(green, groups[t.group_id].effective_green_s, abs_tol=1e-6)
                   for t in users):
                raise ValueError(f"{location}, fase {phase}: define un verde efectivo común.")
            greens[phase] = green
        if sum(greens.values()) > project.cycle_length_s + 0.011:
            raise ValueError(
                f"{location}: los verdes de las fases compartidas superan el ciclo. "
                "Captura una secuencia completa de intervalos."
            )
        for phase, users in sorted(phases.items()):
            green = greens[phase]
            adjusted = sum(t.adjusted for t in users)
            service = sum(t.adjusted / t.saturation_flow for t in users)
            saturation = adjusted / service if service else min(t.saturation_flow for t in users)
            weights = [t.adjusted / adjusted for t in users] if adjusted else [
                1 / len(users) for _ in users
            ]
            capacity = saturation * green / project.cycle_length_s
            degree = service * project.cycle_length_s / green
            source = groups[users[0].group_id]

            delay_parameters = {
                attr: sum(getattr(groups[t.group_id], attr) * w
                          for t, w in zip(users, weights, strict=True))
                for attr in ("progression_factor", "incremental_delay_factor",
                             "upstream_filtering_factor", "initial_queue_delay_s_veh",
                             "average_vehicle_spacing_m")
            }
            estimate = None
            if not conditional:
                virtual = replace(
                    source, identifier=location, movements=(), lane_indices=(lane,), lanes=1,
                    empirical_factors=(), field_calibration=None, effective_green_s=green,
                    volume_veh_h=adjusted, peak_hour_factor=1,
                    **delay_parameters,
                )
                estimate = calculate_lane_group(
                    project, virtual, delay_model=delay_model, saturation_override=saturation,
                )
            physical.append(PhysicalLaneResult(
                origin, lane, phase, green, sum(t.observed for t in users), adjusted,
                source.approach_length_m, capacity, degree,
                None if conditional else (estimate.control_delay_s_veh if adjusted else 0.0),
                None if conditional else estimate.queue_95_m,
                estimate.level_of_service if estimate and adjusted else "—",
                conditional,
            ))
            for turn in users:
                # Los cupos de servicio suman la capacidad física del intervalo.
                share = (turn.adjusted / turn.saturation_flow / service if service
                         else 1 / len(users))
                per_group[turn.group_id].append((turn, physical[-1], estimate, share))

    results = {
        identifier: _summarize_group(project, groups[identifier], rows)
        for identifier, rows in per_group.items()
    }
    movements = []
    for identifier, rows in per_group.items():
        g = groups[identifier]
        by_destination = defaultdict(list)
        for row in rows:
            by_destination[row[0].destination].append(row)
        for destination, contributions in by_destination.items():
            metrics = _summarize_group(project, g, contributions)
            movements.append(MovementServiceResult(
                identifier, g.origin_branch, destination, g.signal_phase,
                metrics.demand_flow_rate_veh_h, metrics.capacity_veh_h,
                metrics.degree_of_saturation, metrics.control_delay_s_veh, metrics.queue_95_m,
            ))
    return (
        results, tuple(sorted(physical, key=lambda r: (r.origin, r.lane, r.phase))),
        tuple(sorted(movements, key=lambda r: (r.origin, r.destination, r.phase, r.group_id))),
    )


def _summarize_group(
    project: IntersectionProject,
    g: LaneGroupInput,
    rows: list[tuple[LaneAllocationRow, PhysicalLaneResult, LaneGroupResult | None, float]],
) -> LaneGroupResult:
    from hcnet.domain.calculations import adjustment_factors, level_of_service

    demand = sum(t.adjusted for t, *_ in rows)
    conditional = any(t.adjusted > 0 and lane.conditional for t, lane, *_ in rows)
    degree = max((lane.saturation for t, lane, *_ in rows if t.adjusted > 0), default=0)
    capacity = sum(lane.capacity * share for _, lane, _, share in rows)
    saturation = sum(lane.capacity * project.cycle_length_s / lane.green_s * share
                     for _, lane, _, share in rows)
    free = g.approach_length_m / (g.free_flow_speed_kmh / 3.6)

    def delays(attr: str) -> float | None:
        if conditional:
            return None
        return sum(getattr(estimate, attr) * t.adjusted for t, _, estimate, _ in rows
                   if estimate and t.adjusted > 0) / demand if demand else 0

    def queues(attr: str, *, maximum: bool = False) -> float | None:
        if conditional:
            return None
        values = defaultdict(float)
        for turn, lane, estimate, _ in rows:
            if estimate and lane.adjusted:
                values[lane.lane, lane.phase] += getattr(estimate, attr) * (
                    turn.adjusted / lane.adjusted
                )
        return max(values.values(), default=0.0) if maximum else sum(values.values())

    delay = delays("control_delay_s_veh")
    return LaneGroupResult(
        identifier=g.identifier, label=g.label, demand_flow_rate_veh_h=demand,
        factors=adjustment_factors(g), saturation_flow_veh_h=saturation,
        capacity_veh_h=capacity, degree_of_saturation=degree,
        **{attr: delays(attr) for attr in DELAY_COMPONENTS},
        **{attr: queues(attr, maximum=attr == "queue_95_veh") for attr in QUEUE_COMPONENTS},
        level_of_service=level_of_service(delay, degree) if delay is not None else "—",
        queue_95_m=queues("queue_95_m", maximum=True),
        free_flow_travel_time_s=free, travel_time_s=free + delay if delay is not None else None,
        warnings=(
            ("Sin estimación de demora o cola por bloqueo entre fases.",) if conditional
            else ("Capacidad y colas atribuidas a partir de carriles físicos.",)
        ),
        uses_physical_lanes=True,
    )
