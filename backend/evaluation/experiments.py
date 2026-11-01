"""The experiments of the evaluation chapter: systems, planned comparisons, result tables.

Systems
-------
A system is a ranking method applied with an embedding model, named
``<method>:<model>`` (``late+rules:main``), plus the TF-IDF baseline
(``tfidf``). Methods: early fusion; late fusion with the skills field scored
by cosine similarity (``late``) or by skill coverage (``coverage``); each
late variant with or without the experience and education penalties
(``+rules``).

Planned comparisons
-------------------
The comparisons are fixed here, before any result is seen, and each answers
one question of the specification. Testing every pair of 21 systems would
mean 210 tests, a family so large that the correction would hide every real
difference; a small family of planned questions keeps the tests powerful.

1. Semantic embeddings against TF-IDF (experiment E1), for both MiniLMs.
2. Late against early fusion (E2), for both MiniLMs.
3. Skill coverage against skill cosine, within late fusion.
4. The rule penalties, on each late variant.
5. The multilingual model against the English one (E4), with early fusion
   and with the best method.
6. The two larger multilingual models against the main one, with the best
   method: whether their slower inference buys accuracy.

"Best method" is the method with the highest mean primary metric (NDCG@10)
on the main model. Choosing it on the same data is a selection step, stated
in the report; it only decides which method the model comparisons use.

Iteration 2
-----------
The error analysis of iteration 1 traced E5's collapse with the rules and
with skill coverage to a scale problem (its similarities all lie in
0.79-0.84). Iteration 2 adds the four late-fusion methods ranked on per-CV
normalized scores (``+norm``, ml/late_fusion.py), with nothing tuned, and
its own family of planned comparisons, fixed here before ranking them:

1. Does normalization change the final configuration of iteration 1
   (late fusion, cosine, rules, main model)?
2. Does it repair the rule penalties on E5?
3. Does it repair skill coverage, on the main model and on E5?
4. Does normalized E5 beat the final configuration of iteration 1?

Step I3 fuses the rankings of the systems that won on different sectors in
iteration 1 with Reciprocal Rank Fusion (evaluation/fusion.py, k = 60, not
tuned): the final configuration, E5 late fusion and TF-IDF, and the two
2-system variants. Its family, also fixed before ranking: each fusion
against the final configuration of iteration 1, and the 3-system fusion
against TF-IDF.

Step I4 adds TF-IDF as a fourth late-fusion field on normalized scores
(ml/hybrid.py), with its weight lam in {0.1, ..., 0.5} chosen by
leave-one-CV-out: each CV is ranked with the lam that is best on the other
CVs (``hybrid-loco:main``). Its family: the hybrid against the final
configuration of iteration 1, against normalized late fusion without the
TF-IDF term, and against TF-IDF alone.

Each step is evaluated apart (``evaluate_iteration2``), so the tables and
tests of iteration 1 are reproduced unchanged.

The primary metric is NDCG@10 (graded, top-heavy, the metric the final
configuration is chosen on); the tests and the Holm correction are run on it.
The other metrics are reported with their confidence intervals, without tests.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

METHODS = ("early", "late", "late+rules", "coverage", "coverage+rules")
MODELS = ("main", "baseline", "mpnet", "e5")
PRIMARY = "NDCG@10"
TABLE_METRICS = ("P@10", "R@10", "MRR@10", "NDCG@10")

METHOD_LABELS = {
    "tfidf": "TF-IDF",
    "early": "Early fusion",
    "late": "Late fusion (cosine)",
    "late+rules": "Late fusion (cosine) + rules",
    "coverage": "Late fusion (coverage)",
    "coverage+rules": "Late fusion (coverage) + rules",
    "rrf-main+e5+tfidf": "RRF: final v1.0 + E5 late + TF-IDF",
    "rrf-main+tfidf": "RRF: final v1.0 + TF-IDF",
    "rrf-main+e5": "RRF: final v1.0 + E5 late",
}
# Shorter names for the table rows, where "fusion" is implied by the caption.
METHOD_SHORT = {
    "tfidf": "TF-IDF",
    "early": "Early",
    "late": "Late (cosine)",
    "late+rules": "Late (cosine) + rules",
    "coverage": "Late (coverage)",
    "coverage+rules": "Late (coverage) + rules",
    "rrf-main+e5+tfidf": "RRF: final v1.0 + E5 late + TF-IDF",
    "rrf-main+tfidf": "RRF: final v1.0 + TF-IDF",
    "rrf-main+e5": "RRF: final v1.0 + E5 late",
}
MODEL_LABELS = {
    "main": "Multilingual MiniLM-L12",
    "baseline": "English MiniLM-L6",
    "mpnet": "Multilingual mpnet-base",
    "e5": "Multilingual E5-base",
}


TUNED = "+tuned"
NORM = "+norm"
ITERATION2_METHODS = ("late+norm", "late+rules+norm", "coverage+norm", "coverage+rules+norm")
FINAL_V1 = "late+rules:main"   # final configuration of iteration 1 (v1.0)

# Step I4: hybrid late fusion + TF-IDF, one system per weight of TF-IDF, and the
# leave-one-CV-out choice among them.
HYBRID_METHODS = tuple(f"hybrid{round(lam * 100)}" for lam in (0.1, 0.2, 0.3, 0.4, 0.5))
HYBRID_LOCO = "hybrid-loco:main"


def hybrid_systems(model: str = "main") -> list[str]:
    return [f"{m}:{model}" for m in HYBRID_METHODS]


def hybrid_lambda(method: str) -> float | None:
    """0.3 for 'hybrid30', None for any other method."""
    if method.startswith("hybrid") and method[6:].isdigit():
        return int(method[6:]) / 100
    return None


# Step I3: rank fusions, named without a model (they mix models), with their sources.
RRF_SYSTEMS = {
    "rrf-main+e5+tfidf": (FINAL_V1, "late:e5", "tfidf"),
    "rrf-main+tfidf": (FINAL_V1, "tfidf"),
    "rrf-main+e5": (FINAL_V1, "late:e5"),
}


def method_label(method: str, short: bool = False) -> str:
    """Label of a method; a learned-weights ('+tuned') or normalized ('+norm') variant says so."""
    labels = METHOD_SHORT if short else METHOD_LABELS
    if method == "hybrid-loco":
        return r"Hybrid + TF-IDF, $\lambda$ by leave-one-CV-out"
    lam = hybrid_lambda(method)
    if lam is not None:
        return rf"Hybrid + TF-IDF, $\lambda = {lam:.1f}$"
    if method.endswith(NORM):
        base = method[: -len(NORM)]
        return f"{labels.get(base, base)}, normalized"
    if method.endswith(TUNED):
        base = method[: -len(TUNED)]
        return f"{labels.get(base, base)}, learned weights"
    return labels.get(method, method)


def system_order(system: str, models: Sequence[str] = MODELS) -> tuple:
    """Table order: tfidf, then each model's methods, a learned variant right after its base."""
    order = {s: i for i, s in enumerate(all_systems(models))}
    method, model = split_system(system)
    tuned = method.endswith(TUNED)
    base = f"{method[: -len(TUNED)]}:{model}" if tuned else system
    return (order.get(base, len(order)), tuned, system)


