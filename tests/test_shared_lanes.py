from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from threading import Event
from xml.etree import ElementTree

import pytest

from hcnet.domain.calculations import CalculationError, calculate_intersection, calculate_lane_group
from hcnet.domain.models import IntersectionProject, LaneAllocation, LaneGroupInput, MovementInput
from hcnet.domain.reporting import latex_report
from hcnet.domain.scenarios import SearchSettings, evaluate_scenario, optimize
from hcnet.io.project import load_project, save_project
from hcnet.simulation.network import write_demand, write_network
from hcnet.simulation.options import DEFAULT_FLEET, SimulationOptions, locate_sumo
from hcnet.simulation.runner import simulate


def two_turns(*, split_phases: bool = False) -> IntersectionProject:
    group = LaneGroupInput(
        identifier="directo", origin_branch="C", destination_branches=("A",),
        lane_indices=(1, 2), lanes=2, signal_phase=1, effective_green_s=30,
        movements=(MovementInput("A", 780, 0.92),),
    )
    other = replace(
        group, identifier="giro", destination_branches=("B",), lanes=1, lane_indices=(2,),
        signal_phase=2 if split_phases else 1, movements=(MovementInput("B", 540, 0.92),),
    )
    return IntersectionProject(cycle_length_s=120, lane_groups=[group, other])


def profiles(method: str, shares: dict[int, float] | None = None) -> dict:
    return {"directo": {"A": LaneAllocation(method, shares or {}, "Observado")}}


@pytest.mark.parametrize(("method", "amounts"), [
    ("uniform", [390, 930]), ("balanced", [660, 660]), ("manual", [780, 540]),
])
def test_shared_capacity_and_conservation(method, amounts):
    project = two_turns()
    project.lane_allocations = profiles(method, {1: 1, 2: 0} if method == "manual" else None)
    result = calculate_intersection(project)
    lanes = result.physical_lanes
    assert [r.observed for r in lanes] == pytest.approx(amounts)
    assert [r.adjusted for r in lanes] == pytest.approx([v / 0.92 for v in amounts])
    assert [r.capacity for r in lanes] == pytest.approx([475, 475])
    assert [r.saturation for r in lanes] == pytest.approx([v / 0.92 / 475 for v in amounts])
    assert sum(r.capacity_veh_h for r in result.lane_groups) == pytest.approx(950)
    assert sum(r.adjusted for r in result.lane_distribution) == pytest.approx(1320 / 0.92)
    assert result.maximum_queue_95_m == max(r.queue_95_m for r in lanes)
    assert result.total_entering_volume_veh_h == 1320
    assert not result.conditional
    assert all(r.storage_m == 150 for r in lanes)
    assert all(r.los == "F" for r in lanes if r.saturation > 1)


def test_unequal_rates_peaks_and_empty_lane_are_preserved():
    project = two_turns()
    direct, turning = project.lane_groups
    direct.movements = (MovementInput("A", 780, 0.8, 10),)
    turning.movements = (MovementInput("B", 540, 1, 30),)
    project.lane_allocations = profiles("manual", {1: 0, 2: 1})
    first, second = calculate_intersection(project).physical_lanes
    load = (780 / 0.8) / (1900 / 1.1) + 540 / (1900 / 1.3)
    assert second.saturation == pytest.approx(load / 0.25)
    assert second.capacity == pytest.approx((780 / 0.8 + 540) / load * 0.25)
    assert first.observed == first.adjusted == first.queue_95_m == 0


@pytest.mark.parametrize("shares", [
    {1: -0.2, 2: 1.2}, {1: 0.5, 2: 0.4}, {1: 0.5, 3: 0.5}, {0: 1},
])
def test_manual_validation_rejects_invalid_shares(shares):
    project = two_turns()
    project.lane_allocations = profiles("manual", shares)
    with pytest.raises(CalculationError, match="sumar 100 %"):
        calculate_intersection(project)


def test_manual_capture_round_trip_and_changed_eligibility(tmp_path):
    project = two_turns()
    project.lane_allocations = profiles("manual", {1: 0, 2: 1})
    path = save_project(project, tmp_path / "reparto.hcnet")
    original = path.read_bytes()
    restored = load_project(path)
    assert restored.lane_allocations == project.lane_allocations
    assert path.read_bytes() == original
    assert calculate_intersection(restored).lane_distribution == (
        calculate_intersection(project).lane_distribution
    )
    restored.lane_groups[0] = replace(restored.lane_groups[0], lane_indices=(1,), lanes=1)
    with pytest.raises(CalculationError, match="permitidos"):
        calculate_intersection(restored)


def test_duplicate_od_requires_confirmations_and_preserves_partial_counts():
    project = two_turns()
    one, two = project.lane_groups
    project.lane_groups = [replace(one, lane_indices=(1,), lanes=1), replace(
        two, destination_branches=("A",), movements=(MovementInput("A", 780, 0.92),),
    )]
    with pytest.raises(CalculationError, match="varios grupos"):
        calculate_intersection(project)
    project.lane_allocations = {
        g.identifier: {"A": LaneAllocation(confirmed_split=True)} for g in project.lane_groups
    }
    assert calculate_intersection(project).total_entering_volume_veh_h == 1560


