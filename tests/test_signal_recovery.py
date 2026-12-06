from dataclasses import replace

import pytest

from hcnet.domain.calculations import CalculationError, calculate_intersection
from hcnet.domain.models import (
    IntersectionProject,
    LaneGroupInput,
    MovementInput,
    PhaseInput,
    SignalHeadInput,
)
from hcnet.domain.reporting import general_latex
from hcnet.domain.scenarios import SearchSettings, evaluate_scenario, optimize
from hcnet.domain.signals import prepare_project, synchronize_heads, timeline
from hcnet.io.project import load_project, save_project
from hcnet.simulation.network import simulation_program


@pytest.fixture
def legacy_project():
    project = IntersectionProject(
        cycle_length_s=120, signal_lost_time_s=5, calculated_modules=("intersection",),
    )
    for branch, lanes in zip(project.branches, (2, 3, 2, 3), strict=True):
        branch.name = "   "
        branch.inbound_lanes = branch.outbound_lanes = lanes
    for index, (origin, destination, lanes, phase, volume, green) in enumerate((
        ("D", "B", (1, 2, 3), 1, 2450, 48), ("B", "D", (1, 2, 3), 1, 2260, 48),
        ("C", "A", (1, 2), 2, 780, 30), ("C", "B", (2,), 2, 540, 30),
        ("A", "D", (1, 2), 3, 510, 27), ("B", "C", (3,), 3, 430, 27),
        ("D", "C", (1,), 3, 610, 27),
    )):
        key = f"g{index}"
        project.lane_groups.append(LaneGroupInput(
            identifier=key, origin_branch=origin, destination_branches=(destination,),
            lane_indices=lanes, lanes=len(lanes), signal_phase=phase, approach=" ",
            effective_green_s=green, movements=(MovementInput(destination, volume, 0.92),),
            volume_veh_h=0,
        ))
        project.signal_heads.append(SignalHeadInput(
            name=f"Semáforo {index + 1}", identifier=f"s{index}", branch_code=origin,
            signal_phase=phase, controlled_group_ids=(key,),
        ))
    return project


def test_open_save_and_diagnose_legacy_case(legacy_project, tmp_path):
    path = save_project(legacy_project, tmp_path / "entrada.hcnet")
    original = path.read_bytes()
    recovered = []
    project = load_project(path, recovered_accesses=recovered)
    assert len(recovered) == 7
    assert path.read_bytes() == original
    assert [g.approach for g in project.lane_groups] == [
        "Poniente", "Oriente", "Sur", "Sur", "Norte", "Oriente", "Poniente",
    ]
    assert project.signal_heads == legacy_project.signal_heads
    assert sum(m.volume for g in project.lane_groups for m in g.movements) == 7580
    assert not project.phases and timeline(project) is None
    assert load_project(save_project(project, tmp_path / "salida.hcnet")) == project
    for candidate in (project, legacy_project):
        result = calculate_intersection(candidate)
        message = " ".join(result.warnings)
        assert result.conditional
        assert result.total_entering_volume_veh_h == 7580
        c_flows = [r.observed for r in result.physical_lanes if r.origin == "C"]
        assert c_flows == pytest.approx([660, 660])
        assert "Ramal B, carril 3" in message and "Ramal D, carril 1" in message
        assert "recepción indeterminada" in message
        assert "Semáforo 8" not in message and "acceso no puede estar vacío" not in message


def test_resolved_synthetic_case_supports_analysis_scenarios_and_report(legacy_project):
    project = legacy_project
    assert calculate_intersection(project).conditional
    assert timeline(prepare_project(project)) is None
    project.phases = [
        PhaseInput(1, 49, 3, 1), PhaseInput(2, 31, 3, 1), PhaseInput(3, 28, 3, 1),
    ]
    _, program = simulation_program(project)
    assert program.phases[-1].end_s == 120
    result = calculate_intersection(project)
    assert "recepción indeterminada" in " ".join(result.warnings)
    assert "bloqueo entre colas" in " ".join(result.warnings)
    with pytest.raises(ValueError, match="bloqueo"):
        optimize(project, SearchSettings(method="Akçelik · búsqueda directa"))
    report = general_latex(project)
    assert "Carriles compartidos" in report
    assert "recepción indeterminada" in report
    assert "cotas por fase" in report
    # Variante hipotética con carriles exclusivos sólo para separar las fases de B y D.
    groups = list(project.lane_groups)
    groups[0] = replace(groups[0], lanes=2, lane_indices=(2, 3))
    groups[1] = replace(groups[1], lanes=2, lane_indices=(1, 2))
    exclusive_phases = replace(project, lane_groups=groups)
    scenarios = optimize(exclusive_phases, SearchSettings(
        method="Akçelik · búsqueda directa", fixed_cycle=True, max_cycle=120,
    ))
    assert evaluate_scenario(scenarios[0]).total_entering_volume_veh_h == 7580


def test_convergence_checks_one_lane_and_modeled_reception(legacy_project):
    project = replace(legacy_project, lane_groups=legacy_project.lane_groups[-2:], signal_heads=[])
    project.phases = [PhaseInput(3, 116, 3, 1)]
    project.branches[2].outbound_lanes = 1
    with pytest.raises(CalculationError, match="salida C de un carril"):
        calculate_intersection(project)
    project.branches[2].outbound_lanes = 2
    assert simulation_program(project)
    project.lane_groups[0].lane_indices = (1,)
    with pytest.raises(ValueError, match="convergencia en la red SUMO"):
        simulation_program(project)


def test_head_phase_synchronization_preserves_references_and_reports_split(legacy_project):
    project = legacy_project
    groups = list(project.lane_groups)
    groups[2] = replace(groups[2], signal_phase=1)
    heads = synchronize_heads(project, groups)
    assert heads[2] == replace(project.signal_heads[2], signal_phase=1)
    assert heads[3] == project.signal_heads[3]
    head = project.signal_heads[2]
    project.signal_heads[2] = replace(head, controlled_group_ids=("g2", "g3"))
    with pytest.raises(ValueError, match="fases diferentes"):
        synchronize_heads(project, groups)
    assert project.lane_groups[2].signal_phase == 2
    assert project.signal_heads[2].controlled_group_ids == ("g2", "g3")


def test_missing_or_inactive_origin_is_not_assigned_another_access():
    payload = {
        "schema_version": 8,
        "project": {
            "branch_count": 3,
            "lane_groups": [
                {"approach": "  ", "origin_branch": "D", "destination_branches": ["A"]},
            ],
        },
    }
    project = IntersectionProject.from_dict(payload)
    assert project.lane_groups[0].origin_branch == "D"
    with pytest.raises(CalculationError, match="ramal de origen D no está activo"):
        calculate_intersection(project)
    payload["project"]["lane_groups"][0]["origin_branch"] = "Z"
    project = IntersectionProject.from_dict(payload)
    with pytest.raises(CalculationError, match="ramal de origen Z no está activo"):
        calculate_intersection(project)