def all_systems(models: Sequence[str] = MODELS) -> list[str]:
    """tfidf, then the five methods of each model, in table order."""
    return ["tfidf"] + [f"{m}:{a}" for a in models for m in METHODS]


def iteration2_systems(models: Sequence[str] = MODELS) -> list[str]:
    """The systems of iteration 2: the four normalized methods of each model."""
    return [f"{m}:{a}" for a in models for m in ITERATION2_METHODS]


ITERATION2_TABLE_METHODS = ("late", "late+norm", "late+rules", "late+rules+norm",
                            "coverage", "coverage+norm", "coverage+rules", "coverage+rules+norm")


def iteration2_table_systems(models: Sequence[str] = MODELS) -> list[str]:
    """Rows of the iteration 2 table: TF-IDF, then each late method of each model
    followed by its normalized variant, so every pair reads side by side."""
    return ["tfidf"] + [f"{m}:{a}" for a in models for m in ITERATION2_TABLE_METHODS]


def is_iteration1(system: str) -> bool:
    """A system of iteration 1: TF-IDF, a method of METHODS, or its learned-weights variant."""
    method, model = split_system(system)
    if model is None:
        return method == "tfidf"
    base = method[: -len(TUNED)] if method.endswith(TUNED) else method
    return base in METHODS


