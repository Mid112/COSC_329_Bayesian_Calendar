# Model specification and inference task

This is the one-person version of the assignment: three concepts, ten chance variables, three external decisions, and an explicit utility function. All probabilities and utility weights are handcrafted. Code: [model.py](../study_planner/model.py).

## Variables and graph

| Variable | Meaning | States | Parents |
| --- | --- | --- | --- |
| D1, D2, D3 | Difficulty of each concept | easy, hard | none |
| M1, M2, M3 | Current mastery of each concept | low, medium, high | corresponding Di |
| Stress | Current student stress | low, medium, high | none |
| Horizon | Local calendar days until the exam | urgent: 0–2; soon: 3–7; early: 8+ | none |
| PostStress | Stress after the chosen action | low, medium, high | Stress, Horizon |
| ExamSuccess | Passing the upcoming exam | fail, pass | D1–D3, M1–M3, Horizon, PostStress |

```mermaid
flowchart LR
  D1 --> M1
  D2 --> M2
  D3 --> M3
  D1 --> ExamSuccess
  D2 --> ExamSuccess
  D3 --> ExamSuccess
  M1 --> ExamSuccess
  M2 --> ExamSuccess
  M3 --> ExamSuccess
  Stress --> PostStress
  Horizon --> PostStress
  Horizon --> ExamSuccess
  PostStress --> ExamSuccess
```

The action is a **decision outside the Bayesian network**, not an eleventh random variable. For each candidate action, the same ten-node graph is instantiated with that action's `PostStress` and `ExamSuccess` CPTs. This is a small influence-diagram-style decision calculation with action-specific models; actions are not inferred from observations.

Given action a, the joint distribution factorizes as:

```text
P(D1:3, M1:3, Stress, Horizon, PostStress, ExamSuccess ; a)
  = P(Stress) P(Horizon)
    × Πi [P(Di) P(Mi | Di)]
    × P(PostStress | Stress, Horizon ; a)
    × P(ExamSuccess | D1:3, M1:3, Horizon, PostStress ; a)
```

Difficulty affects the prior distribution of mastery, the learning efficiency of a session, and the exam's readiness threshold. Mastery is assessed separately for each concept. The three concepts have equal exam weight. The dependency from post-session stress to success models a small stress-related performance reduction.

## Root and mastery CPTs

| Distribution | State probabilities, in listed order |
| --- | --- |
| P(Di) | easy 0.50, hard 0.50 |
| P(Stress) | low 0.40, medium 0.40, high 0.20 |
| P(Horizon) | urgent 0.20, soon 0.40, early 0.40 |
| P(Mi \| Di=easy) | low 0.15, medium 0.35, high 0.50 |
| P(Mi \| Di=hard) | low 0.45, medium 0.40, high 0.15 |

These priors encode the assumed greater chance of a mastery gap on a difficult concept. In normal planning, difficulty, current stress and horizon are observed, so their root priors cancel during conditioning. A provided mastery assessment is hard evidence. When mastery is unknown, its complete distribution is retained and summed over by inference.

Concept names map to M1/D1, M2/D2 and M3/D3 in the input order. Low/medium/high are categorical assessments, not raw quiz percentages. The model does not learn these CPTs from data or claim to perform Bayesian parameter learning.

## Action-specific post-stress CPT

Base table before the horizon adjustment:

| Action | Current stress | P(post low) | P(post medium) | P(post high) |
| --- | --- | ---: | ---: | ---: |
| Rest, 0 hours | low | .90 | .09 | .01 |
| Rest | medium | .65 | .30 | .05 |
| Rest | high | .20 | .60 | .20 |
| Light review, 1 hour | low | .75 | .23 | .02 |
| Light review | medium | .30 | .60 | .10 |
| Light review | high | .08 | .47 | .45 |
| Intensive study, 5 hours | low | .25 | .60 | .15 |
| Intensive study | medium | .08 | .47 | .45 |
| Intensive study | high | .02 | .18 | .80 |

Let a row be `(l, m, h)`. A proximity adjustment moves a fraction q of the low/medium mass into high stress:

```text
q = .15 for urgent, .05 for soon, 0 for early
P(PostStress | ...) = [l(1−q), m(1−q), h + q(l+m)]
```

For example, low current stress, an exam in four days, and an intensive action yield `[.2375, .57, .1925]`. This represents greater stress near a deadline while preserving normalization. Rest improves the chance of recovery but does not guarantee low stress.

## Action-specific exam-success CPT

The large CPT has `2³ × 3³ × 3 × 3 = 1,944` parent assignments and two outcome states. Every column is generated deterministically from the following explicitly handcrafted parameters, then materialized as a pgmpy `TabularCPD`.

