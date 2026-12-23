"""CSP over parcel assignments to vehicle, slot and depot reload wave."""

from dataclasses import dataclass
from functools import lru_cache
from math import ceil, isfinite
from time import perf_counter

import numpy as np


TripId = tuple[int, int, int]


@dataclass(frozen=True)
class Parcel:
    id: int
    cell: tuple[int, int]
    earliest: int
    latest: int
    size: int = 1
    kind: str = "standard"


@dataclass(frozen=True)
class Trip:
    vehicle: int
    slot: int
    wave: int
    stops: tuple[tuple[int, int], ...]

    @property
    def id(self) -> TripId:
        return self.vehicle, self.slot, self.wave


@dataclass
class ScheduleResult:
    assignment: dict[int, TripId]
    status: str
    tried: int
    seconds: float


class Timetable:
    """Reserve bays by slot and divide each reservation into separate depot trips."""

    def __init__(self, router, settings, wave_budget=None):
        self.router, self.settings = router, settings
        self.depot = router.instance.start
        self.stops = tuple(router.instance.delivery_stops)
        self.fog = "fog_partial_observability" in router.instance.twists
        # The generator specifies the slot count, not the conversion from
        # OEL entry costs to travel time. Each wave has a fixed travel budget.
        if wave_budget is None:
            round_trips = [self.route_cost((cell,)) for cell in self.stops]
            if not all(map(isfinite, round_trips)):
                raise ValueError("Some delivery stops cannot be served from the depot.")
            wave_budget = ceil(max(round_trips) * 1.20)
        self.wave_budget = wave_budget
        self._cached_route_cost = lru_cache(maxsize=256)(self.route_cost)
        self.patterns = []
        for cell in self.stops:
            alternatives = ((cell, other) for other in self.stops if other != cell)
            feasible = [pattern for pattern in alternatives if self._cached_route_cost(pattern) <= self.wave_budget]
            self.patterns.append(min(feasible, key=self._cached_route_cost, default=(cell,)))

    def route_cost(self, stops):
        points = (self.depot, *stops, self.depot)
        travel = sum(self.router.cost(a, b) for a, b in zip(points, points[1:]))
        # Allow extra time to survey each drop outside the depot's initial view.
        survey = sum(self.fog and max(abs(a - b) for a, b in zip(self.depot, cell)) > 4 for cell in stops)
        gust_buffer = 0
        wind = self.router.twists.wind
        if wind is not None:
            for start, goal in zip(points, points[1:]):
                leg = self.router.leg(start, goal)
                exposures = sum(wind.exposed(cell, move, self.router.world)
                                for cell, move in zip(leg.trajectory or (), leg.plan or ()))
                gust_buffer += ceil(3 * wind.drift_probability * exposures)
        return travel + 4 * survey + gust_buffer

    def trips(self, from_slot=0, unavailable=(), bay_limits=None):
        settings = self.settings
        limits = bay_limits or {}
        for slot in range(from_slot, settings.time_slots):
            rotation = (slot * settings.charging_bays) % settings.fleet_size
            offered = [(rotation + offset) % settings.fleet_size for offset in range(settings.fleet_size)]
            eligible = [vehicle for vehicle in offered if vehicle not in unavailable]
            for vehicle in eligible[:limits.get(slot, settings.charging_bays)]:
                for wave in range(settings.waves_per_slot):
                    pattern = self.patterns[(slot + vehicle + wave) % len(self.patterns)]
                    if self._cached_route_cost(pattern) <= self.wave_budget:
                        yield Trip(vehicle, slot, wave, pattern)


