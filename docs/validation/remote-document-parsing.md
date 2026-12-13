# 远程文档解析验证记录

状态：配置加载、受控 HTTP、真实 OXR 冒烟、完整回归和独立代码审查均已有证据；Zotero Desktop 连接、附件读取与本地解析真实摄入已验证。2026-10-28 经用户明确授权，Zotero 附件经真实 OXR 上传的单次联合摄入也已成功。单页合成输入的 `visual.mode=auto` 审计已通过并采用；公开论文全文识别质量仍未验收。

## 配置与命令合同

- `tests/cli/test_remote_document_parsing_docs.py` 从统一说明读取完整 YAML，使用真实 `load_config()` 加载，并检查默认 `parser: local`、两项 profile、timeout 及 `config show` 密钥遮蔽。
- 同一测试以真实 CLI Help 确认 `ingest --pdf-parser [local|remote]` 存在。`tests/integration/test_remote_pdf_ingest.py` 用受控 HTTP 验证 OXR 生产适配器、本地覆盖不改配置、Canonical 元数据与图片，以及已解析在线 Markdown 不会重复上传。
- `tests/integration/test_remote_pdf_visual_resume.py` 用受控 HTTP 验证 auto 审计、always 视觉页块与 Boundary Review、密钥轮换复用、身份变化失效、Warning 重审、质量失败不转向后备 profile、`visual.mode=off` 门禁待审续作和成功采用清理缓存。
- `tests/integration/test_visual_zotero_ingest.py` 在 2026-10-28 补入 Zotero 接缝的远程解析集成测试（详见下节）。
- 2026-10-27 时 Zotero PDF 入口已接入 `--pdf-parser`，但按当时用户要求未运行 Zotero 端到端测试；2026-10-28 的补充结果见下节。

2026-10-27 在集成提交 `f1fd602` 上运行完整相关回归：`pytest -q --no-cov --tb=short -k 'not zotero'`，结果为 542 passed、10 skipped、31 deselected。Zotero 相关测试被明确排除；本次结果不声称所有测试通过。执行主机的完整输出另存于本机 Git 忽略目录 `.scratch/remote-document-parsing/evidence/2026-10-27-remote-parsing-release/tests/full-regression-542-passed.txt`，其他克隆不会包含该文件。

随后独立 Standards/Spec review 发现 OXR 采用结果的 converter 版本在 Canonical provenance 与 Manifest pipeline 中不一致，修复已合入 `42b080c`。修复后相关定向测试为 95 passed、1 skipped；没有因该小修复重复运行全量回归。

## Zotero 接缝与真实摄入（2026-10-28）

在 `de4ee8f` 基线运行 `pytest -q --no-cov --tb=short -k zotero` 得到 31 selected：1 failed、30 passed。失败根因是 `tests/integration/test_visual_zotero_ingest.py` 的 recent 转发 stub 未同步生产循环新增的 `pdf_parser` 关键字，`TypeError` 被生产循环的 `except Exception` 吞掉后 calls 为空、退出码仍为 0。最小修复只扩测试 stub 签名（本次验证分支提交 `2661966`，未合并 main），修复后 31 passed。基线原始输出中的失败栈路径为 `D:\__PaperBase__\tests\...`：它来自 Syncthing 同步的旧 `__pycache__` 字节码路径，不是当前副本；为排除该污染，2026-10-28 在一个临时 detached worktree（`de4ee8f`、干净 `PYTHONPYCACHEPREFIX`、`PYTHONPATH` 指向 worktree 的 `src`）复跑同一命令，结果为 1 failed、30 passed，复跑输出见 `.scratch/remote-document-parsing/evidence/2026-10-28-zotero-ingest-validation/tests/baseline-zotero-tests-at-de4ee8f.txt`。

为真正验证生产远程路径而非 mock 结果，`f0a77e0`（未合并 main）在现有 Zotero 集成测试文件中新增受控 HTTP 集成测试，不 mock 转换入口或 OXR 适配器，覆盖：远程上传且保留 Zotero 元数据；Canonical/Manifest 记录实际 `zotero+oxr:<profile>` 且未知版本记 `unknown`；图片物化到本地 `./assets/` 并使用相对引用；配置默认 local 与 `--pdf-parser` 单次覆盖不写回配置；前项失败顺延后项成功、全链失败停在 `FAILED_RETRYABLE` 且不切回本地；远程候选进入视觉 auto 审查后重复推进不重复上传、成功采用后清理 `.remote-candidate.json`。该测试文件 15 passed，`-k zotero` 36 passed（输出 `2026-10-28-zotero-ingest-validation/tests/final-zotero-tests-36-passed.txt`）；审查修正后本机完整回归 582 passed、10 skipped（输出 `2026-10-28-zotero-ingest-validation/tests/full-regression-582-passed.txt`，均存本机 Git 忽略目录，其他克隆不含）。