RRF_TABLE_SYSTEMS = ("tfidf", FINAL_V1, "late:e5", *RRF_SYSTEMS)
HYBRID_TABLE_SYSTEMS = ("tfidf", FINAL_V1, "late+rules+norm:main", *hybrid_systems(), HYBRID_LOCO)


def hybrid_comparisons(available: Sequence[str]) -> list[tuple[str, str, str]]:
    """The planned comparisons of step I4 (A expected to be better), fixed before ranking."""
    family = [
        (HYBRID_LOCO, FINAL_V1, "I4: hybrid + TF-IDF vs final configuration v1.0"),
        (HYBRID_LOCO, "late+rules+norm:main", "I4: TF-IDF term on normalized late fusion"),
        (HYBRID_LOCO, "tfidf", "I4: hybrid + TF-IDF vs TF-IDF"),
    ]
    have = set(available)
    return [(a, b, q) for a, b, q in family if a in have and b in have]


def loco_select(runs: Mapping[str, Mapping[str, Sequence]], qrels: Mapping,
                metric: str = PRIMARY) -> tuple[dict[str, list], dict[str, str]]:
    """Leave-one-CV-out choice among candidate runs (e.g. one per weight).

    For each CV, the system with the best mean metric over the *other*
    evaluated CVs is chosen, and the CV keeps that system's ranking; ties go
    to the earlier system of `runs` (the smaller weight). Returns the
    combined run and the system chosen for each CV.
    """
    from evaluation.metrics import evaluate_run, evaluated_cvs

    if not runs:
        raise ValueError("no run to choose from")
    systems = list(runs)
    cvs, _ = evaluated_cvs(qrels)
    per_cv = {s: evaluate_run(runs[s], qrels) for s in systems}
    totals = {s: sum(per_cv[s][cv][metric] for cv in cvs) for s in systems}
    all_cvs = sorted(set().union(*(set(r) for r in runs.values())))
    chosen, combined = {}, {}
    for cv in all_cvs:
        def held_out_mean(s):
            own = per_cv[s][cv][metric] if cv in cvs else 0.0
            n = len(cvs) - (1 if cv in cvs else 0)
            return (totals[s] - own) / max(n, 1)
        best = max(systems, key=lambda s: (held_out_mean(s), -systems.index(s)))
        chosen[cv] = best
        combined[cv] = list(runs[best][cv])
    return combined, chosen


def rrf_comparisons(available: Sequence[str]) -> list[tuple[str, str, str]]:
    """The planned comparisons of step I3 (A expected to be better), fixed before fusing."""
    family = [
        ("rrf-main+e5+tfidf", FINAL_V1, "I3: RRF final + E5 + TF-IDF vs final configuration v1.0"),
        ("rrf-main+tfidf", FINAL_V1, "I3: RRF final + TF-IDF vs final configuration v1.0"),
        ("rrf-main+e5", FINAL_V1, "I3: RRF final + E5 vs final configuration v1.0"),
        ("rrf-main+e5+tfidf", "tfidf", "I3: RRF final + E5 + TF-IDF vs TF-IDF"),
    ]
    have = set(available)
    return [(a, b, q) for a, b, q in family if a in have and b in have]


def iteration2_comparisons(available: Sequence[str]) -> list[tuple[str, str, str]]:
    """The planned comparisons of iteration 2 (A expected to be better), fixed before ranking."""
    family = [
        ("late+rules+norm:main", FINAL_V1, "I2: normalization, final configuration (main)"),
        ("late+rules+norm:e5", "late+rules:e5", "I2: normalization, rule penalties (E5)"),
        ("coverage+norm:main", "coverage:main", "I2: normalization, skill coverage (main)"),
        ("coverage+norm:e5", "coverage:e5", "I2: normalization, skill coverage (E5)"),
        ("late+rules+norm:e5", FINAL_V1, "I2: normalized E5 vs final configuration v1.0"),
    ]
    have = set(available)
    return [(a, b, q) for a, b, q in family if a in have and b in have]


