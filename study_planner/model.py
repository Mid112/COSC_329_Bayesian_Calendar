"""The handcrafted 10-node Bayesian network and exact expected-utility inference.

Actions are external decisions, not chance nodes. Each action instantiates two
outcome CPTs while preserving the same graph, evidence and prior distributions.
All coefficients below are illustrative assumptions, not fitted student data.
"""

from __future__ import annotations

import csv
import math
import warnings
from functools import lru_cache
from itertools import product
from pathlib import Path

import numpy as np
from pgmpy.factors.discrete import TabularCPD

# pgmpy 1.1.2 imports a deprecated alias internally; our code uses current APIs.
with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore",
        message=r"`pgmpy.estimators.StructureScore` is deprecated.*",
        category=FutureWarning,
        module=r"pgmpy.estimators",
    )
    from pgmpy.inference import VariableElimination
    from pgmpy.models import DiscreteBayesianNetwork

from .domain import ACTIONS, Action, Exam, Preferences, choice

STATES = {
    **{f"D{i}": ["easy", "hard"] for i in range(1, 4)},
    **{f"M{i}": ["low", "medium", "high"] for i in range(1, 4)},
    "Stress": ["low", "medium", "high"],
    "Horizon": ["urgent", "soon", "early"],
    "PostStress": ["low", "medium", "high"],
    "ExamSuccess": ["fail", "pass"],
}
MASTERY_LEVEL = {"low": 0.20, "medium": 0.55, "high": 0.90}
FUTURE_BUFFER = {"urgent": 0.0, "soon": 0.12, "early": 0.35}
URGENCY_SHIFT = {"urgent": 0.15, "soon": 0.05, "early": 0.0}
STRESS_PENALTY = {"low": 0.0, "medium": 0.035, "high": 0.10}
# Rows: current stress low, medium, high. Columns: post-stress low, medium, high.
STRESS_TABLES = {
    "rest": ((0.90, 0.09, 0.01), (0.65, 0.30, 0.05), (0.20, 0.60, 0.20)),
    "light": ((0.75, 0.23, 0.02), (0.30, 0.60, 0.10), (0.08, 0.47, 0.45)),
    "intense": ((0.25, 0.60, 0.15), (0.08, 0.47, 0.45), (0.02, 0.18, 0.80)),
}


def horizon_for(days_remaining: int) -> str:
    if days_remaining < 0:
        raise ValueError("Cannot infer a plan for a past exam")
    return "urgent" if days_remaining <= 2 else "soon" if days_remaining <= 7 else "early"


def stress_distribution(action: Action, stress: str, horizon: str) -> list[float]:
    low, medium, high = STRESS_TABLES[action.id][STATES["Stress"].index(stress)]
    shift = URGENCY_SHIFT[horizon]
    return [low * (1 - shift), medium * (1 - shift), high + shift * (low + medium)]


def pass_probability(action: Action, assignment: dict[str, str]) -> float:
    skills = []
    for i in range(1, 4):
        mastery = MASTERY_LEVEL[assignment[f"M{i}"]]
        efficiency = 0.85 if assignment[f"D{i}"] == "hard" else 1.0
        skills.append(mastery + action.learning_gain * efficiency * (1 - mastery))
    prepared = sum(skills) / 3
    prepared += FUTURE_BUFFER[assignment["Horizon"]] * (1 - prepared)
    hard_fraction = sum(assignment[f"D{i}"] == "hard" for i in range(1, 4)) / 3
    threshold = 0.60 + 0.08 * hard_fraction
    logit = 9 * (prepared - threshold - STRESS_PENALTY[assignment["PostStress"]])
    return 1 / (1 + math.exp(-logit))


def conditional_cpd(variable: str, parents: list[str], probabilities) -> TabularCPD:
    columns = [
        probabilities(dict(zip(parents, assignment, strict=True)))
        for assignment in product(*(STATES[p] for p in parents))
    ]
    return TabularCPD(
        variable=variable,
        variable_card=len(STATES[variable]),
        values=np.asarray(columns).T,
        evidence=parents or None,
        evidence_card=[len(STATES[p]) for p in parents] or None,
        state_names={node: STATES[node] for node in [variable, *parents]},
    )


