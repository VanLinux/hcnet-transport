"""Traduce una intersección aislada de HCNet a archivos de SUMO."""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from math import cos, floor, isclose, radians, sin
from pathlib import Path
from random import Random
from xml.etree import ElementTree as ET

from hcnet.domain.lane_distribution import distribute_lanes, lane_rates
from hcnet.domain.models import IntersectionProject, MovementInput, SignalOptimizationResult
from hcnet.domain.signals import (
    phase_diagnostics,
    prepare_project,
    program_issues,
    receiving_lane,
    timeline,
)
from hcnet.domain.validation import validate_project
from hcnet.simulation.options import FleetType, SimulationOptions


@dataclass(frozen=True, slots=True)
class Route:
    origin: str
    destination: str
    lanes: tuple[int, ...]
    rate: float
    heavy_share: float
    fractions: tuple[float, ...] = ()


@dataclass(slots=True)
class Network:
    program: SignalOptimizationResult
    routes: list[Route]
    links: dict[tuple[str, str, int], tuple[int, str]]
    lanes: dict[str, tuple[str, int, float]]
    link_indices: dict[tuple[str, str, int], int] = field(default_factory=dict)


def write_xml(path: Path, root: ET.Element) -> None:
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def simulation_program(project: IntersectionProject) -> tuple[
    IntersectionProject, SignalOptimizationResult,
]:
    project, program, _ = _network_inputs(project)
    return project, program


def _network_inputs(project: IntersectionProject) -> tuple[
    IntersectionProject, SignalOptimizationResult, dict[tuple[str, str], dict[int, float]],
]:
    # G es un factor común en el reparto de la fase, independiente del g analítico.
    project = prepare_project(project, analytical=False)
    issues = program_issues(project)
    if issues:
        raise ValueError("SUMO requiere un programa completo. " + "\n".join(issues))
    errors = [
        issue.display(project) for issue in validate_project(project)
        if issue.severity == "error" and issue.field not in {
            "analysis_period_h", "signal_lost_time_s", "initial_queue_delay_s_veh",
            "progression_factor", "upstream_filtering_factor", "incremental_delay_factor",
            "average_vehicle_spacing_m",
        }
    ]
    errors.extend(
        message for severity, message in phase_diagnostics(project, modeled_receiving=True)
        if severity == "error"
    )
    if errors:
        raise ValueError("\n".join(errors))
    program = timeline(project)
    assert program is not None
    allocation = defaultdict(dict)
    for row in distribute_lanes(project, lane_rates(project)):
        allocation[row.group_id, row.destination][row.lane] = row.fraction
    branches = project.active_branches
    if any(
        abs((a.azimuth - b.azimuth + 180) % 360 - 180) < 10 for a, b in combinations(branches, 2)
    ):
        raise ValueError("Los ejes de dos ramales están demasiado próximos para generar la red.")
    for branch in branches:
        groups = [g for g in project.lane_groups if g.origin_branch == branch.code]
        if len({g.approach_length_m for g in groups}) > 1:
            raise ValueError(f"Ramal {branch.code}: define una longitud común para sus carriles.")
        turns = set()
        for i in range(1, branch.inbound_lanes + 1):
            uses = [g for g in groups if i in g.lane_indices]
            if len({(g.free_flow_speed_kmh, g.lane_width_m) for g in uses}) > 1:
                raise ValueError(f"Ramal {branch.code}, carril {i}: geometría contradictoria.")
            for group in uses:
                if not group.movements and len(group.destination_branches) != 1:
                    raise ValueError(f"{group.label}: captura los aforos por destino para simular.")
                for destination in group.destination_branches:
                    key = (i, destination)
                    if key in turns:
                        raise ValueError(
                            f"{group.label}: un giro se asignó dos veces al mismo carril."
                        )
                    turns.add(key)
    return project, program, dict(allocation)