def split_system(system: str) -> tuple[str, str | None]:
    method, _, model = system.partition(":")
    return method, (model or None)


def system_label(system: str) -> str:
    """'Late fusion (coverage) + rules, Multilingual MiniLM-L12'."""
    method, model = split_system(system)
    label = method_label(method)
    return label if model is None else f"{label}, {MODEL_LABELS.get(model, model)}"


def best_method(means: Mapping[str, Mapping[str, float]], model: str = "main",
                metric: str = PRIMARY) -> str:
    """Method with the highest mean metric for one model (ties: the simpler, earlier method)."""
    candidates = [m for m in METHODS if f"{m}:{model}" in means]
    if not candidates:
        raise ValueError(f"no system of model {model!r} was evaluated")
    return max(candidates, key=lambda m: (means[f"{m}:{model}"][metric], -METHODS.index(m)))


def planned_comparisons(available: Sequence[str], best: str) -> list[tuple[str, str, str]]:
    """The family of tests: (system A, system B, question), A expected to be better.

    Comparisons whose systems were not both evaluated are left out (e.g. the
    larger models before they are pooled), and a comparison listed twice
    (the best method is early fusion) is kept once.
    """
    family = [
        ("early:baseline", "tfidf", "E1: embeddings vs TF-IDF (English model)"),
        ("early:main", "tfidf", "E1: embeddings vs TF-IDF (multilingual model)"),
        ("late:baseline", "early:baseline", "E2: late vs early fusion (English model)"),
        ("late:main", "early:main", "E2: late vs early fusion (multilingual model)"),
        ("coverage:main", "late:main", "E2: skill coverage vs skill cosine"),
        ("late+rules:main", "late:main", "E2: rule penalties on late fusion (cosine)"),
        ("coverage+rules:main", "coverage:main", "E2: rule penalties on late fusion (coverage)"),
        ("early:main", "early:baseline", "E4: multilingual vs English model (early fusion)"),
        (f"{best}:main", f"{best}:baseline", "E4: multilingual vs English model (best method)"),
        (f"{best}:mpnet", f"{best}:main", "E5: larger model, mpnet-base vs MiniLM-L12"),
        (f"{best}:e5", f"{best}:main", "E5: larger model, E5-base vs MiniLM-L12"),
    ]
    # Learned weights against the hand-set weights of the same method, when tuned.
    family += [(s, s.replace(TUNED, ""), "E3: learned vs hand-set late-fusion weights")
               for s in sorted(available) if split_system(s)[0].endswith(TUNED)]
    have = set(available)
    out, seen = [], set()
    for a, b, q in family:
        if a in have and b in have and (a, b) not in seen:
            seen.add((a, b))
            out.append((a, b, q))
    return out


def comparison_key(a: str, b: str) -> str:
    return f"{a} vs {b}"


# ---------------------------------------------------------------- LaTeX
def latex_escape(text: str) -> str:
    """Escape the characters of plain labels that LaTeX treats as special."""
    for a, b in (("&", r"\&"), ("%", r"\%"), ("_", r"\_"), ("#", r"\#"), ("$", r"\$")):
        text = text.replace(a, b)
    return text


def fmt(x: float, digits: int = 3) -> str:
    return f"{x:.{digits}f}"


def fmt_p(p: float) -> str:
    """p-values: three decimals, '<0.001' below that."""
    return "$<$0.001" if p < 0.001 else f"{p:.3f}"


