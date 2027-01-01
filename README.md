# SpectralKRR

[中文说明](README_zh.md) · [Contributing](CONTRIBUTING.md) · [Data sources](NOTICE)

SpectralKRR is a local workbench for interpreting reflectance spectra. It links the geometry of a feature to the expert statement on the same reference card. Use it to inspect what a measured interval supports, compare physical explanations and identify which observations are still missing.

## Try one illite spectrum

Run these PowerShell commands from the project root with Python 3.11 or later. The core tools use NumPy and SciPy.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Pair the included USGS record with its instrument wavelength axis. The `--no-semantic` option turns off external text retrieval. Stored expert statements remain available. The command replaces the file specified by `--out`.

```powershell
$data = 'usgs_splib07/ASCIIdata/ASCIIdata_splib07a'
.\.venv\Scripts\python.exe -I -B -X utf8 knowledge_guided_parse.py `
  --no-semantic --sensor ASDNG --measurement AREF `
  --axis "$data/splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt" `
  --record "$data/ChapterM_Minerals/splib07a_Illite_IMt-1.a_ASDNGb_AREF.txt" `
  --out illite-review.json
```

Inspect the decision for feature F002 on card 026.

```powershell
$q = (Get-Content -Raw -Encoding UTF8 illite-review.json | ConvertFrom-Json).checked_reference_query
$q | Format-List library_revision, assessed_intervals, accepted_count, H_state
$q.candidates | Where-Object { $_.entry -eq 'Illite IMt-1' -and $_.uid -eq 'F002' } |
  Format-List entry, uid, reference_center_um, target_center_um, accepted, reason
```

The example assesses 68 intervals, returns 32 nearby candidates and accepts zero matches by default. Both centres for F002 are **1.155 µm**. The reason `constraints_not_declared` indicates that the protocol lacks acceptance criteria. Agreement in position alone leaves the physical origin open.

## Follow the evidence

1. **Start with the card.** Only rows selected under **几何要点 → 指纹可用** supply a reference fingerprint and its paired expert statement. The initial collection contains 1,599 such pairs across 415 cards. An unchecked row says nothing about whether the feature is physically absent.
2. **Check the observation.** The [interval query](checked_spectrum_query.py) checks sensor, measurement type, coverage and geometry. [Clark rules](clark_rules.py) constrain how the observation can be interpreted.
3. **Review the mechanism.** [Hunt rules](hunt_rules.py) and [clay infrared reasoning](clay_ir_reasoning.py) check possible carriers, companion features and competing explanations. A query leaves expert adjudication and the stored library unchanged.

Under `checked_reference_query`, inspect `review_trace` and `counts` for exclusions. Review `candidates` for the record, feature ID, geometry and expert wording. Read `H_state` to see whether the mechanism has been evaluated.

## Analyse your own spectrum

Use two numeric columns in `spectrum.txt`, increasing wavelength in µm and fractional reflectance. Separate values with whitespace or commas. Remove headers, row numbers and metadata. Replace the example sensor and measurement type with the actual values. Omit either flag when unknown.

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 knowledge_guided_parse.py `
  --xy spectrum.txt --sensor ASDNG --measurement AREF --no-semantic --out review.json
```

## Review a card locally

After setup, launch the service and open the [card index](http://127.0.0.1:8765/index.html).

```powershell
.\START_LOCAL.cmd
```

You can inspect a card without saving. Back up the working copy before saving edits. Keep the cards, `sample_parse_library.json` and `parse_review_ledger.csv` together at the same revision. The snapshot records its origin in `source_revision`. Local edits start at revision 0. Stop the service with Ctrl+C.

## Reproduce the evidence checks

The [offline audit](reproducibility/README.md) uses nine bundled inputs and the Python standard library. Recompute endpoint peaks, compare attribution rules and export decisions by source group.

## Tests and data

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 -m unittest discover -s tests
```

Optional [spectral library adapters](spectral_skill_integration.py) use [requirements-skills.txt](requirements-skills.txt). Selected USGS ASCII records and axes are included. Configure full external libraries separately. Keep the bundled model parameters, semantic mappings and read-only evidence under `config/` and `reports/` in place.

Code is licensed under [Apache-2.0](LICENSE). Derived data are licensed under [CC BY 4.0](LICENSE-DATA). See [NOTICE](NOTICE) for third-party sources and attribution.
