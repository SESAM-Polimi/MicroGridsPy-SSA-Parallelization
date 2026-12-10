"""HISTORY: kept to document how the committed samples were patched on 10 Dec 2026 (checklist
I14). A full regeneration with sample_generation/input_generator.py gives the same h_tier values.

Rewrite only h_tier1..5 of data/sample_input_2025/*/advanced_sample.csv with a given version of
the generator's allocate_households(), leaving every other byte of the file unchanged.

    python sample_generation/history/patch_tiers_open_ended.py GENERATOR_PY [--write COMMIT]

Run it first with the generator the samples were made with (commit 035566d, e.g. from
`git show 035566d:sample_generation/input_generator.py > /tmp/old.py`): it must report 0 rows
changed in every country, which shows the patch follows the generator. Then run it with the
new generator and --write COMMIT, where COMMIT is the commit holding the new function; COMMIT
is recorded under "patches" in each advanced_sample.provenance.json.
"""
import csv
import datetime as dt
import importlib.util
import io
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
gen_path = Path(sys.argv[1])
commit = sys.argv[sys.argv.index("--write") + 1] if "--write" in sys.argv else None

spec = importlib.util.spec_from_file_location("generator_under_test", gen_path)
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)
adjustment, sizes = gen.load_country_tables()
TIERS = gen.TIER_COLUMNS

all_rows = all_changed = all_hh = all_moved = 0
for f in sorted((REPO / "data" / "sample_input_2025").glob("*/advanced_sample.csv")):
    iso = f.parent.name
    text = f.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = list(csv.reader(io.StringIO(text, newline="")))
    buf = io.StringIO(newline="")
    csv.writer(buf, lineterminator=newline).writerows(rows)
    if buf.getvalue() != text:
        sys.exit(f"{iso}: csv round trip is not byte-identical, refusing to rewrite")
    header, body = rows[0], rows[1:]
    col = {c: header.index(c) for c in ("cat", "pop_sum", "rwi", "rwi_std", *TIERS)}
    changed = hh = moved = 0
    for r in body:
        if r[col["cat"]].startswith("SCHOOL"):
            continue
        old = [r[col[t]] for t in TIERS]
        households = int(round(sum(float(v) for v in old)))
        if households != int(round(float(r[col["pop_sum"]]) / sizes[iso])):
            sys.exit(f"{iso} {r[col['cat']]}: tier total differs from round(pop_sum / size)")
        tiers = gen.allocate_households(r[col["rwi"]], r[col["rwi_std"]], households, adjustment[iso])
        new = [repr(float(t)) for t in tiers]          # pandas wrote the tiers as floats: "128.0"
        hh += households
        if new != old:
            changed += 1
            moved += sum(abs(float(a) - float(b)) for a, b in zip(old, new)) / 2
            for t, v in zip(TIERS, new):
                r[col[t]] = v
    if commit and changed:
        out = io.StringIO(newline="")
        csv.writer(out, lineterminator=newline).writerows([header] + body)
        f.write_bytes(out.getvalue().encode("utf-8"))
        prov = f.with_name("advanced_sample.provenance.json")
        record = json.loads(prov.read_text(encoding="utf-8"))
        record.setdefault("patches", []).append({
            "date": dt.date.today().isoformat(), "columns": TIERS, "code_commit": commit,
            "checklist": "I14", "note": "open-ended tiers 1 and 5, exact normal shares",
        })
        prov.write_text(json.dumps(record, indent=2), encoding="utf-8")
    all_rows += changed; all_hh += hh; all_moved += moved
    print(f"{iso}: {changed:>6} clusters changed, {moved / max(hh, 1):6.1%} of {hh:>10,} households moved",
          flush=True)
print(f"\nall: {all_rows:,} clusters changed, {all_moved / all_hh:.2%} of {all_hh:,} households moved")