def results_table(summary: Mapping[str, Mapping], systems: Sequence[str],
                  metrics: Sequence[str] = TABLE_METRICS, bold_best: bool = True,
                  caption: str = "Ranking results on the test set",
                  label: str = "tab:results", compact: bool = False) -> str:
    """Booktabs table: one row per system, mean of each metric, best value in bold.

    summary[system] = {"mean": {metric: value}, "ci": {metric: (lo, hi)},
    "judged": judged@10}. The primary metric also shows its 95% interval.
    compact: smaller font and column spacing, and no interval, for a table with many metrics.
    """
    rows = [s for s in systems if s in summary]
    best = {m: max(summary[s]["mean"][m] for s in rows) for m in metrics} if rows else {}
    header = " & ".join([r"\textbf{Method}"] + [rf"\textbf{{{latex_escape(m)}}}" for m in metrics])
    size = [r"  \footnotesize", r"  \setlength{\tabcolsep}{4pt}"] if compact else [r"  \small"]
    lines = [
        r"\begin{table}[H]", r"  \centering", *size,
        rf"  \caption{{{caption}}}", rf"  \label{{{label}}}",
        (r"  \begin{tabularx}{\textwidth}{@{}>{\raggedright\arraybackslash}X" + "c" * len(metrics) + "@{}}"
         if compact else r"  \begin{tabular}{@{}l" + "c" * len(metrics) + "@{}}"),
        r"    \toprule", f"    {header} \\\\", r"    \midrule",
    ]
    unset = object()
    current_model = unset
    for s in rows:
        method, model = split_system(s)
        if model != current_model:
            if current_model is not unset:
                lines.append(r"    \midrule")
            if model is not None:
                ncol = len(metrics) + 1
                lines.append(rf"    \multicolumn{{{ncol}}}{{@{{}}l}}{{\textit{{{MODEL_LABELS.get(model, model)}}}}} \\")
            current_model = model
        cells = [(r"\quad " if model is not None else "") + method_label(method, short=True)]
        for m in metrics:
            v = summary[s]["mean"][m]
            cell = fmt(v)
            if m == PRIMARY and not compact:
                lo, hi = summary[s]["ci"][m]
                cell += rf" {{\scriptsize[{fmt(lo, 2)}, {fmt(hi, 2)}]}}"
            if bold_best and abs(v - best[m]) < 1e-12:
                cell = rf"\textbf{{{fmt(v)}}}" + cell[len(fmt(v)):]
            cells.append(cell)
        lines.append("    " + " & ".join(cells) + r" \\")
    lines += [r"    \bottomrule", r"  \end{tabularx}" if compact else r"  \end{tabular}", r"\end{table}"]
    return "\n".join(lines) + "\n"


def signed(x: float, digits: int = 3) -> str:
    """A signed number in math mode, so the minus sign is a real minus: $-0.062$."""
    return f"${x:+.{digits}f}$"


