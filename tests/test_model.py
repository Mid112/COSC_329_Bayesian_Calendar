from dataclasses import replace
from itertools import product

import numpy as np
import pytest

from study_planner.demo import sample_profile
from study_planner.domain import Preferences
from study_planner.model import STATES, build_model, evaluate_actions, horizon_for


def best(rows):
    return max(rows, key=lambda r: r["expected_utility"])["action"]


@pytest.mark.parametrize("action", ["rest", "light", "intense"])
def test_all_cpt_columns_are_distributions_and_network_has_ten_nodes(action):
    model = build_model(action)
    assert len(model.nodes) == 10
    assert model.check_model()
    for cpd in model.get_cpds():
        cells = cpd.get_values()
        assert np.isfinite(cells).all()
        assert ((cells >= 0) & (cells <= 1)).all()
        np.testing.assert_allclose(cells.sum(axis=0), 1, atol=1e-12)


@pytest.mark.parametrize(
    "mastery,difficulty,stress,days,expected",
    [
        ("low", "hard", "low", 4, "intense"),
        ("medium", "easy", "low", 10, "light"),
        ("high", "easy", "high", 4, "rest"),
        (None, "easy", "low", 4, "light"),
        (None, "hard", "low", 4, "intense"),
    ],
)
def test_student_scenarios_select_all_three_actions(mastery, difficulty, stress, days, expected):
    exam = sample_profile(mastery, difficulty, stress, days).exams[0]
    assert best(evaluate_actions(exam, stress, days)) == expected


def test_stress_alone_can_change_decision(profile):
    assert best(evaluate_actions(profile.exams[0], "low", 4)) == "intense"
    assert best(evaluate_actions(profile.exams[0], "high", 4)) == "rest"


def test_time_to_exam_alone_can_change_decision():
    exam = sample_profile("medium", "easy", "low", 4).exams[0]
    assert best(evaluate_actions(exam, "low", 4)) == "intense"
    assert best(evaluate_actions(exam, "low", 10)) == "light"


def test_personal_stress_preferences_change_decision(profile):
    rows = evaluate_actions(
        profile.exams[0], "low", 4, Preferences(medium_stress_cost=100, high_stress_cost=250)
    )
    assert best(rows) == "rest"


def test_mastery_monotonically_increases_pass_probability(profile):
    results = []
    for mastery in ("low", "medium", "high"):
        exam = replace(
            profile.exams[0],
            concepts=tuple(replace(c, mastery=mastery) for c in profile.exams[0].concepts),
        )
        results.append(evaluate_actions(exam, "low", 4))
    for action_index in range(3):
        assert all(
            results[i][action_index]["pass_probability"]
            < results[i + 1][action_index]["pass_probability"]
            for i in range(2)
        )


def test_partial_evidence_uses_joint_inference_and_utility_is_reproducible(profile):
    exam = replace(
        profile.exams[0],
        concepts=tuple(
            replace(c, mastery=None if i != 1 else "medium")
            for i, c in enumerate(profile.exams[0].concepts)
        ),
    )
    for row in evaluate_actions(exam, "medium", 4):
        model = build_model(row["action"])
        # Independent enumeration of latent mastery states and outcome CPT cells.
        expected = {
            (success, stress): 0.0
            for success, stress in product(STATES["ExamSuccess"], STATES["PostStress"])
        }
        for m1, m3 in product(STATES["M1"], STATES["M3"]):
            weight = model.get_cpds("M1").get_value(M1=m1, D1="hard") * model.get_cpds(
                "M3"
            ).get_value(M3=m3, D3="hard")
            for success, stress in expected:
                ps = model.get_cpds("PostStress").get_value(
                    PostStress=stress, Stress="medium", Horizon="soon"
                )
                po = model.get_cpds("ExamSuccess").get_value(
                    D1="hard",
                    D2="hard",
                    D3="hard",
                    M1=m1,
                    M2="medium",
                    M3=m3,
                    Horizon="soon",
                    PostStress=stress,
                    ExamSuccess=success,
                )
                expected[success, stress] += weight * ps * po
        assert "M1" not in row["evidence"] and row["evidence"]["M2"] == "medium"
        for cell in row["joint_distribution"]:
            assert cell["probability"] == pytest.approx(
                expected[cell["exam_success"], cell["post_stress"]], abs=1e-12
            )
        assert sum(c["probability"] for c in row["joint_distribution"]) == pytest.approx(1)
        medium = sum(
            c["probability"] for c in row["joint_distribution"] if c["post_stress"] == "medium"
        )
        independently_computed_eu = (
            100 * row["pass_probability"]
            - 12 * medium
            - 40 * row["high_stress_probability"]
            - 3 * row["hours"]
        )
        assert row["expected_utility"] == pytest.approx(independently_computed_eu)


@pytest.mark.parametrize(
    "days,expected", [(0, "urgent"), (2, "urgent"), (3, "soon"), (7, "soon"), (8, "early")]
)
def test_horizon_boundaries(days, expected):
    assert horizon_for(days) == expected


def test_negative_horizon_rejected():
    with pytest.raises(ValueError):
        horizon_for(-1)
