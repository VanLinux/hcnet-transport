"""Indicadores por muestreo de la interacción en carriles de varias fases."""

from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET


class SharedLaneSamples:
    """Usa el orden de vehículos detenido y el estado del enlace de cada giro."""

    def __init__(self, demand_file: Path, network, check) -> None:  # noqa: ANN001
        phases = defaultdict(set)
        self.links = defaultdict(dict)
        for (edge, destination, lane), (phase, _) in network.links.items():
            key = f"{edge}_{lane}"
            phases[key].add(phase)
            self.links[key][destination] = network.link_indices[edge, destination, lane]
        self.shared = {lane for lane, numbers in phases.items() if len(numbers) > 1}
        self.branch = {lane.rsplit("_", 1)[0][1:]: info[0] for lane, info in network.lanes.items()}
        self.origins = {lane.rsplit("_", 1)[0] for lane in self.shared}
        self.turns = {}
        self.exits = set()
        self.previous = {}
        self.current = {}
        self.waiting = defaultdict(list)
        self.discharge = Counter()
        self.changes = 0
        self.possible_blocking = 0
        if not self.shared:
            return
        routes = {}
        with demand_file.open("rb") as stream:
            elements = ET.iterparse(stream, events=("start", "end"))
            _, root = next(elements)
            for event, element in elements:
                if event != "end":
                    continue
                check()
                if element.tag == "route":
                    origin, destination = element.attrib["edges"].split()
                    if origin in self.origins:
                        routes[element.attrib["id"]] = (origin, destination)
                elif element.tag == "vehicle" and element.attrib["route"] in routes:
                    self.turns[element.attrib["id"]] = routes[element.attrib["route"]]
                root.clear()

    def observe(
        self, vehicle: dict, index: int, state: str, *, queue_extent: float, length: float,
    ) -> None:
        identifier = vehicle["id"]
        turning = self.turns.get(identifier)
        if turning is None:
            return
        origin, destination = turning
        lane = vehicle.get("lane", "")
        edge = lane.rsplit("_", 1)[0]
        if edge == destination and identifier not in self.exits:
            self.exits.add(identifier)
            if index > 0:
                self.discharge[self.branch[origin[1:]], self.branch[destination[1:]]] += 1
        if edge != origin:
            return
        self.current[identifier] = lane
        previous = self.previous.get(identifier)
        if previous and previous != lane and (lane in self.shared or previous in self.shared):
            self.changes += 1
        connection = self.links[lane].get(destination) if lane in self.shared else None
        if connection is None or float(vehicle["speed"]) >= 0.1 or queue_extent <= 0:
            return
        position = float(vehicle["pos"])
        if length - position <= queue_extent + 0.1:
            self.waiting[lane].append((position, state[connection]))

    def finish_second(self) -> None:
        for vehicles in self.waiting.values():
            if len(vehicles) < 2:
                continue
            vehicles.sort(reverse=True)
            if vehicles[0][1] in "rR" and any(state in "gG" for _, state in vehicles[1:]):
                self.possible_blocking += 1
        self.waiting.clear()
        self.previous, self.current = self.current, {}

    def metrics(self) -> dict[str, float]:
        if not self.shared:
            return {}
        return {
            "Posible bloqueo en cabeza de cola, carril·s": self.possible_blocking,
            "Cambios de carril observados en accesos compartidos": self.changes,
            **{
                f"Descarga simulada {source} → {destination}, veh": count
                for (source, destination), count in sorted(self.discharge.items())
            },
        }