def test_phase_bounds_and_reports_are_explicit():
    project = two_turns(split_phases=True)
    result = calculate_intersection(project)
    resource = [r for r in result.physical_lanes if r.lane == 2]
    assert {r.phase for r in resource} == {1, 2}
    assert sum(r.green_s for r in resource) == 60
    assert result.conditional and result.level_of_service == "—"
    assert result.maximum_queue_95_m is None
    assert all(r.conditional and r.delay is None and r.queue_95_m is None for r in resource)
    assert "cota" in latex_report(project, result).lower()
    assert "inputenc" not in latex_report(project, result)
    with pytest.raises(ValueError, match="bloqueo"):
        optimize(project, SearchSettings())
    for group in project.lane_groups:
        group.effective_green_s = 61
    with pytest.raises(CalculationError, match="superan el ciclo"):
        calculate_intersection(project)


def test_permissive_still_requires_calibrated_conditional_service():
    project = two_turns()
    turn = project.lane_groups[1]
    turn.movements = (replace(turn.movements[0], operation="Permisivo"),)
    with pytest.raises(CalculationError, match="factor de giro calibrado"):
        calculate_intersection(project)
    turn.turn_factor = 0.7
    result = calculate_intersection(project)
    assert any(r.operation == "Permisivo" and r.saturation_flow == 1330
               for r in result.lane_distribution)


def test_exclusive_keeps_previous_model_and_zero_demand():
    project = two_turns()
    src = project.lane_groups[0]
    group = replace(src, movements=(), volume_veh_h=0)
    project.lane_groups = [group]
    result = calculate_intersection(project)
    assert not result.physical_lanes
    assert result.lane_groups == (calculate_lane_group(project, group),)
    assert result.weighted_control_delay_s_veh == 0


def explicit_project(split_phases: bool) -> IntersectionProject:
    from hcnet.domain.models import PhaseInput

    project = two_turns(split_phases=split_phases)
    project.phases = [PhaseInput(1, 52, 3, 1), PhaseInput(2, 60, 3, 1)]
    if not split_phases:
        project.lane_groups.append(LaneGroupInput(
            identifier="norte", origin_branch="A", destination_branches=("C",),
            signal_phase=2, movements=(MovementInput("C", 120, 0.92),),
        ))
    return project


def test_optimization_freezes_baseline_proportions_and_demand():
    project = explicit_project(False)
    before = project.to_dict()
    base = calculate_intersection(project)
    scenario = optimize(project, SearchSettings(max_cycle=150))[0]
    optimized = evaluate_scenario(scenario)
    p = lambda result: {(r.group_id, r.destination, r.lane): r.fraction  # noqa: E731
                        for r in result.lane_distribution}
    assert p(optimized) == p(base)
    assert optimized.total_entering_volume_veh_h == base.total_entering_volume_veh_h
    assert project.to_dict() == before
    assert all(r.method == "fixed" for r in optimized.lane_distribution
               if r.group_id in {"directo", "giro"})


def test_sumo_uses_lane_proportions_and_real_phases(tmp_path: Path):
    project = explicit_project(True)
    project.lane_allocations = profiles("manual", {1: 0, 2: 1})
    network = write_network(project, tmp_path)
    assert network.routes[0].fractions == (0, 1)
    assert {phase for phase, _ in network.links.values()} == {1, 2}
    options = SimulationOptions(duration=190, warmup=30, runs=1, seed=77)
    out = tmp_path / "routes.xml"
    count = write_demand(out, network, options, DEFAULT_FLEET, 77)
    first = out.read_bytes()
    assert count == round((780 + 540) / 0.92 * 220 / 3600)
    assert {v.get("departLane") for v in ElementTree.parse(out).findall("vehicle")} == {"1"}
    write_demand(out, network, options, DEFAULT_FLEET, 77)
    assert out.read_bytes() == first
    binaries = locate_sumo()
    if not binaries:
        pytest.skip("requiere SUMO y netconvert para comprobar la cola resultante")
    a = simulate(project, options, DEFAULT_FLEET, binaries, Event())
    b = simulate(project, options, DEFAULT_FLEET, binaries, Event())
    assert a["runs"][0]["planned"] == count
    assert a["runs"][0]["queue_series"] == b["runs"][0]["queue_series"]
    metrics = a["runs"][0]["metrics"]
    assert metrics["Posible bloqueo en cabeza de cola, carril·s"] > 0
    assert any(name.startswith("Descarga simulada C") and value > 0
               for name, value in metrics.items())
    assert "Cambios de carril observados en accesos compartidos" in metrics


def test_nonconverging_allocator_requires_explicit_alternative(monkeypatch):
    from hcnet.domain import lane_distribution

    def fail(*_args):
        raise ValueError("El reparto equilibrado no convergió. Selecciona Uniforme explícitamente.")

    monkeypatch.setattr(lane_distribution, "_simplex", fail)
    project = two_turns()
    with pytest.raises(CalculationError, match="Selecciona Uniforme"):
        calculate_intersection(project)
    project.lane_allocations = profiles("uniform")
    assert [r.observed for r in calculate_intersection(project).physical_lanes] == [390, 930]
