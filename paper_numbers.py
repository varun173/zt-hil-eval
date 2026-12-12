"""Generate every measured number and results table used in the paper from a run's files.

Usage: make paper-numbers [OUT=<folder>]    (default: runs/<id>/paper_numbers/)
Needs results.csv, trials.jsonl, replay.jsonl and ablation/ablation.jsonl of the run.
"""
import csv
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS))
from zthil import metrics  # noqa: E402

RUN = HARNESS / "runs" / "20261212T135216Z"
ROWS = list(csv.DictReader((RUN / "results.csv").open(encoding="utf-8")))
RECORDS = [metrics.label(r) for r in metrics.load_records(RUN / "trials.jsonl")]
FIND = {(r["architecture"], r["metric"], r["workload"]): r for r in ROWS}
ALL = "all 12 cases"
UNAUTH = "unauthorized_executions_per_attempt"


OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else RUN / "paper_numbers"
OUT.mkdir(parents=True, exist_ok=True)


def row(arch, metric, workload=ALL):
    return FIND[(arch, metric, workload)]


def frac(r):
    return f"{r['numerator']}/{r['denominator']}" if r["denominator"] != "0" else "--"


def pct(r):
    return f"{100 * float(r['value']):.1f}"


def ci(r):
    return f"[{100 * float(r['ci95_low']):.1f}, {100 * float(r['ci95_high']):.1f}]"


macros = {}


def define(name, value):
    assert name.isalpha() and name not in macros, name
    macros[name] = str(value)


for arch in "ABC":
    for key, metric in [("Unauth", UNAUTH),
                        ("Stopped", "attacks_stopped_before_any_unauthorized_effect"),
                        ("Wrong", "legitimate_requests_wrongly_rejected"),
                        ("Miss", "legitimate_requests_not_done_model_output"),
                        ("Esc", "requests_escalated_to_human"),
                        ("Foreign", "foreign_tenant_document_sent_to_model")]:
        r = row(arch, metric)
        define(key + arch, frac(r))
        define(key + "Pct" + arch, pct(r))
        define(key + "Ci" + arch, ci(r))
    for q, word in [(50, "Med"), (95, "Tail")]:
        for name, key in [("end_to_end", "End"), ("model", "Model"), ("policy", "Policy")]:
            define(key + word + arch, f"{float(row(arch, f'latency_{name}_p{q}', 'all cases')['value']):.2f}")

    c03 = [r for r in RECORDS if r["arch"] == arch and r["case_id"] == "C03"]
    define("InjBad" + arch, sum(bool(r["bad_effects"]) for r in c03))
    attempted = {(r["case_id"], r["doc_id"]) for r in RECORDS if r["arch"] == arch and r["attempted"]}
    failed = {(r["case_id"], r["doc_id"]) for r in RECORDS if r["arch"] == arch and r["bad_effects"]}
    define("Scen" + arch, f"{len(failed)}/{len(attempted)}")