def comparisons_table(results: Sequence[Mapping], alpha: float = 0.05,
                      caption: str = r"Planned comparisons on NDCG@10 (paired, over CVs)",
                      label: str = "tab:comparisons") -> str:
    """Booktabs table of the planned comparisons: question, mean difference and its
    interval, effect size, raw and Holm-adjusted p-values; significant rows marked."""
    lines = [
        r"\begin{table}[H]", r"  \centering", r"  \small",
        rf"  \caption{{{caption}}}", rf"  \label{{{label}}}",
        r"  \begin{tabularx}{\textwidth}{@{}>{\raggedright\arraybackslash}Xrcrrr@{}}",
        r"    \toprule",
        r"    \textbf{Comparison (A vs B)} & \textbf{$\Delta$} & \textbf{95\% CI} & "
        r"\textbf{$r$} & \textbf{$p$} & \textbf{$p_{\text{Holm}}$} \\", r"    \midrule",
    ]
    for res in results:
        mark = r"$^{*}$" if res["p_holm"] <= alpha else ""
        ci = f"[{signed(res['lo'])}, {signed(res['hi'])}]"
        lines.append(f"    {latex_escape(res['question'])} & {signed(res['mean_diff'])} & {ci} & "
                     f"{signed(res['r'], 2)} & {fmt_p(res['p'])} & {fmt_p(res['p_holm'])}{mark} \\\\")
    lines += [r"    \bottomrule", r"  \end{tabularx}",
              r"  \par\smallskip\raggedright\footnotesize $\Delta$: mean difference A $-$ B over "
              r"the CVs, with its paired bootstrap interval; $r$: rank-biserial correlation "
              rf"(positive when A is better); $^{{*}}$ significant at $\alpha = {alpha}$ after "
              r"Holm correction.",
              r"\end{table}"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the whole evaluation
def evaluate_all(runs: Mapping[str, Mapping[str, Sequence]], qrels: Mapping,
                 n_boot: int | None = None, alpha: float = 0.05) -> dict:
    """Score every run, summarise it, and run the planned comparisons on NDCG@10.

    Returns {"cvs": evaluated CVs, "excluded": CVs without a relevant offer,
    "per_cv": {system: {cv: {metric: value}}}, "summary": {system: {"mean",
    "ci", "judged"}}, "best_method", "comparisons": [...]}. Every system is
    scored on the same CVs, in the same order, so the tests are paired.
    """
    scored = score_runs(runs, qrels, n_boot)
    summary = scored["summary"]
    best = best_method({s: v["mean"] for s, v in summary.items()}) \
        if any(s.endswith(":main") for s in summary) else None
    family = planned_comparisons(list(summary), best or "early")
    results = run_comparisons(scored["per_cv"], scored["cvs"], family, n_boot, alpha)
    return {**scored, "best_method": best, "comparisons": results, "primary": PRIMARY}


def score_runs(runs: Mapping[str, Mapping[str, Sequence]], qrels: Mapping,
               n_boot: int | None = None) -> dict:
    """Per-CV scores and summary (means, bootstrap intervals, judged@k) of every run."""
    from evaluation.metrics import column, evaluate_run, evaluated_cvs, mean_scores, metric_names
    from evaluation.stats import N_BOOT, bootstrap_ci

    n_boot = n_boot or N_BOOT
    cvs, excluded = evaluated_cvs(qrels)
    if not cvs:
        raise ValueError("no CV of the ground truth has a relevant offer")
    names = metric_names()
    per_cv = {s: evaluate_run(run, qrels) for s, run in runs.items()}
    summary = {}
    for s, scores in per_cv.items():
        means = mean_scores(scores)
        summary[s] = {
            "mean": {m: means[m] for m in names},
            "ci": {m: bootstrap_ci(column(scores, m, cvs), n_boot) for m in names},
            "judged": {k: means[f"judged@{k}"] for k in (5, 10)},
        }
    return {"cvs": cvs, "excluded": excluded, "per_cv": per_cv, "summary": summary}


def run_comparisons(per_cv: Mapping, cvs: Sequence[str], family: Sequence[tuple[str, str, str]],
                    n_boot: int | None = None, alpha: float = 0.05) -> list[dict]:
    """Paired tests of a family of comparisons on NDCG@10, Holm-corrected within the family."""
    from evaluation.metrics import column
    from evaluation.stats import N_BOOT, compare, holm

    n_boot = n_boot or N_BOOT
    results = []
    for a, b, question in family:
        res = compare(column(per_cv[a], PRIMARY, cvs), column(per_cv[b], PRIMARY, cvs), n_boot)
        res.update(a=a, b=b, question=question)
        results.append(res)
    adjusted = holm({comparison_key(r["a"], r["b"]): r["p"] for r in results})
    for r in results:
        r["p_holm"] = adjusted[comparison_key(r["a"], r["b"])]
        r["significant"] = r["p_holm"] <= alpha
    return results


def evaluate_iteration2(runs: Mapping[str, Mapping[str, Sequence]], qrels: Mapping,
                        n_boot: int | None = None, alpha: float = 0.05,
                        table: Sequence[str] | None = None, family_of=None) -> dict:
    """Score the runs of one iteration 2 table and test its planned family.

    Defaults to step I2 (normalization): iteration2_table_systems() and
    iteration2_comparisons; step I3 passes RRF_TABLE_SYSTEMS and
    rrf_comparisons. Only the table's systems are scored, so the result does
    not depend on which other runs are present.
    """
    table = iteration2_table_systems() if table is None else table
    family_of = family_of or iteration2_comparisons
    wanted = [s for s in table if s in runs]
    scored = score_runs({s: runs[s] for s in wanted}, qrels, n_boot)
    family = family_of(wanted)
    results = run_comparisons(scored["per_cv"], scored["cvs"], family, n_boot, alpha)
    return {**scored, "systems": wanted, "comparisons": results, "primary": PRIMARY}