2026-10-28 独立 Standards/Spec review 复核该分支 diff：未发现生产改动或越界，7 项验收点均由受控 HTTP 驱动生产 OXR 适配器覆盖；同时修正了本记录的测试计数（35→36）、测试⑤缺少的「待审期间重复推进仍 `BLOCKED` 且不重复上传」反证和测试文件空行，并同步本文与合同文档中「Zotero 未执行端到端」的过期表述。门禁失败路径的占位 converter 与 `_save_incomplete_local_pdf_manifest` 既有行为作为观察项保留，未改生产。

真实环境：Zotero Desktop 10.0 的 local API（`http://127.0.0.1:23119`）可用；条目 `LKUFQXRI`（ORB-SLAM2，DOI `10.1109/TRO.2017.2705103`）的 PDF 附件（9 页、4,187,799 B、sha256 `2b94552a…`）与 `arXiv:1610.06475v2` 字节一致，但首页含 IEEE 版权声明限制再分发，因此首轮未上传任何远程服务。在隔离库副本中以 `parser: local`、`visual.mode: 'off'` 做一次真实摄入：退出码 0、`NORMALIZED`、`pipeline.converter=zotero+markitdown`，Zotero 标题/作者/年份/DOI/摘要保留，无视觉或远程字段。`zotero-mcp-server` 只装入本机项目 `.venv`（0.15.1），`uv.lock` 与仓库依赖未改。

2026-10-28 用户在看到上述版权说明后明确指令“这只是做ocr,不触及版权声明,请你强制执行”，覆盖首轮的保守口径。随后在另一隔离库 `2026-10-28-zotero-ingest-validation/isolated-library-remote`（`parser: remote`、`visual.mode: 'off'`、单个 `oxr-primary` profile 指向 `https://free-oxr.somark.cn/api/v1`、dummy key）以 `ingest --zotero-key LKUFQXRI --pdf-parser remote --no-graph` 补做一次 Zotero 附件 + 真实 OXR 联合摄入：退出码 0、`NORMALIZED`、`pipeline.converter=zotero+oxr:oxr-primary`/`unknown`（Canonical provenance 同值），远程 Markdown 正文 41,717 字符、145 chunks，9 张 PNG 物化到本地 `assets/` 且正文全为 `./assets/...` 相对引用、无本机绝对路径，`.remote-candidate.json` 在成功采用后已清理，`source/source.pdf` 的 sha256 与 Zotero 附件一致。抽查首页、标题/作者/摘要、I–V + REFERENCES 章节标题及 Fig. 1 图注均进入 Markdown；未逐页校对公式、表格与参考文献准确率。该次上传仅限此单次隔离验证，不构成对该 PDF 再分发权利的判断。

同期在 `de4ee8f` 上另做两次真实 OXR Free API 冒烟（输入均为本机合成 PDF，不是 Zotero 附件）：短文本候选 327 字符被 Canonical 门禁拦为 `NEEDS_REVIEW`，但 `.remote-candidate.json` 保留了 `oxr:oxr-primary`/`unknown` 候选；加长合成 PDF 后返回 1,619 字符并被采用为 `NORMALIZED`，Manifest `pipeline` 为 `oxr:oxr-primary`/`unknown`，缓存已清理。这只证明生产远程适配器在该提交上可完成真实解析与采用，不能替代 Zotero 附件上传验证，也不是论文内容质量证据。短文本门禁失败时 Manifest `pipeline` 仍记 `markitdown`/`0.0.1`：该占位来自既有的 `_save_incomplete_local_pdf_manifest`，不代表当次实际运行；按合同，未成功采用时旧 converter 字段不可作为当前解析方式依据，本分支未改该生产行为。

以上真实运行证据在本机 Git 忽略的 `.scratch/remote-document-parsing/evidence/` 下，2026-10-28 整理时按阶段与用途归入两个目录（路径相对该证据根）：`2026-10-28-zotero-ingest-validation/` 的 `tests/`（`baseline-zotero-tests-at-de4ee8f.txt`、`final-zotero-tests-36-passed.txt`、`full-regression-582-passed.txt`、`acceptance-coverage-map.md`）、`reports/`（`validation-summary.md`、`zotero-desktop-report.md`、`remote-ingest-report.md`）、`local-ingest/`、`remote-ingest/`、`zotero-desktop/` 与两个隔离库 `isolated-library-local/`、`isolated-library-remote/`；以及 `2026-10-27-remote-parsing-release/` 的 `tests/`（`full-regression-542-passed.txt`、`pre-push-regression-546-passed.txt`）、`code-reviews/`、`oxr-api-smoke/`、`visual-audit-smoke/`、`public-paper-quality-spotcheck/`。总索引见 `evidence/README.md`。

### Zotero 接缝收尾与可靠性加固（2026-12-13）

