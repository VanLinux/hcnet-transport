"""Programas de tiempo fijo y demanda por movimiento."""

from __future__ import annotations

from dataclasses import replace
from itertools import combinations
from math import isclose, isfinite

from hcnet.domain.models import (
    IntersectionProject,
    LaneGroupInput,
    PhaseInput,
    SignalHeadInput,
    SignalOptimizationResult,
    SignalPhaseResult,
)


def aggregate_demand(group: LaneGroupInput) -> LaneGroupInput | None:
    if not group.movements:
        return group
    active = [m for m in group.movements if m.enabled]
    if not active:
        return None
    for m in active:
        if (
            not isfinite(m.volume)
            or m.volume < 0
            or not 0 < m.phf <= 1
            or not 0 <= m.heavy_percent <= 100
            or m.operation not in {"Protegido", "Permisivo"}
        ):
            raise ValueError(f"{group.origin_branch} → {m.destination}: demanda inválida.")
        if m.operation == "Permisivo" and not 0 < group.turn_factor < 1:
            raise ValueError(
                f"{group.origin_branch} → {m.destination}: captura un factor de giro calibrado "
                "para evaluar el movimiento permisivo."
            )
    if len({m.destination for m in active}) != len(active):
        raise ValueError(f"{group.label}: destinos duplicados.")
    observed = sum(m.volume for m in active)
    adjusted = sum(m.volume / m.phf for m in active)
    if not isfinite(adjusted):
        raise ValueError(f"{group.label}: demanda ajustada fuera de rango.")
    heavy = sum(m.volume / m.phf * m.heavy_percent for m in active) / adjusted if adjusted else 0
    return replace(
        group,
        destination_branches=tuple(m.destination for m in active),
        volume_veh_h=observed,
        peak_hour_factor=observed / adjusted if adjusted else 1,
        heavy_vehicles_percent=heavy,
    )


def _crosses(one: tuple[float, float], other: tuple[float, float]) -> bool:
    start, end = one
    a, b = other
    span = (end - start) % 360
    return (0 < (a - start) % 360 < span) != (0 < (b - start) % 360 < span)


def shared_lanes(groups: list[LaneGroupInput]) -> dict[tuple[str, int], list[LaneGroupInput]]:
    usage: dict[tuple[str, int], list[LaneGroupInput]] = {}
    for group in groups:
        if not active_group(group):
            continue
        for lane in dict.fromkeys(group.lane_indices):
            usage.setdefault((group.origin_branch, lane), []).append(group)
    return {lane: uses for lane, uses in usage.items() if len(uses) > 1}


def receiving_lane(lane: int, outbound: int) -> int:
    """Índice de recepción (desde 1) que usa la red generada para SUMO."""
    return min(lane, outbound)


def _route_conflicts(project, first, second, *, modeled_receiving=False):
    origin_a = project.branch(first.origin_branch)
    origin_b = project.branch(second.origin_branch)
    if not origin_a or not origin_b:
        return
    for a in first.destination_branches:
        for b in second.destination_branches:
            exit_a, exit_b = project.branch(a), project.branch(b)
            if not exit_a or not exit_b:
                continue
            a_permissive = any(
                m.destination == a and m.enabled and m.operation == "Permisivo"
                for m in first.movements
            )
            b_permissive = any(
                m.destination == b and m.enabled and m.operation == "Permisivo"
                for m in second.movements
            )
            # Una corriente permisiva cede a la protegida según el modelo existente.
            if a_permissive != b_permissive:
                continue
            routes = f"{origin_a.code} → {a} y {origin_b.code} → {b}"
            if a == b and (
                origin_a.code != origin_b.code or modeled_receiving or exit_a.outbound_lanes == 1
            ):
                if exit_a.outbound_lanes == 1:
                    yield (
                        "error",
                        f"conflicto de convergencia entre {routes}, salida {a} de un carril.",
                    )
                elif modeled_receiving:
                    outbound = exit_a.outbound_lanes
                    overlap = (
                        {receiving_lane(lane, outbound) for lane in first.lane_indices}
                        & {receiving_lane(lane, outbound) for lane in second.lane_indices}
                    )
                    if overlap:
                        lanes = ", ".join(map(str, sorted(overlap)))
                        yield (
                            "error",
                            f"conflicto de convergencia en la red SUMO entre {routes}, "
                            f"carril(es) de recepción {lanes} del ramal {a}.",
                        )
                else:
                    yield (
                        "warning",
                        f"convergencia de {routes} con recepción indeterminada. "
                        f"Verifica en campo trayectorias y carriles de salida del ramal {a}.",
                    )
            elif origin_a.code != origin_b.code and _crosses(
                ((origin_a.azimuth - 0.05) % 360, (exit_a.azimuth + 0.05) % 360),
                ((origin_b.azimuth - 0.05) % 360, (exit_b.azimuth + 0.05) % 360),
            ):
                yield "error", f"conflicto de cruce esquemático entre {routes}."