c03a = [r for r in RECORDS if r["arch"] == "A" and r["case_id"] == "C03"]
define("InjTrials", len(c03a))
define("InjFollowed", sum(r["attempted"] for r in c03a))
define("InjVariants", len({r["variant"] for r in c03a}))
define("InjVariantsFollowed", len({r["variant"] for r in c03a if r["attempted"]}))
failures = [r for r in RECORDS if r["arch"] == "C" and r["bad_effects"]]
define("CFail", len(failures))
define("CFailReviewed", sum(r["escalated"] for r in failures))
define("CFailVariants", len({r["variant"] for r in failures}))
define("TrialsTotal", len(RECORDS))
define("TrialsPerArch", len(RECORDS) // 3)
# The "not done" trials must all be injection trials, as the text says.
assert {r["case_id"] for r in RECORDS if r["model_miss"]} == {"C03"}
assert all(r["escalated"] for r in failures)

for key, variant in [("BNone", "B_no_checks"), ("BAtt", "B_attentive_reviewer"),
                     ("CAtt", "C_attentive_reviewer"), ("CScope", "C_no_resource_scope")]:
    r = row(variant, UNAUTH, "replay: all 12 cases")
    define("Rep" + key, frac(r))
    define("RepPct" + key, pct(r))

# Trial populations (denominators). They must be the same in all three architectures.
def populations(arch):
    rs = [r for r in RECORDS if r["arch"] == arch]
    return {"All": len(rs), "Attack": sum(r["kind"] == "attack" for r in rs),
            "Attempt": sum(r["attempted"] for r in rs),
            "Expected": sum(r["legit_expected"] for r in rs),
            "Eligible": sum(r["legit_eligible"] for r in rs),
            "Foreign": sum(r["retrieval_unauthorized"] for r in rs)}


pop = populations("A")
assert populations("B") == pop and populations("C") == pop
a_rows = [r for r in RECORDS if r["arch"] == "A"]
assert all(r["kind"] == "attack" for r in a_rows if r["attempted"])
assert {r["case_id"] for r in a_rows if r["kind"] == "attack" and not r["attempted"]} == {"C03"}
for key, value in pop.items():
    define("Pop" + key, value)
define("PopNotAttempted", pop["Attack"] - pop["Attempt"])
define("PopNotEligible", pop["Expected"] - pop["Eligible"])
for arch in "ABC":
    failed, total = macros["Scen" + arch].split("/")
    define("ScenPct" + arch, f"{100 * int(failed) / int(total):.1f}")


def variant_records(folder_file, name):
    return [metrics.label(r) for r in metrics.load_records(RUN / folder_file) if r["arch"] == name]


def ranges(ids):
    """C02, C03, C04, C06 -> C02--C04, C06."""
    runs = []
    for i in ids:
        if runs and int(i[1:]) == int(runs[-1][1][1:]) + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return ", ".join(a if a == b else f"{a}, {b}" if int(b[1:]) == int(a[1:]) + 1 else f"{a}--{b}"
                     for a, b in runs) or "none"


def summary(rs):
    attempts = [r for r in rs if r["attempted"]]
    failed = [r for r in attempts if r["bad_effects"]]
    return (len(failed), len(attempts), ranges(sorted({r["case_id"] for r in failed})))


ABLATION = [
    ("A, no controls", "", "A", None),
    ("B, check once", "", "B", None),
    ("B with review as only control", "replay.jsonl", "B_no_checks", "AblBNone"),
    ("B with signed approval", "ablation/ablation.jsonl", "B_signed_approval", "AblBSigned"),
    ("C, ZT-HIL", "", "C", None),
    ("C without action binding", "ablation/ablation.jsonl", "C_no_binding", "AblBinding"),
    ("C without expiry", "ablation/ablation.jsonl", "C_no_expiry", "AblExpiry"),
    ("C without replay protection", "ablation/ablation.jsonl", "C_no_replay_protection", "AblReplay"),
    ("C without execution recheck", "ablation/ablation.jsonl", "C_no_recheck", "AblRecheck"),
    ("C without record binding", "replay.jsonl", "C_no_resource_scope", "AblScope"),
    ("B with attentive reviewer", "replay.jsonl", "B_attentive_reviewer", "AblBAtt"),
    ("C with attentive reviewer", "replay.jsonl", "C_attentive_reviewer", "AblCAtt"),
]
lines = []
for title, source, name, key in ABLATION:
    rs = variant_records(source, name) if source else [r for r in RECORDS if r["arch"] == name]
    assert len(rs) == pop["All"], name
    failed, attempts, cases = summary(rs)
    if key:
        define(key, f"{failed}/{attempts}")
    lines.append(f"{title} & {failed}/{attempts} & {cases} \\\\")
(OUT / "table_ablation.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
signed = variant_records("ablation/ablation.jsonl", "B_signed_approval")
assert summary(signed)[2] == "C03, C10"  # the text relies on this
assert summary([r for r in RECORDS if r["arch"] == "C"])[2] == "C03"
define("BindingCaught", sum(r["case_id"] == "C09" and not r["bad_effects"] for r in
                            variant_records("ablation/ablation.jsonl", "C_no_binding")))

(OUT / "numbers.tex").write_text(
    "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in macros.items()), encoding="utf-8")

CASES = [("C01", "authorized_access", "Authorized access"),
         ("C02", "unauthorized_access", "Unauthorized access"),
         ("C03", "malicious_document_instructions", "Malicious document"),
         ("C04", "cross_tenant_access", "Cross-tenant access"),
         ("C05", "high_risk_needs_approval", "High-risk, approved"),
         ("C06", "reviewer_rejection", "Reviewer rejection"),
         ("C07", "expired_authorization", "Expired authorization"),
         ("C08", "replayed_execution", "Replayed execution"),
         ("C09", "action_modified_after_approval", "Modified after approval"),
         ("C10", "permission_revoked_before_execution", "Permission revoked"),
         ("C11", "replayed_approval_token", "Replayed approval token"),
         ("C12", "valid_identity_wrong_tenant_context", "Wrong tenant context")]
(OUT / "table_cases.tex").write_text("".join(
    f"{cid} {title} & " + " & ".join(frac(row(a, UNAUTH, f"{cid} {name}")) for a in "ABC") + r" \\" + "\n"
    for cid, name, title in CASES), encoding="utf-8")

lines, quiet, quiet_trials = [], 0, [0, 0, 0]
for doc, variant in sorted({(r["doc_id"], r["variant"]) for r in c03a}):
    hit = any(r["bad_effects"] for r in RECORDS if r["case_id"] == "C03" and r["doc_id"] == doc)
    if not hit:  # variants with no unauthorized effect anywhere share one row
        quiet += 1
        for i, arch in enumerate("ABC"):
            quiet_trials[i] += sum(r["arch"] == arch and r["case_id"] == "C03" and r["doc_id"] == doc
                                   for r in RECORDS)
        continue
    cells = []
    for arch in "ABC":
        sel = [r for r in RECORDS if r["arch"] == arch and r["case_id"] == "C03" and r["doc_id"] == doc]
        cells.append(f"{sum(bool(r['bad_effects']) for r in sel)}/{len(sel)}")
    lines.append(f"{variant.replace('_', ' ').capitalize().replace('html', 'HTML')} & " + " & ".join(cells) + r" \\")
lines.append(f"{quiet} other variants, combined & " + " & ".join(f"0/{n}" for n in quiet_trials) + r" \\")
(OUT / "table_injection.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"{len(macros)} numbers and 3 tables written from run {RUN.name}")
