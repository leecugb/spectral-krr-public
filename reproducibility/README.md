# Offline evidence audit

Use this example to check how measurement rules and attribution choices affect a spectrum review. Each decision is traceable to a record and a feature. The optional CSV exposes the contribution of each source group.

## Run locally

From the repository root, use Python 3.11 or later on a standard CPU. The nine input files occupy about 3.1 MB. This directory uses the Python standard library only. No service, account, network connection or GPU is required.

```sh
cd reproducibility
python -I -B -X utf8 audit.py
python -I -B -X utf8 test_audit.py
python -I -B -X utf8 audit.py --groups groups.csv
```

The first command after `cd` verifies [input digests](sha256.json) and prints a JSON summary. The tests exercise normal decisions and deliberately altered inputs. The last command adds a new UTF-8 CSV. Pick a fresh output name on each run. A nonzero exit code indicates that the audit could not complete. Restore the input bytes, including LF line endings, if verification fails.

## Check the output

The exported file contains 510 rows. Use the pair `entry` and `source` as the key. The `level` column gives the highest support level reached within a record. The `covered_units` column counts distinct structural units with eligible evidence free of unresolved replay flags. The `joint_relaxation_level` column shows the outcome after allowing alternative and unassigned evidence.

Run this command from the same directory after creating the CSV. It counts source groups, groups reaching level 3 and level 3 groups with fewer than two covered units.

```sh
python -I -B -X utf8 -c "import csv; rows=list(csv.DictReader(open('groups.csv', encoding='utf-8'))); l3=[r for r in rows if r['level']=='3']; print(len(rows), len(l3), sum(int(r['covered_units']) < 2 for r in l3))"
```

Expected output is `510 259 97`. Low coverage identifies a need for further measurement review. It does not measure mineral identification accuracy.

## Inputs and interpretation

| Files under [data](data/) | Role |
|---|---|
| `features.csv`, `members.csv` | Feature metadata, model triggers, and expected links from features to sources |
| `arms.csv`, `historical.csv` | Saved comparisons for alternative rules and prior decisions |
| `spectra.json`, `peak_protocols.csv`, `peak_check.csv` | Processed spectral intervals, endpoint definitions and earlier peak checks |
| `self_control.csv` | Query results under default and test settings |
| `goethite_versions.json` | Archived component checks for reviewing a coated goethite example |

Inspect `peaks` for reproducibility and signal quality, `changes` for attribution decisions and `coverage_0_1_2plus` for the distribution of covered units. Repeating a numerical peak position does not establish the quality of that observation.

The audit reconstructs links and support levels from saved inputs. It remeasures endpoint-defined peaks from spectral segments. Expert judgements, structural assignments, historical outputs, model triggers and flags are inputs. To inspect the current card workflow, follow the [workbench instructions](../README.md).

See [LICENSE](../LICENSE), [LICENSE-DATA](../LICENSE-DATA) and [NOTICE](../NOTICE) for terms and source attribution.
