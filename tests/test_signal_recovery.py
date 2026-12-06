import json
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


def _complete_three_phase_program(project, *, confirm_loss=False):
    project.minimum_green_s = 12
    project.phases = [
        PhaseInput(i, green, 3, 1, "loss" if confirm_loss else "legacy",
                   lost_time=5 if confirm_loss else None)
        for i, green in enumerate((49, 31, 28), 1)
    ]
    return project


def test_phase_migration_keeps_capture_and_requires_confirmation(legacy_project, tmp_path):
    from hcnet.domain.scenarios import baseline_key

    _complete_three_phase_program(legacy_project)
    raw = json.loads(json.dumps(legacy_project.to_dict()))
    raw["schema_version"] = 9
    for phase in raw["project"]["phases"]:
        for key in ("effective_source", "effective_value", "lost_time"):
            del phase[key]
    project = IntersectionProject.from_dict(raw)
    assert [g.effective_green_s for g in project.lane_groups] == [48, 48, 30, 30, 27, 27, 27]
    assert [p.effective_source for p in project.phases] == ["legacy"] * 3
    assert [p.effective_green_s for p in timeline(project).phases] == [49, 31, 28]
    assert "supuesto heredado g = G" in " ".join(calculate_intersection(project).warnings)
    initial_key = baseline_key(project)
    original = project.to_dict()
    _complete_three_phase_program(project, confirm_loss=True)
    assert baseline_key(project) != initial_key
    assert project.to_dict()["project"]["lane_groups"] == original["project"]["lane_groups"]
    assert load_project(save_project(project, tmp_path / "esquema-10.hcnet")) == project


def test_real_and_effective_greens_select_their_consumers(legacy_project):
    project = _complete_three_phase_program(legacy_project, confirm_loss=True)
    physical = timeline(project)
    prepared = prepare_project(project)
    result = calculate_intersection(project)
    assert [p.green_s for p in physical.phases] == [49, 31, 28]
    assert [p.effective_green_s for p in physical.phases] == [48, 30, 27]
    assert [p.end_s for p in physical.phases] == [53, 88, 120]
    assert {g.effective_green_s for g in prepared.lane_groups} == {48, 30, 27}
    assert all(lane.green_s == 30 for lane in result.physical_lanes if lane.origin == "C")
    assert {g.effective_green_s for g in simulation_program(project)[0].lane_groups} == {49, 31, 28}
    assert result.total_entering_volume_veh_h == 7580
    assert result.conditional and result.maximum_queue_95_m is None
    assert "recepción indeterminada" in " ".join(result.warnings)
    with pytest.raises(ValueError, match="bloqueo"):
        optimize(project, SearchSettings())


def test_missing_surplus_phase_diagnostics_and_draft(legacy_project):
    from hcnet.domain.signals import program_status

    project = legacy_project
    assert "Fases pendientes: 1, 2, 3" in program_status(project)
    assert calculate_intersection(project).total_entering_volume_veh_h == 7580
    with pytest.raises(ValueError, match="programa completo"):
        simulation_program(project)
    for greens, balance, diagnosis in (
        ((48, 30, 27), "+3.00", "faltan 3 s"),
        ((50, 32, 29), "-3.00", "sobran 3 s"),
    ):
        project.phases = [PhaseInput(n, g, 3, 1) for n, g in enumerate(greens, 1)]
        assert balance in program_status(project)
        assert diagnosis in program_status(project)
        assert timeline(project) is None
        with pytest.raises(ValueError, match=diagnosis):
            simulation_program(project)
    project.phases = [PhaseInput(1, 49, 0, 1)]
    assert "amarillo positivo" in program_status(project)
    assert "Movimientos sin fase definida" in program_status(project)
    assert "Semáforos sin fase definida" in program_status(project)


def test_sumo_can_use_real_program_without_valid_analytic_input(legacy_project):
    project = _complete_three_phase_program(legacy_project, confirm_loss=True)
    project.phases[0] = replace(project.phases[0], effective_source="measured", effective_value=0)
    with pytest.raises(CalculationError, match="efectivo"):
        calculate_intersection(project)
    assert simulation_program(project)[1].phases[0].green_s == 49
    project.lane_groups[0].approach_length_m += 10
    with pytest.raises(ValueError, match="longitud común"):
        simulation_program(project)


def test_separate_greens_in_optimized_alternative(legacy_project):
    project = _complete_three_phase_program(legacy_project, confirm_loss=True)
    project.lane_groups[0] = replace(project.lane_groups[0], lanes=2, lane_indices=(2, 3))
    project.lane_groups[1] = replace(project.lane_groups[1], lanes=2, lane_indices=(1, 2))
    original = project.to_dict()
    alternative = optimize(project, SearchSettings(
        method="Akçelik · búsqueda directa", fixed_cycle=True, max_cycle=120,
    ))[0]
    assert project.to_dict() == original
    assert alternative.plan.phases[-1].end_s == pytest.approx(120)
    for phase in alternative.plan.phases:
        assert phase.green_s >= project.minimum_green_s
        assert phase.effective_green_s == pytest.approx(phase.green_s - 1)
        assert phase.effective_source == "loss"
    assert evaluate_scenario(alternative).total_entering_volume_veh_h == 7580


def test_real_sumo_study_report_and_archived_run(legacy_project, tmp_path):
    from threading import Event

    from hcnet.domain.scenarios import baseline_key, baseline_snapshot
    from hcnet.io.project import export_study_tex
    from hcnet.simulation.options import DEFAULT_FLEET, SimulationOptions, locate_sumo
    from hcnet.simulation.results import unpack
    from hcnet.simulation.runner import simulate

    binaries = locate_sumo()
    if not binaries:
        pytest.skip("requiere SUMO y netconvert")
    project = _complete_three_phase_program(legacy_project, confirm_loss=True)
    observation = simulate(
        project, SimulationOptions(duration=360, warmup=60, runs=1, seed=42),
        DEFAULT_FLEET, binaries, Event(),
    )
    run = observation["runs"][0]
    expected = sum(row["rate"] for row in observation["demand"]) * 420 / 3600
    assert run["planned"] == round(expected)
    assert 0 < run["arrived"] < run["planned"]
    assert run["metrics"]["Posible bloqueo en cabeza de cola, carril·s"] > 0
    assert len(unpack(run["signal_series"])) == 360
    assert [p["green_s"] for p in observation["program"]["phases"]] == [49, 31, 28]
    assert [p["effective_green_s"] for p in observation["program"]["phases"]] == [48, 30, 27]
    key = baseline_key(project)
    project.studies[key] = {"simulation": observation, "snapshot": baseline_snapshot(project)}
    # El informe de una corrida guardada sigue disponible tras cambiar el programa vigente.
    project.phases = []
    result = export_study_tex(project, key, tmp_path / "estudio.tex").read_text()
    assert "Resultados de microsimulación SUMO" in result
    assert "no hay estimación analítica disponible" in result
    assert "Posible bloqueo" in result
    assert str(run["planned"]) in result
    saved = save_project(project, tmp_path / "corrida.hcnet")
    assert load_project(saved).studies == project.studies