| Parameter | Values | Interpretation |
| --- | --- | --- |
| Mastery score m | low .20, medium .55, high .90 | Representative readiness for the categorical state |
| Learning gain g | rest 0, light .20, intense .65 | Fraction of remaining mastery gap addressed by the action |
| Difficulty efficiency e | easy 1, hard .85 | Hard concepts improve more slowly |
| Future opportunity b | urgent 0, soon .12, early .35 | Assumed residual opportunity for study before a later exam |
| Stress penalty t | low 0, medium .035, high .10 | Reduction in readiness used in the pass logit |
| Base threshold | .60 | Readiness needed for a typical passing outcome |
| Difficulty threshold adjustment | .08 × fraction of hard concepts | Higher challenge when more concepts are hard |
| Logistic slope | 9 | Smooth sensitivity around the passing threshold |

For each parent assignment and action:

```text
k_i = m_i + g × e_i × (1 − m_i)
r   = (k_1 + k_2 + k_3) / 3
r'  = r + b × (1 − r)
d   = number_of_hard_concepts / 3
z   = 9 × [r' − (.60 + .08d) − t]
P(ExamSuccess=pass | parents; action) = 1 / (1 + exp(−z))
P(ExamSuccess=fail | parents; action) = 1 − P(pass | ...)
```

The latent `Mi` variables describe **current** mastery. `k_i` is an internal CPT construction term for the possible benefit of the action, not a new graph node or an observed mastery update. Every concept receives the same duration-dependent gap reduction, scaled by difficulty. Calendar descriptions list weaker concepts first but do not imply a different modeled time allocation.

The future-opportunity term is an optimistic heuristic for later exams; it is not a promise of future sessions or a multi-step optimal policy. With an urgent exam that buffer disappears, and high stress becomes more likely. Both mechanisms make last-minute cramming less attractive. The utility calculation determines whether extra exam success is worth the action's stress and time.

## Query and built-in inference algorithm

For each action a, query the six-cell joint posterior:

```text
P(ExamSuccess, PostStress |
  D1=d1, D2=d2, D3=d3,
  observed M1/M2/M3,
  Stress=current_stress,
  Horizon=days_category ; a)
```

The actual library call is:

```python
VariableElimination(model).query(
    variables=["ExamSuccess", "PostStress"],
    evidence=evidence,
    elimination_order="MinFill",
    show_progress=False,
)
```

This is pgmpy's built-in exact inference algorithm. It sums over unknown mastery and normalizes the result. The application does not replace inference with conditional rules, MAP estimates, hand-selected thresholds or Monte Carlo approximations. Action scores are calculated from the joint result, preserving the dependency of success on post-session stress. The tests independently enumerate latent mastery assignments and compare every outcome cell against the inference result.

See the official [VariableElimination reference](https://pgmpy.org/api/generated/inference/pgmpy.inference.VariableElimination.html) and [TabularCPD reference](https://pgmpy.org/api/generated/factors/pgmpy.factors.discrete.TabularCPD.html).

## Utility and action selection

With default preferences:

```text
U(s, t, a) = 100 I(s=pass) − C(t) − 3 hours(a)
C(low)=0, C(medium)=12, C(high)=40

EU(a | evidence) = Σs Σt P(s,t | evidence ; a) U(s,t,a)
                = 100 P(pass) − 12 P(medium stress) − 40 P(high stress) − 3 hours(a)
```

Failure contributes zero success reward. Stress and time still have costs when the student fails. Stress costs increase from low to high; all weights are nonnegative. Students can adjust the four weights through the profile's `preferences` object. Both queried variables directly affect the utility.

For the struggling demonstration (`M1=M2=M3=low`, all hard, low stress, soon):

| Action | P(pass) | P(medium stress) | P(high stress) | Hours | EU |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rest | .028833 | .0855 | .0595 | 0 | −.523 |
| Light | .076762 | .2185 | .0690 | 1 | −.706 |
| Intensive | .425531 | .5700 | .1925 | 5 | 13.013 |

The intensive action has the largest expected utility and fits the free calendar interval, so the system creates a five-hour event. Higher mastery causes the success benefit of additional study to saturate; stress and time can then dominate, producing light review or rest.

The scheduler first marks all three actions feasible/infeasible. Rest is always feasible. It selects `argmax EU` among feasible actions; equal scores favor rest, then light, then intensive. Infeasibility comes from existing busy events, availability, the exam start, or the daily study-hour budget. If the unconstrained best action cannot fit, the report explains the fallback.

## Inspecting every CPT

```sh
study-planner export-cpts --output out/cpts
```

Each action CSV contains the variable, a JSON parent assignment, the state and its exact probability. Column order follows `itertools.product` over the declared parent state order, which is the order expected by `TabularCPD`. `model.check_model()` validates every generated model; tests check finiteness, bounds and normalization for every CPT column.
