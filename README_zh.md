# SpectralKRR

[English](README.md) · [贡献指南](CONTRIBUTING.md) · [来源与署名](NOTICE)

SpectralKRR 是一个本地反射光谱解析与复核工作台。它把吸收带的几何形态、专家原句和物理解释放在同一条证据链上，帮助分析者判断某段光谱支持什么解释，还需要观察哪些伴随特征。

## 从一条伊利石光谱开始

在项目根目录使用 PowerShell 和 Python 3.11 或更高版本。核心计算依赖 NumPy 和 SciPy。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

以下命令用随附的 USGS 记录和匹配的波长轴离线运行。参数 `--no-semantic` 关闭外部文本检索，解析卡上保存的专家语义仍然参与查询。指定的输出文件会被覆盖。

```powershell
$data = 'usgs_splib07/ASCIIdata/ASCIIdata_splib07a'
.\.venv\Scripts\python.exe -I -B -X utf8 knowledge_guided_parse.py `
  --no-semantic --sensor ASDNG --measurement AREF `
  --axis "$data/splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt" `
  --record "$data/ChapterM_Minerals/splib07a_Illite_IMt-1.a_ASDNGb_AREF.txt" `
  --out illite-review.json
```

查看评估范围，并取出解析卡 026 的 F002。

```powershell
$q = (Get-Content -Raw -Encoding UTF8 illite-review.json | ConvertFrom-Json).checked_reference_query
$q | Format-List library_revision, assessed_intervals, accepted_count, H_state
$q.candidates | Where-Object { $_.entry -eq 'Illite IMt-1' -and $_.uid -eq 'F002' } |
  Format-List entry, uid, reference_center_um, target_center_um, accepted, reason
```

本版示例评估 68 个区间，返回 32 个邻近候选，默认通过数为 0。F002 的参照中心和实测中心都在 **1.155 µm**。原因码 `constraints_not_declared` 表明当前协议缺少验收条件。仅凭中心重合，还无法确认该特征的成因。

## 复核一条解释

1. **查几何与语义。** 在 415 张解析卡的「几何要点」里，只有勾选「指纹可用」的几何特征及其对应行的专家语义进入参照集。初始快照包含 1,599 对。未勾选表示不参与匹配，不能据此推断该吸收不存在。
2. **查观测。** [区间查询](checked_spectrum_query.py)记录传感器、测量方式、光谱覆盖和带形是否可比。[Clark 规则](clark_rules.py)检查观测证据的限制。
3. **查成因。** [Hunt 规则](hunt_rules.py)和[黏土红外推理](clay_ir_reasoning.py)评估可能的载体、伴随特征与竞争解释。区间匹配不会自动确认成因或写回专家裁定。

在 `checked_reference_query` 中查看 `review_trace` 和 `counts` 了解排除原因，在 `candidates` 中对照样本、特征编号、端点和专家原句。`H_state` 表示成因假设的评估状态。

## 使用自己的数据

将波长（µm，递增）和反射率（小数）按两列保存为 `spectrum.txt`，用空格或逗号分隔。删除表头、序号和其他列。按实际数据填写仪器及测量方式，未知时省略相应参数。

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 knowledge_guided_parse.py `
  --xy spectrum.txt --sensor ASDNG --measurement AREF --no-semantic --out review.json
```

## 打开本地工作台

安装依赖后运行以下命令，再打开[解析卡目录](http://127.0.0.1:8765/index.html)。

```powershell
.\START_LOCAL.cmd
```

仅查看时无需保存。保存会修改本地知识库，请提前备份。解析卡、`sample_parse_library.json` 与 `parse_review_ledger.csv` 应保持同一版本。`source_revision` 记录知识来源版本，本地修订从 0 开始。按 Ctrl+C 停止服务。

## 复算证据与判定

[离线复算指南](reproducibility/README.md)提供九个输入文件的说明、运行命令和预期输出。只用 Python 标准库即可重测端点峰位、比较归属规则并按来源组导出判定。

## 测试与数据来源

```powershell
.\.venv\Scripts\python.exe -I -B -X utf8 -m unittest discover -s tests
```

[光谱库适配器](spectral_skill_integration.py)的可选依赖见 [requirements-skills.txt](requirements-skills.txt)。本仓库附带 USGS 的部分 ASCII 记录与波长轴。完整外部库需自行配置。`config/` 与 `reports/` 下随附的模型参数、语义映射和只读证据供运行时使用，请保留。

代码采用 [Apache-2.0](LICENSE)，派生数据采用 [CC BY 4.0](LICENSE-DATA)。第三方材料的来源和署名见 [NOTICE](NOTICE)。
