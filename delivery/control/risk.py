"""Learn six binary Bayesian variables from seeded traffic simulations."""

from functools import lru_cache
from itertools import product

import numpy as np


class DeliveryRisk:
    def __init__(self, settings, seed, router, episodes=6000):
        from pgmpy.factors.discrete import TabularCPD
        from pgmpy.inference import VariableElimination
        from pgmpy.models import DiscreteBayesianNetwork

        if episodes < 2000:
            raise ValueError("Train on at least 2,000 simulated deliveries.")
        extra1, extra2 = settings.extra_risk_causes
        self.settings = settings
        self.seed = seed
        self.episodes = episodes
        self.parents = {
            "weather": (), "rush_hour": (), extra1: (), extra2: (),
            "congestion": ("weather", "rush_hour", extra1),
            "delay": ("congestion", "weather", extra1, extra2),
        }
        rng = np.random.default_rng(seed)
        rain, rush, cause1, cause2 = (rng.random(episodes) < p for p in (.25, .35, .23, .20))
        traffic = rng.random(episodes) < (.04 + .34 * rain + .40 * rush + .14 * cause1)
        # Monte Carlo traffic episodes on actual OEL routes. Keep the cheap
        # travel-time simulator separate from the full adversarial day loop.
        routes = [router.leg(router.instance.start, stop) for stop in router.instance.delivery_stops]
        chosen = rng.integers(len(routes), size=episodes)
        nominal = np.array([route.cost for route in routes])[chosen]
        moves = np.array([route.length for route in routes])[chosen]
        detours = rng.binomial(moves, router.instance.slip_probability)
        slip_overrun = detours * nominal / np.maximum(moves, 1) * 0.32
        congestion_overrun = nominal * (0.21 * traffic + 0.06 * rain + 0.07 * cause1 + 0.09 * cause2)
        random_overrun = rng.exponential(0.045 * nominal)
        allowance = nominal * rng.uniform(0.09, 0.40, size=episodes)
        delay = nominal + slip_overrun + congestion_overrun + random_overrun > nominal + allowance
        samples = dict(zip(self.parents, (rain, rush, cause1, cause2, traffic, delay)))
        edges = [(parent, child) for child, parents in self.parents.items() for parent in parents]
        network = DiscreteBayesianNetwork(edges)
        self.cpts = {}
        for node, parents in self.parents.items():
            self.cpts[node] = {}
            for values in product((0, 1), repeat=len(parents)):
                matched = np.ones(episodes, dtype=bool)
                for parent, value in zip(parents, values):
                    matched &= samples[parent] == value
                # A beta(1, 1) prior keeps rare states queryable.
                self.cpts[node][values] = (int(samples[node][matched].sum()) + 1) / (int(matched.sum()) + 2)
            probabilities = np.asarray(list(self.cpts[node].values()))
            network.add_cpds(TabularCPD(node, 2, [1 - probabilities, probabilities],
                                        evidence=list(parents) or None,
                                        evidence_card=[2] * len(parents) or None))
        network.check_model()
        self.inference = VariableElimination(network)
        self._cached_exact = lru_cache(maxsize=256)(self._exact)

    def validate(self, target, evidence):
        if not isinstance(target, str) or target not in self.parents:
            raise ValueError("Choose a variable from the risk network.")
        if not isinstance(evidence, dict) or target in evidence:
            raise ValueError("Evidence must be an object and exclude the queried variable.")
        if any(key not in self.parents or type(value) is not int or value not in (0, 1)
               for key, value in evidence.items()):
            raise ValueError("Evidence uses known variable names and binary integer values.")

    def exact(self, target, evidence):
        self.validate(target, evidence)
        return self._cached_exact(target, tuple(sorted(evidence.items())))

    def _exact(self, target, evidence):
        return float(self.inference.query([target], evidence=dict(evidence), show_progress=False).values[1])

    def reject(self, target, evidence, count, seed):
        """Draw prior samples in topological order and keep those matching evidence."""
        self.validate(target, evidence)
        rng = np.random.default_rng(seed)
        sample = {}
        for node, parents in self.parents.items():
            index = np.zeros(count, dtype=np.int32)
            for parent in parents:
                index = 2 * index + sample[parent]
            chances = np.asarray(list(self.cpts[node].values()))
            sample[node] = rng.random(count) < chances[index]
        accepted = np.ones(count, dtype=bool)
        for node, value in evidence.items():
            accepted &= sample[node] == value
        n = int(accepted.sum())
        return (float(sample[target][accepted].mean()) if n else None, n)

    def corridor(self, world, evidence):
        """Local detectors flag congestion on the east-side north/south artery."""
        calm = self.exact("delay", {**evidence, "congestion": 0})
        busy = self.exact("delay", {**evidence, "congestion": 1})
        rows, cols = np.indices(world.grid.shape)
        busy_corridor = (cols >= world.n // 2) & ((cols <= world.n // 2 + 2) | (rows == world.n // 2))
        return np.where(busy_corridor, busy, calm)

    def multiplier(self, world, evidence):
        return 1 + self.settings.risk_factor * self.corridor(world, evidence)

    def table(self):
        return [
            {"node": node, "parents": ", ".join(f"{parent}={value}" for parent, value in zip(self.parents[node], row)),
             "p_true": probability}
            for node, cpt in self.cpts.items() for row, probability in cpt.items()
        ]