class FleetProblem:
    def __init__(self, timetable, parcels, trips):
        self.timetable = timetable
        self.parcels = {parcel.id: parcel for parcel in parcels}
        self.trips = {trip.id: trip for trip in trips}
        settings = timetable.settings
        self.capacity = settings.vehicle_capacity
        self.domains = {
            pid: [
                trip.id for trip in self.trips.values()
                if parcel.earliest <= trip.slot <= parcel.latest and parcel.cell in trip.stops
                and parcel.size <= self.capacity and (
                    parcel.kind == "standard" or parcel.kind in settings.vehicle_capabilities[trip.vehicle]
                )
            ]
            for pid, parcel in self.parcels.items()
        }
        self.domain_sets = {pid: set(values) for pid, values in self.domains.items()}

    def conflicts(self, assignment):
        loads = {}
        invalid = []
        for pid, trip in assignment.items():
            if trip not in self.domain_sets[pid]:
                invalid.append(pid)
            loads.setdefault(trip, []).append(pid)
        for parcels in loads.values():
            if sum(self.parcels[pid].size for pid in parcels) > self.capacity:
                invalid.extend(parcels)
        return sorted(set(invalid))

    def backtracking(self, limit=30_000):
        """Select the smallest remaining domain and prune over-capacity trips."""
        started = perf_counter()
        loads = dict.fromkeys(self.trips, 0)
        chosen = {}
        tried = 0

        def solve(domains):
            nonlocal tried
            if not domains:
                return dict(chosen)
            pid = min(domains, key=lambda p: (len(domains[p]), self.parcels[p].latest, p))
            size = self.parcels[pid].size
            for trip in sorted(domains[pid], key=lambda t: (-loads[t], t[1], t[2], t[0])):
                if tried >= limit:
                    return None
                tried += 1
                loads[trip] += size
                chosen[pid] = trip
                filtered = {
                    other: [candidate for candidate in values
                            if loads[candidate] + self.parcels[other].size <= self.capacity]
                    for other, values in domains.items() if other != pid
                }
                if all(filtered.values()):
                    result = solve(filtered)
                    if result is not None:
                        return result
                del chosen[pid]
                loads[trip] -= size
            return None

        solution = solve(self.domains)
        status = "SOLVED" if solution is not None else ("LIMIT" if tried >= limit else "INFEASIBLE")
        return ScheduleResult(solution or {}, status, tried, perf_counter() - started)

    def min_conflicts(self, seed, steps=1000, restarts=5):
        """Reduce overloaded trips with random-restart local search."""
        started = perf_counter()
        rng = np.random.default_rng(seed)
        tried = 0
        best = {}
        variables = [pid for pid, domain in self.domains.items() if domain]
        for _ in range(restarts):
            assigned = {pid: self.domains[pid][int(rng.integers(len(self.domains[pid])))] for pid in variables}
            loads = dict.fromkeys(self.trips, 0)
            for pid, trip in assigned.items():
                loads[trip] += self.parcels[pid].size
            tried += len(assigned)
            for iteration in range(steps + 1):
                over = [pid for pid, trip in assigned.items() if loads[trip] > self.capacity]
                if not over:
                    state = "SOLVED" if len(assigned) == len(self.parcels) else "PARTIAL"
                    return ScheduleResult(assigned, state, tried, perf_counter() - started)
                if len(assigned) - len(over) > len(best):
                    best = {pid: trip for pid, trip in assigned.items() if loads[trip] <= self.capacity}
                if iteration == steps:
                    break
                pid = int(rng.choice(over))
                size = self.parcels[pid].size
                loads[assigned[pid]] -= size
                scores = [max(0, loads[trip] + size - self.capacity) - max(0, loads[trip] - self.capacity)
                          for trip in self.domains[pid]]
                tried += len(scores)
                options = [trip for trip, score in zip(self.domains[pid], scores) if score == min(scores)]
                choice = options[int(rng.integers(len(options)))]
                assigned[pid] = choice
                loads[choice] += size
        return ScheduleResult(best, "PARTIAL" if best else "LIMIT", tried, perf_counter() - started)


def make_day(timetable, day, stress=False):
    """Draw parcels from feasible reference loads without exposing the witness to the solver."""
    settings = timetable.settings
    rng = np.random.default_rng(np.random.SeedSequence([timetable.router.instance.seed, day, int(stress)]))
    parcels = []
    booked = list(timetable.trips())
    count = settings.stress_parcels if stress else settings.parcels_per_day
    if count > len(booked) * settings.vehicle_capacity:
        raise ValueError("The configured fleet and horizon cannot carry the specified demand.")
    seats = rng.choice(len(booked) * settings.vehicle_capacity, count, replace=False)
    for pid, seat in enumerate(seats):
        trip = booked[int(seat) // settings.vehicle_capacity]
        classes = settings.vehicle_capabilities[trip.vehicle]
        kind = str(rng.choice(classes)) if pid % 3 == 0 else "standard"
        latest_start = max(0, settings.time_slots - settings.window_width)
        earliest = min(latest_start, max(0, trip.slot - int(rng.integers(settings.window_width))))
        latest = min(settings.time_slots - 1, earliest + settings.window_width - 1)
        cell = trip.stops[int(rng.integers(len(trip.stops)))]
        parcels.append(Parcel(pid, cell, earliest, latest, kind=kind))
    return parcels