@lru_cache(maxsize=3)
def build_model(action_id: str) -> DiscreteBayesianNetwork:
    choice(action_id, tuple(a.id for a in ACTIONS), "action")
    action = next(a for a in ACTIONS if a.id == action_id)
    success_parents = ["D1", "D2", "D3", "M1", "M2", "M3", "Horizon", "PostStress"]
    edges = [(f"D{i}", f"M{i}") for i in range(1, 4)]
    edges += [("Stress", "PostStress"), ("Horizon", "PostStress")]
    edges += [(parent, "ExamSuccess") for parent in success_parents]
    model = DiscreteBayesianNetwork(edges)
    cpds = [conditional_cpd(f"D{i}", [], lambda _: [0.5, 0.5]) for i in range(1, 4)]
    cpds += [
        conditional_cpd(
            f"M{i}",
            [f"D{i}"],
            lambda a, i=i: [0.15, 0.35, 0.50] if a[f"D{i}"] == "easy" else [0.45, 0.40, 0.15],
        )
        for i in range(1, 4)
    ]
    cpds += [
        conditional_cpd("Stress", [], lambda _: [0.40, 0.40, 0.20]),
        conditional_cpd("Horizon", [], lambda _: [0.20, 0.40, 0.40]),
        conditional_cpd(
            "PostStress",
            ["Stress", "Horizon"],
            lambda a: stress_distribution(action, a["Stress"], a["Horizon"]),
        ),
        conditional_cpd(
            "ExamSuccess",
            success_parents,
            lambda a: [1 - pass_probability(action, a), pass_probability(action, a)],
        ),
    ]
    model.add_cpds(*cpds)
    model.check_model()
    return model


def utility(success: str, stress: str, action: Action, prefs: Preferences) -> float:
    stress_cost = {"low": 0, "medium": prefs.medium_stress_cost, "high": prefs.high_stress_cost}
    return (
        prefs.success_reward * (success == "pass")
        - stress_cost[stress]
        - prefs.hourly_cost * action.hours
    )


def evaluate_actions(
    exam: Exam,
    stress: str,
    days_remaining: int,
    prefs: Preferences | None = None,
) -> list[dict]:
    prefs = prefs or Preferences()
    choice(stress, tuple(STATES["Stress"]), "stress")
    evidence = {"Stress": stress, "Horizon": horizon_for(days_remaining)}
    for i, concept in enumerate(exam.concepts, 1):
        evidence[f"D{i}"] = concept.difficulty
        if concept.mastery is not None:
            evidence[f"M{i}"] = concept.mastery
    results = []
    for action in ACTIONS:
        # This is built-in, exact variable elimination. Missing M nodes are summed out.
        joint = VariableElimination(build_model(action.id)).query(
            variables=["ExamSuccess", "PostStress"],
            evidence=evidence,
            elimination_order="MinFill",
            show_progress=False,
        )
        cells = [
            {
                "exam_success": success,
                "post_stress": post_stress,
                "probability": float(joint.get_value(ExamSuccess=success, PostStress=post_stress)),
                "utility": utility(success, post_stress, action, prefs),
            }
            for success, post_stress in product(STATES["ExamSuccess"], STATES["PostStress"])
        ]
        results.append(
            {
                "action": action.id,
                "label": action.label,
                "hours": action.hours,
                "pass_probability": sum(
                    c["probability"] for c in cells if c["exam_success"] == "pass"
                ),
                "high_stress_probability": sum(
                    c["probability"] for c in cells if c["post_stress"] == "high"
                ),
                "expected_utility": sum(c["probability"] * c["utility"] for c in cells),
                "joint_distribution": cells,
                "evidence": dict(evidence),
            }
        )
    return results


def export_cpts(directory: Path) -> None:
    """Export every cell, including the generated outcome tables, for inspection."""
    directory.mkdir(parents=True, exist_ok=True)
    for action in ACTIONS:
        with (directory / f"{action.id}.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["variable", "parents_json", "state", "probability"])
            import json

            for cpd in build_model(action.id).get_cpds():
                parents = list(cpd.variables[1:])
                for states in product(*(STATES[p] for p in parents)):
                    assignment = dict(zip(parents, states, strict=True))
                    for state in STATES[cpd.variable]:
                        writer.writerow(
                            [
                                cpd.variable,
                                json.dumps(assignment, sort_keys=True),
                                state,
                                cpd.get_value(**assignment, **{cpd.variable: state}),
                            ]
                        )