- 修复 Canonical 门禁失败时 `_save_incomplete_local_pdf_manifest()` 写入固定占位 `markitdown`/`0.0.1` 的问题，改为记录实际转换器名称与版本。
- 修复 `_ingest_from_zotero` 在 `persist_canonical_paper()` 正式落盘之后，外层 `except Exception` 仍可能误降级为纯元数据导入而覆盖 PDF 全文正文的问题；同步将 Zotero 查重改为 `closing(PaperRegistry(...))` 安全释放连接。
- 在 `tests/integration/test_visual_zotero_ingest.py` 补齐离线受控 HTTP 集成测试，覆盖门禁失败真实 converter 记录、落盘前后外层异常隔离（原缺口 G3）、Zotero 远程视觉 warning/boundary-review/`--accept-visual-warnings` 闭环（原缺口 G4），以及 `--zotero-recent` 混合 PDF 与纯元数据并透传 `--pdf-parser remote` 刷新全文索引的端到端链路（原缺口 G5）；`-k zotero` 实测 40 passed（该文件 19 passed）。

## 真实 API 冒烟

2026-10-27 共四个真实 OXR Free API 解析场景，均只配置 `https://free-oxr.somark.cn/api/v1`；未调用付费 API、未自动添加其他服务。

- **合成 PDF，`visual.mode=off`：** 一页输入经过 Canonical 门禁进入 `NORMALIZED`；候选保留公式、HTML 表格与本地化 PNG。此项证明合成路径可采用，不作为论文质量证据。
- **公开 PDF，`visual.mode=off`，旧缓存实现前：** [arXiv:2608.28698](https://arxiv.org/abs/2608.28698)（18 页、约 1.77 MB、CC BY 4.0）返回 63,894 字符候选与 13 个可解码图像，因 `references_unparseable` 进入 `NEEDS_REVIEW`。当时未保存候选正文，无法据那次运行抽查页面。
- **合成 PDF，`visual.mode=auto`：** OXR 候选生成自动审计任务包，Agent Host 将单页判为单栏且通过，CLI 写入 `NORMALIZED`，PNG 位于本地。用相同摄入命令续作时，`parseWithOxr` sentinel 与 `urlopen` 计数均为 0，没有第二次 HTTP 请求。该次运行基于修复前 `f1fd602`，Canonical frontmatter converter version 为 `1.0.0`，Manifest pipeline version 为 `unknown`；不把该旧产物说成由 `42b080c` 生成。后续离线定向测试验证修复后新产物两处均为 `unknown`，没有再次上传或改写旧产物。
- **同一公开 PDF，`visual.mode=off`，候选缓存实现后：** 再次为检查缓存后的候选保留而调用一次；这不是自动重试或顺延。输出仍因 APA/作者年份参考文献格式未满足编号门禁而进入 `NEEDS_REVIEW`。抽查 page_num 0–1 的双栏顺序、page_num 3 的公式、page_num 4 的表格、page_num 5 的图像资产，以及 page_num 8–9 的引用顺序。发现页 1–2 的 `ex-`/`pensive` 跨页断词未合并且插入了脚注/图内容，Pfitzmann 2022 参考文献跨栏拆成两段；Formula 2、Table 1 表头及抽查数值与原页一致，PNG 可本地打开。主代理独立复核了 Formula 2 与 Table 1 数值。

最后一次缓存调用保留了候选，但全文仍未成为 Canonical；这些代表页抽查不等于全文校对、准确率基准或质量通过。其他页及全部引用关系仍未完成逐项核对。

公开样本来源为 [arXiv:2608.28698](https://arxiv.org/abs/2608.28698)，其来源页许可链接为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。OXR Free API 当前公开文档说明单文件最大 10 MB、每次最多 20 页，并提示请求排队且不保证稳定性，参见 [SoMark OXR Free API 文档](https://docs.somark.ai/api-reference/oxr/index#free-api) 和 [OXR 官方仓库](https://github.com/SoMarkAI/OXR)。免费 API 的边界不套用于 SoMark 商业服务或其他自建实例。

真实请求输入、隔离库、Manifest 与图片，以及单页 auto smoke 的任务和结果，保存在执行机器 Git 忽略的 `.scratch/remote-document-parsing/evidence/2026-10-27-remote-parsing-release/oxr-api-smoke/` 与 `.scratch/remote-document-parsing/evidence/2026-10-27-remote-parsing-release/visual-audit-smoke/`。这些原始证据不会随仓库克隆，也没有把 PDF、论文正文、响应正文、图片或密钥加入本仓库；本记录仅留事实摘要。

## 尚待确认

- Zotero 附件 + 真实 OXR 仅在 2026-10-28 做过单篇单次、`visual.mode=off` 的隔离联合摄入，未做全文内容质量验收（上述 G3/G4/G5 缺口已在 2026-12-13 由离线受控 HTTP 集成测试补齐，不包含真实 Zotero 视觉端到端重跑）。
- 真实公开论文的全文结构和公式质量；此前未保存候选，不能由当前摘要补推。
- 更多代表性论文的视觉与内容质量评估；单页 auto smoke 不能代表全文或其他文档格式。