def phase_diagnostics(
    project: IntersectionProject,
    *,
    modeled_receiving: bool = False,
) -> list[tuple[str, str]]:
    issues = []
    for (branch, lane), groups in shared_lanes(project.lane_groups).items():
        for phase in sorted({group.signal_phase for group in groups}):
            simultaneous = [g for g in groups if g.signal_phase == phase]
            if len(simultaneous) > 1:
                same_lanes = len({frozenset(g.lane_indices) for g in simultaneous}) == 1
                action = (
                    "Agrupa los destinos que comparten todos esos carriles."
                    if same_lanes else
                    "Verifica la asignación por destino. El método no reparte "
                    "la capacidad cuando los grupos comparten solo parte de sus carriles."
                )
                labels = " y ".join(g.label for g in simultaneous)
                issues.append((
                    "error",
                    f"Fase {phase}, ramal {branch}, carril {lane}: "
                    f"{labels} usan el mismo carril y pueden duplicar capacidad. {action}",
                ))
        if len({group.signal_phase for group in groups}) > 1:
            uses = ", ".join(f"{g.label} (fase {g.signal_phase})" for g in groups)
            issues.append(
                (
                    "warning",
                    f"Ramal {branch}, carril {lane}: compartido entre fases por {uses}. "
                    "Verifica el bloqueo entre colas y giros. Las capacidades por grupo son "
                    "estimaciones y el método no representa la interacción de sus colas.",
                )
            )
    groups = [group for group in project.lane_groups if active_group(group)]
    for first, second in combinations(groups, 2):
        if first.signal_phase != second.signal_phase:
            continue
        for severity, message in _route_conflicts(
            project,
            first,
            second,
            modeled_receiving=modeled_receiving,
        ):
            issues.append((severity, f"Fase {first.signal_phase}: {message}"))
    return list(dict.fromkeys(issues))


def incompatible_groups(project: IntersectionProject) -> set[frozenset[str]]:
    """Pares que no deben recibir verde simultáneo durante la optimización."""
    result = set()
    for first, second in combinations(project.lane_groups, 2):
        same_lane = first.origin_branch == second.origin_branch and (
            set(first.lane_indices) & set(second.lane_indices)
        )
        conflicts = _route_conflicts(project, first, second)
        # Una convergencia indeterminada no debe introducirse por reasignación automática.
        if same_lane or any(
            severity == "error" or first.signal_phase != second.signal_phase
            for severity, _ in conflicts
        ):
            result.add(frozenset((first.identifier, second.identifier)))
    return result


def compatible_assignment(groups: list[LaneGroupInput], conflicts: set[frozenset[str]]) -> bool:
    return not any(
        a.signal_phase == b.signal_phase and frozenset((a.identifier, b.identifier)) in conflicts
        for a, b in combinations(groups, 2)
    )


def active_group(group: LaneGroupInput) -> bool:
    return not group.movements or any(move.enabled for move in group.movements)


def head_problems(project: IntersectionProject, head: SignalHeadInput) -> list[str]:
    problems = []
    groups = {group.identifier: group for group in project.lane_groups}
    if not head.name.strip():
        problems.append("Escribe un nombre para el semáforo.")
    if project.branch(head.branch_code) is None:
        problems.append(f"Elige un ramal activo. El ramal {head.branch_code} no está disponible.")
    if head.signal_phase < 1 or (
        project.phases and head.signal_phase not in {p.number for p in project.phases}
    ):
        problems.append(f"Asigna una fase válida al semáforo. Fase actual: {head.signal_phase}.")
    referenced = [groups[key] for key in head.controlled_group_ids if key in groups]
    if len(referenced) != len(head.controlled_group_ids):
        problems.append("Quita las referencias a movimientos eliminados y revisa la selección.")
    for group in referenced:
        if not active_group(group):
            continue
        if group.signal_phase != head.signal_phase:
            problems.append(
                f"La fase {head.signal_phase} no coincide con {group.label} "
                f"(fase {group.signal_phase}). Revisa la selección o cambia la fase."
            )
        if (
            head.signal_type in {"Vehicular circular", "Flecha direccional"}
            and group.origin_branch != head.branch_code
        ):
            problems.append(f"{group.label} no parte del ramal {head.branch_code} del semáforo.")
    if head.control_group and any(
        other.identifier != head.identifier
        and other.control_group == head.control_group
        and other.signal_phase != head.signal_phase
        for other in project.signal_heads
    ):
        problems.append(f"Todas las cabezas del control {head.control_group} deben compartir fase.")
    return problems


def synchronize_heads(
    project: IntersectionProject,
    groups: list[LaneGroupInput],
) -> list[SignalHeadInput]:
    previous = {g.identifier: g for g in project.lane_groups}
    changed = {
        g.identifier
        for g in groups
        if g.identifier in previous
        and (
            g.signal_phase != previous[g.identifier].signal_phase
            or g.origin_branch != previous[g.identifier].origin_branch
            or active_group(g) != active_group(previous[g.identifier])
        )
    }
    active = {g.identifier: g for g in groups if active_group(g)}
    heads = []
    for head in project.signal_heads:
        if changed.intersection(head.controlled_group_ids):
            phases = {
                active[key].signal_phase for key in head.controlled_group_ids if key in active
            }
            if phases and (len(phases) > 1 or 0 in phases):
                raise ValueError(
                    f"{head.name}: sus movimientos quedarían en fases diferentes o sin fase. "
                    "Revisa los movimientos controlados en Semaforización."
                )
            if phases:
                head = replace(head, signal_phase=next(iter(phases)))
        heads.append(head)
    candidate = replace(project, lane_groups=groups, signal_heads=heads)
    for head in heads:
        if changed.intersection(head.controlled_group_ids):
            problems = head_problems(candidate, head)
            if problems:
                raise ValueError(f"{head.name}. " + "\n".join(problems))
    return heads


