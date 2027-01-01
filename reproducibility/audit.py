"""Offline, standard-library audit of the r1160 SpectralKRR evidence tables."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def rows(file):
    with (DATA / file).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def expected_links(features):
    """Reconstruct allowed source links from labels, model triggers and polarity."""
    carriers = set("fe fe2 fe3 cu2 ni2 co2 mn2 cr3 ree ff ch iron sulfur copper nickel cobalt electronic vibrational crystalfield chargetransfer ferelated".split())
    skip = set("oh h2o aloh mgoh co3 h3o na k".split())
    for f in features:
        if f["polarity"] != "present" or f["scope"] == "explicitly_unassigned":
            continue
        key = f["entry"], f["uid"], f["record"]
        for label in json.loads(f["labels"]):
            t = label.strip().casefold()
            if t in skip or re.sub("[^a-z0-9]", "", t) in carriers:
                continue
            slug = re.sub("[^a-z0-9]+", "_", t).strip("_") or re.sub(r"\s+", "_", t)
            yield (*key, "attribution:" + slug)
        if f["model"]:
            yield (*key, "model:" + f["model"])


def validate_links(features, members):
    expected = Counter(expected_links(features))
    actual = Counter((r["entry"], r["uid"], r["record"], r["source"]) for r in members)
    check(expected == actual, f"Source mismatch: {sum((expected-actual).values())} missing, "
                              f"{sum((actual-expected).values())} unexpected")


def upper_middle(x):
    return sorted(x)[len(x)//2]


def measure(samples, meta):
    """Measure the endpoint chord peak and qualify it against raw reflectance."""
    axis, values, a, b = samples
    x, y = axis[a:b+1], values[a:b+1]
    ratio, i = max((v/(y[0]+(y[-1]-y[0])*(u-x[0])/(x[-1]-x[0])), j)
                   for j, (u, v) in enumerate(zip(x, y)))
    diff = [l-2*m+r for l, m, r in zip(values, values[1:], values[2:])]
    centre = upper_middle(diff)
    sigma = upper_middle([abs(z-centre) for z in diff])/0.6745/math.sqrt(6)
    med = upper_middle(y) or 1
    floor = max(0.003*abs(med), 3*sigma, 1e-12)
    peaks = []
    for j in range(1, len(y)-1):
        v = y[j]
        if v < max(y[j-1], y[j+1]) or v == y[j-1] == y[j+1]:
            continue
        if v-max(min(y[:j]), min(y[j+1:])) < floor:
            continue
        if peaks and j-peaks[-1] < 3:
            if v > y[peaks[-1]]:
                peaks[-1] = j
        else:
            peaks.append(j)
    tol = float(meta["tolerance_um"])
    if not peaks:
        status = "geometry_unresolved_no_raw_peak"
    elif i in (0, len(x)-1):
        status = "geometry_unresolved_CR_peak_at_endpoint"
    elif min(abs(x[j]-x[i]) for j in peaks) > tol:
        status = "geometry_unresolved_raw_CR_peak_disagreement"
    elif meta["target_um"] and abs(float(meta["target_um"])-x[i]) > tol:
        status = "position_mismatch_review"
    elif ratio-1 < max(0.003, 3*sigma/med):
        status = "noise_level"
    else:
        status = "ok"
    return x[i], status


def peak_results():
    spectra = json.loads((DATA/"spectra.json").read_bytes())
    old = {r["card"]+r["uid"]: float(r["earlier_um"]) for r in rows("peak_protocols.csv")}
    before = after = 0
    status = Counter()
    errors = []
    for f in rows("peak_check.csv"):
        key = f["card"]+f["uid"]
        pos, state = measure(spectra[key], f)
        check(state == f["status"] and abs(pos-float(f["replay_um"])) < 1e-10, key)
        saved = float(f["stored_um"])
        before += abs(old[key]-saved)*1000 > 0.01
        errors.append(abs(pos-saved)*1000)
        after += errors[-1] > 0.01
        status[state] += 1
    return dict(previous_mismatch=before, endpoint_mismatch=after, max_error_nm=max(errors), status=status)


def score(key, links, strict=False):
    accepted = [m for m in links if m["eligible"] == "1"]
    units = {m["unit"] for m in accepted}
    regions = {m["region"] for m in accepted}
    level = 1
    if len(units) >= 2 and (len(regions) >= 2 or key[1].startswith("model:")):
        level = 4 if links[0]["joint"] == "1" and links[0]["competing"] == "0" else 3
    elif len(units) >= 2 or (len(accepted) >= 2 and not strict):
        level = 2
    if any(m["conflict"] == "1" for m in accepted):
        level = 1
    return level, units, accepted


def tabulate(data, features):
    parts = defaultdict(list)
    for r in data:
        parts[r["entry"],r["source"],r["record"]].append(r)
    groups = defaultdict(list)
    empty = 0
    for key, links in sorted(parts.items()):
        level, units, accepted = score(key, links)
        check(all(level == int(r["level"]) for r in links), str(key))
        covered = {m["unit"] for m in accepted if features[key[0],m["uid"]]["unresolved"] == "0"}
        groups[key[:2]].append((key[-1],level,len({m["unit"] for m in links}),
                                len(units),len(covered),score(key, links, True)[0]))
        empty += not units
    out = {}
    for key, records in groups.items():
        best = max(r[1] for r in records)
        out[key] = dict(level=best, strict=max(r[5] for r in records),
                        all_units=tuple((r[0],r[2]) for r in records),
                        eligible=tuple((r[0],r[3]) for r in records),
                        covered=max(r[4] for r in records if r[1] == best))
    return out, len(parts), empty


def audit():
    for name, value in json.loads((HERE/"sha256.json").read_bytes()).items():
        check(hashlib.sha256((DATA/name).read_bytes()).hexdigest() == value, name+" has changed")
    features = {(f["entry"],f["uid"]): f for f in rows("features.csv")}
    links = rows("members.csv")
    validate_links(features.values(), links)
    arms = defaultdict(list)
    for row in rows("arms.csv"):
        arms[row["mode"]].append(row)
    def identity(r, flag):
        return r["entry"],r["uid"],r["record"],r["source"],r["unit"],r[flag]
    check(Counter(identity(r,"eligible") for r in arms["baseline"]) ==
          Counter(identity(r,"semantic_eligible") for r in links), "Baseline links")
    base, n, empty = tabulate(arms.pop("baseline"), features)
    grouped, eligible = set(), set()
    for r in links:
        k = r["entry"],r["uid"]
        grouped.add(k)
        check(features[k]["unresolved"] == r["replay_unresolved"], str(k))
        check(base[k[0],r["source"]]["level"] == int(r["group_level"]), str(k))
        if r["semantic_eligible"] == "1":
            eligible.add(k)
    def counts(keys):
        return [len(keys),sum(int(features[k]["unresolved"]) for k in keys)]
    cross = {level: Counter(min(2,g["covered"]) for g in base.values() if g["level"]==level)
             for level in range(1,5)}
    # Stress-test alternative definitions of coverage, holding ordinal levels fixed.
    records = defaultdict(list)
    for link in links:
        if link["record_level"] == link["group_level"] == "3" and link["semantic_eligible"] == "1":
            records[link["entry"],link["source"],link["record"]].append(link)
    def sensitivity(keep):
        best = defaultdict(int)
        for key, ms in records.items():
            units = {m["unit"] for m in ms if m["replay_unresolved"]=="0" and keep(m)}
            best[key[:2]] = max(best[key[:2]], min(2,len(units)))
        check(len(best)==sum(cross[3].values()),"L3 coverage")
        return Counter(best.values())
    support = "support_on_qualified_record"
    check(sensitivity(lambda r: True)==cross[3], "Coverage counts")
    tests = dict(explicit=sensitivity(lambda r:features[r["entry"],r["uid"]]["explicit"]=="1"),
                 qualified=sensitivity(lambda r:r["observation_state"] in (support,"weak_"+support)),
                 full_support=sensitivity(lambda r:r["observation_state"]==support))
    unresolved = Counter(r["calibration_class"] for r in links
                         if r["semantic_eligible"]=="1" and r["replay_unresolved"]=="1")
    changes = {}
    details = []
    for mode, data in arms.items():
        other, _, _ = tabulate(data, features)
        check(base.keys() == other.keys(), mode)
        diff = {k for k in base if base[k]["level"] != other[k]["level"]}
        check(diff == {k for k in base if base[k]["strict"] != other[k]["strict"]}, mode)
        changes[mode] = dict(groups=len(diff),cards=len({k[0] for k in diff}),
                             raised=sum(other[k]["level"] > base[k]["level"] for k in diff),
                             **{f:sum(base[k][f]!=other[k][f] for k in base) for f in ("all_units","eligible")})
        if mode == "joint":
            history = {(r["entry"],r["source"]):int(r["level"]) for r in rows("historical.csv")}
            check(all(history[k] == g["level"] for k,g in other.items()), "Historical comparison")
            details = [[*k,g["level"],g["covered"],other[k]["level"]] for k,g in sorted(base.items())]
    control = rows("self_control.csv")
    summary = dict(peaks=peak_results(), rows_total_unresolved=counts(features),
                   grouped=counts(grouped), eligible=counts(eligible), memberships=len(links),
                   links_by_eligibility_and_flag=Counter(r["semantic_eligible"]+"/"+r["replay_unresolved"] for r in links),
                   partitions=n,empty_partitions=empty,groups=len(base),
                   levels=Counter(v["level"] for v in base.values()),strict=Counter(v["strict"] for v in base.values()),
                   coverage_0_1_2plus=cross,changes=changes,unresolved_links=unresolved,
                   l3_sensitivity=tests,
                   queries={k:Counter(r[k] for r in control) for k in ("default","test")})
    return summary, details


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups",type=Path,help="Write a new CSV of all group decisions")
    args=parser.parse_args()
    summary, details=audit()
    if args.groups:
        with args.groups.open("x",encoding="utf-8",newline="") as stream:
            w=csv.writer(stream)
            w.writerow(["entry","source","level","covered_units","joint_relaxation_level"])
            w.writerows(details)
    print(json.dumps(summary,indent=2,sort_keys=True))