def write_network(project: IntersectionProject, directory: Path) -> Network:
    project, program, allocation = _network_inputs(project)
    branches = project.active_branches
    ids = {branch.code: str(index) for index, branch in enumerate(branches)}
    inbound = {branch.code: branch.inbound_lanes for branch in branches}
    outbound = {branch.code: branch.outbound_lanes for branch in branches}
    nodes, edges, turns = (ET.Element(tag) for tag in ("nodes", "edges", "connections"))
    ET.SubElement(nodes, "node", id="J", x="0", y="0", type="traffic_light")
    lanes = {}
    routes = []
    links = {}
    for branch in branches:
        groups = [g for g in project.lane_groups if g.origin_branch == branch.code]
        length = groups[0].approach_length_m if groups else 150.0
        speed = groups[0].free_flow_speed_kmh / 3.6 if groups else 40 / 3.6
        angle = radians(branch.azimuth)
        # El borde exterior se separa del cruce; el atributo length fija la longitud simulada.
        radius = length + 40
        code = ids[branch.code]
        ET.SubElement(
            nodes,
            "node",
            id=f"n{code}",
            x=str(radius * sin(angle)),
            y=str(radius * cos(angle)),
            type="dead_end",
        )
        edge = ET.SubElement(
            edges,
            "edge",
            {
                "id": f"i{code}",
                "from": f"n{code}",
                "to": "J",
                "length": str(length),
                "numLanes": str(inbound[branch.code]),
                "speed": str(speed),
            },
        )
        ET.SubElement(
            edges,
            "edge",
            {
                "id": f"o{code}",
                "from": "J",
                "to": f"n{code}",
                "length": str(length),
                "numLanes": str(outbound[branch.code]),
                "speed": str(speed),
            },
        )
        for lane in range(1, inbound[branch.code] + 1):
            uses = [g for g in groups if lane in g.lane_indices]
            geometry = {(g.free_flow_speed_kmh, g.lane_width_m) for g in uses}
            if uses:
                lane_speed, width = geometry.pop()
                ET.SubElement(
                    edge, "lane", index=str(lane - 1), speed=str(lane_speed / 3.6), width=str(width)
                )
            lanes[f"i{code}_{lane - 1}"] = (branch.code, lane, length)

        if not groups:
            # Una entrada sin movimientos debe quedar sin giros inferidos por netconvert.
            ET.SubElement(turns, "connection", {"from": f"i{code}"})
        for group in groups:
            movements = [m for m in group.movements if m.enabled]
            if not movements:
                movements = [
                    MovementInput(
                        group.destination_branches[0],
                        group.volume_veh_h,
                        group.peak_hour_factor,
                        group.heavy_vehicles_percent,
                    )
                ]
            for move in movements:
                dest = f"o{ids[move.destination]}"
                route = Route(
                    f"i{code}",
                    dest,
                    group.lane_indices,
                    move.volume / move.phf,
                    move.heavy_percent / 100,
                    tuple(allocation[group.identifier, move.destination][i]
                          for i in group.lane_indices),
                )
                routes.append(route)
                for lane in route.lanes:
                    link = (route.origin, route.destination, lane - 1)
                    links[link] = (
                        group.signal_phase,
                        "g" if move.operation == "Permisivo" else "G",
                    )
                    ET.SubElement(
                        turns,
                        "connection",
                        {
                            "from": route.origin,
                            "to": route.destination,
                            "fromLane": str(lane - 1),
                            "toLane": str(receiving_lane(lane, outbound[move.destination]) - 1),
                        },
                    )
    for name, root in (("nodes", nodes), ("edges", edges), ("turns", turns)):
        write_xml(directory / f"{name}.xml", root)
    return Network(program, routes, links, lanes)