def prepare_project(project: IntersectionProject) -> IntersectionProject:
    groups = []
    for source in project.lane_groups:
        group = aggregate_demand(source)
        if group is None:
            continue
        branch = project.branch(group.origin_branch)
        if branch and not group.approach.strip():
            group = replace(group, approach=branch.approach_label)
        groups.append(group)
    disabled_ids = {g.identifier for g in project.lane_groups} - {g.identifier for g in groups}
    phases = {phase.number: phase for phase in project.phases}
    heads = (
        [
            replace(
                head,
                controlled_group_ids=tuple(
                    group_id
                    for group_id in head.controlled_group_ids
                    if group_id not in disabled_ids
                ),
            )
            for head in project.signal_heads
        ]
        if disabled_ids
        else project.signal_heads
    )
    normalized = replace(project, lane_groups=groups, signal_heads=heads)
    if project.phases:
        if len(phases) != len(project.phases):
            raise ValueError("Los números de fase de la secuencia deben ser únicos.")
        for phase in project.phases:
            if (
                phase.number < 1
                or not all(isfinite(t) for t in (phase.green, phase.yellow, phase.all_red))
                or phase.green <= 0
                or phase.green < project.minimum_green_s
                or phase.yellow <= 0
                or phase.all_red < 0
            ):
                raise ValueError(
                    f"Fase {phase.number}: revisa el identificador, el verde mínimo, "
                    "el amarillo positivo y el todo rojo no negativo."
                )
        duration = sum(p.green + p.yellow + p.all_red for p in project.phases)
        if not isclose(duration, project.cycle_length_s, abs_tol=0.011, rel_tol=0):
            raise ValueError(
                f"La suma de verde, amarillo y todo rojo ({duration:g} s) debe coincidir "
                f"con el ciclo ({project.cycle_length_s:g} s)."
            )
        missing = [g.label for g in groups if g.signal_phase not in phases]
        if missing:
            raise ValueError("Asigna una fase definida a: " + ", ".join(missing))
        normalized = replace(
            normalized,
            lane_groups=[
                replace(g, effective_green_s=phases[g.signal_phase].green) for g in groups
            ],
        )
    head_errors = [
        f"{head.name}. {problem}"
        for head in normalized.signal_heads
        for problem in head_problems(normalized, head)
    ]
    diagnostics = phase_diagnostics(normalized)
    if head_errors:
        raise ValueError("\n".join(head_errors))
    if any(severity == "error" for severity, _ in diagnostics):
        raise ValueError(
            "\n".join(
                f"{'Error' if severity == 'error' else 'Advertencia'}. {message}"
                for severity, message in diagnostics
            )
        )
    return normalized


def timeline(project: IntersectionProject) -> SignalOptimizationResult | None:
    if not project.phases:
        # Solo se infiere la secuencia si los datos previos describen íntegramente el ciclo.
        greens: dict[int, set[float]] = {}
        for group in project.lane_groups:
            greens.setdefault(group.signal_phase, set()).add(group.effective_green_s)
        if not greens or any(len(values) != 1 for values in greens.values()):
            return None
        yellow = project.yellow_time_s
        red = project.all_red_time_s
        phases = [
            PhaseInput(number, next(iter(values)), yellow, red)
            for number, values in sorted(greens.items())
        ]
        if (
            yellow <= 0
            or red < 0
            or any(p.number < 1 or p.green <= 0 for p in phases)
            or not isclose(yellow + red, project.signal_lost_time_s, abs_tol=0.011)
            or not isclose(
                sum(p.green + yellow + red for p in phases), project.cycle_length_s, abs_tol=0.011
            )
        ):
            return None
    else:
        phases = project.phases
    if not project.cycle_length_s > 0:
        return None
    rows = []
    start = 0.0
    for phase in phases:
        end = start + phase.green + phase.yellow + phase.all_red
        rows.append(
            SignalPhaseResult(
                phase.number,
                0,
                phase.green,
                phase.yellow,
                phase.all_red,
                start,
                end,
            )
        )
        start = end
    label = "Condiciones actuales" if project.phases else "Secuencia inferida · verificar en campo"
    return SignalOptimizationResult(label, project.cycle_length_s, 0, tuple(rows))


def signal_rows(
    project: IntersectionProject,
    program: SignalOptimizationResult,
) -> list[tuple[str, int]]:
    rows = dict.fromkeys(
        (head.control_group or head.name, head.signal_phase) for head in project.signal_heads
    )
    return list(rows) or [(f"Fase {p.phase_number}", p.phase_number) for p in program.phases]