def install_program(path: Path, network: Network) -> None:
    root = ET.parse(path).getroot()
    controllers = root.findall("tlLogic")
    if len(controllers) != 1 or controllers[0].get("id") != "J":
        raise ValueError("La red generada no contiene el semáforo central esperado.")
    controller = controllers[0]
    controller[:] = []
    controller.set("offset", "0")
    indexed = {}
    found = set()
    for c in root.findall("connection"):
        if c.get("tl") != "J":
            continue
        key = (c.attrib["from"], c.attrib["to"], int(c.attrib["fromLane"]))
        index = int(c.attrib["linkIndex"])
        if key not in network.links or index in indexed:
            raise ValueError("SUMO generó conexiones semafóricas distintas de los movimientos.")
        indexed[index] = network.links[key]
        network.link_indices[key] = index
        found.add(key)
    if found != set(network.links) or set(indexed) != set(range(len(indexed))):
        raise ValueError("SUMO no conservó todas las conexiones semafóricas solicitadas.")
    for phase in network.program.phases:
        for duration, signal in (
            (phase.green_s, "green"),
            (phase.yellow_s, "yellow"),
            (phase.all_red_s, "all-red"),
        ):
            if duration == 0:
                continue
            state = "".join(
                ("y" if signal == "yellow" else indexed[i][1])
                if indexed[i][0] == phase.phase_number and signal != "all-red"
                else "r"
                for i in range(len(indexed))
            )
            ET.SubElement(controller, "phase", duration=f"{duration:.9f}", state=state)
    write_xml(path, root)


def write_demand(
    path: Path,
    network: Network,
    options: SimulationOptions,
    fleet: tuple[FleetType, ...],
    seed: int,
) -> int:
    rng = Random(seed)
    root = ET.Element("routes")
    categories = defaultdict(list)
    for i, item in enumerate(fleet):
        if not item.percent:
            continue
        type_id = f"v{i}"
        categories[item.category].append((type_id, item.percent))
        ET.SubElement(
            root,
            "vType",
            id=type_id,
            vClass=item.vclass,
            emissionClass=item.emission_class,
            tau=str(options.tau),
            minGap=str(options.min_gap),
            accel=str(options.accel),
            decel=str(options.decel),
            lcStrategic=str(options.strategic),
        )
    total = options.duration + options.warmup
    expected = [row.rate * total / 3600 for row in network.routes]
    if sum(expected) > 200_000:
        raise ValueError("El periodo y la demanda superan 200 000 vehículos por corrida.")
    counts = [floor(value) for value in expected]
    order = sorted(range(len(counts)), key=lambda i: counts[i] - expected[i])
    for i in order[: round(sum(expected)) - sum(counts)]:
        counts[i] += 1
    vehicles = []
    for i, (route, count) in enumerate(zip(network.routes, counts, strict=True)):
        if count == 0:
            continue
        route_id = f"r{i}"
        ET.SubElement(root, "route", id=route_id, edges=f"{route.origin} {route.destination}")
        # Se mantiene la mezcla pesada de cada movimiento, con redondeo al vehículo más cercano.
        heavy = [True] * round(count * route.heavy_share)
        heavy += [False] * (count - len(heavy))
        rng.shuffle(heavy)
        uniform = 1 / len(route.lanes)
        if not route.fractions or all(isclose(p, uniform, abs_tol=1e-9)
                                      for p in route.fractions):
            departures = [route.lanes[j % len(route.lanes)] for j in range(count)]
        else:
            expected_lanes = [count * fraction for fraction in route.fractions]
            lane_counts = [floor(value) for value in expected_lanes]
            lane_order = sorted(range(len(lane_counts)),
                                key=lambda j: lane_counts[j] - expected_lanes[j])
            for j in lane_order[:count - sum(lane_counts)]:
                lane_counts[j] += 1
            departures = [lane for lane, amount in zip(route.lanes, lane_counts, strict=True)
                          for _ in range(amount)]
            rng.shuffle(departures)
        for j, (is_heavy, lane) in enumerate(zip(heavy, departures, strict=True)):
            types, weights = zip(*categories["pesado" if is_heavy else "ligero"], strict=True)
            type_id = rng.choices(types, weights, k=1)[0]
            depart = (j + rng.random()) * total / count
            vehicles.append((depart, route_id, type_id, lane - 1))
    for i, (depart, route_id, type_id, lane) in enumerate(sorted(vehicles)):
        ET.SubElement(
            root,
            "vehicle",
            id=f"veh{i}",
            route=route_id,
            type=type_id,
            depart=f"{min(depart, total - 0.001):.3f}",
            departLane=str(lane),
        )
    if not vehicles:
        raise ValueError("La demanda y duración no producen vehículos para simular.")
    write_xml(path, root)
    return len(vehicles)
