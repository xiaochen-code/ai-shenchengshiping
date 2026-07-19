# 批量视频生成功能：Codex 交接说明

> 交接日期：2026-07-19
>
> 项目目录：`/Users/juzhi/Documents/ai视频`
>
> GitHub：`https://github.com/xiaochen-code/ai-shenchengshiping`
>
> 当前结论：**设计已确认，第一阶段实施计划已写好，但业务代码尚未开始修改。**

## 1. 用户最终目标

在现有单条产品视频工作流上增加批量能力，面向数百个产品和 SKU：

1. 支持标准 Excel/CSV 产品目录，后续支持自由格式 Word/Excel 视频需求。
2. 图片可来自手工上传、按 SKU 命名的 ZIP、表格显式文件名或 HTTPS URL。
3. 同系列不同颜色、型号必须拆成具体 SKU，视频任务最终绑定具体 SKU。
4. 匹配使用 SQL 精确匹配、Qdrant 召回、规则排除和大模型证据复核。
5. 匹配结果分为自动通过、待人工确认、未匹配。
6. 支持全部或勾选启动、批次预算、默认并发 2、暂停恢复、重试和 CSV 导出。
7. 保持现有 15 秒、10 阶段单条工作流、后端预算拦截、租约恢复和提交幂等不变。

## 2. 已确认设计与阶段边界

设计文档：

`/Users/juzhi/Documents/ai视频/docs/superpowers/specs/2026-07-19-batch-video-generation-design.md`

功能拆成三个顺序验收阶段：

### 阶段 1：产品目录与图片导入

- 产品系列 `product_families`。
- 具体 SKU 继续使用并扩展 `products`。
- SKU/平台编码/旧编码别名 `product_aliases`。
- CSV/XLSX 标准模板与逐行错误隔离。
- 手工图片、ZIP 图片、显式文件名和 HTTPS 图片。
- 旧产品无损迁移，绝不自动编造 SKU。

### 阶段 2：批次解析、匹配与审核

- 标准文件和自由格式 Word/Excel 解析。
- SQL SKU/别名精确匹配。
- Qdrant Top 5 候选召回。
- 颜色、型号、品牌、规格硬冲突排除。
- 大模型只做候选证据复核，不直接决定 SKU。
- 自动通过、人工确认、未匹配三级结果和审核页面。

### 阶段 3：批次调度与结果

- 选择部分或全部有效条目启动。
- 单条预算和批次预算校验。
- 全局及批次并发控制，默认 2。
- `batch_item` 与现有 `run` 一对一幂等绑定。
- 暂停、恢复、失败重试、结果导出和重启恢复。

## 3. 当前准确进度

### 已完成

1. 完整设计已由用户确认。
2. 设计文档已提交到本地 Git：
   - commit：`e21b932a7c2db3902cd75c6d0a4fd9d890d2c90a`
   - message：`docs: design batch video generation`
3. 第一阶段详细 TDD 实施计划已经生成：
   - `/Users/juzhi/Documents/ai视频/docs/superpowers/plans/2026-07-19-batch-video-catalog-import.md`
4. 计划拆成 7 个任务、45 个可勾选步骤，包含测试先行、精确文件路径、预期失败、最小实现、验证命令和分段提交。
5. 已检查计划中没有 `TBD`、`TODO` 或省略号式实现占位符，Markdown 代码围栏成对。
6. 当前未修改项目的基线验证结果：
   - `.venv/bin/ruff check src tests`：通过。
   - `.venv/bin/pytest -q`：`29 passed, 1 skipped, 1 warning`。
   - 唯一警告是 Starlette `TestClient` 关于 `httpx` 的弃用提醒，不是当前功能失败。

### 尚未完成

1. 尚未修改任何业务源码、测试、配置或模板。
2. 尚未执行第一阶段 Task 1 的 RED 测试。
3. 尚未创建隔离 worktree。
4. 第一阶段实施计划仍是未跟踪文件，尚未提交。
5. 阶段 2 和阶段 3 还没有详细实施计划。
6. 本地设计提交 `e21b932` 尚未推送；远端 `origin/main` 仍在 `68821a9`。

当前准确位置：

```text
设计确认完成
  -> 第一阶段实施计划完成
  -> 等待建立安全开发工作区
  -> 尚未进入测试 RED
  -> 尚未写生产代码
```

## 4. 当前 Git 状态

```text
当前分支：codex/three-stage-prompts
当前 HEAD：e21b932a7c2db3902cd75c6d0a4fd9d890d2c90a
远端主分支：origin/main = 68821a9
远端地址：https://github.com/xiaochen-code/ai-shenchengshiping.git
```

交接文档创建前没有已跟踪源码差异，只有这些未跟踪内容：

```text
.DS_Store
.superpowers/
docs/superpowers/plans/2026-07-19-batch-video-catalog-import.md
github_upload_handoff.zip
```

本交接文件创建后也会显示为未跟踪文件。

严禁误提交：

- `.DS_Store`
- `.superpowers/`
- `github_upload_handoff.zip`
- `.env`
- `data/`
- 数据库、用户素材、图片 ZIP、输出视频和其他生成物

## 5. 第一阶段实施计划内容

计划文件：

`/Users/juzhi/Documents/ai视频/docs/superpowers/plans/2026-07-19-batch-video-catalog-import.md`

七个任务如下：

1. 增加可重复执行的产品目录数据库迁移。
2. 增加产品系列、SKU、别名、快照和仓库接口。
3. 增加标准 CSV/XLSX 解析器和 XLSX 模板下载。
4. 统一手工、ZIP、HTTPS 图片校验与安全导入。
5. 增加逐行隔离、可重复执行的产品目录导入服务及持久化报告。
6. 增加产品批量导入页面、路由和 SKU 元数据展示。
7. 更新文档、Git 排除项并运行完整离线验收。

每个任务必须按以下顺序执行：

```text
先写测试
-> 运行并看到预期失败
-> 写最小生产代码
-> 运行测试变绿
-> 运行相关回归/Ruff
-> 再提交该任务
```

不要一次性复制计划里的全部生产代码后再补测试。

## 6. 已识别困难点与解决方案

### 困难 1：范围太大，无法安全一次完成

产品入库、文档解析、Qdrant、LLM 复核、审核 UI、预算和并发调度彼此关联，一次修改会让回归难以定位。

解决：严格拆成三个阶段。阶段 1 完整通过后再写阶段 2 详细计划；阶段 2 验收后再进入阶段 3。

### 困难 2：旧产品没有 SKU，迁移不能破坏历史任务

解决：采用加法迁移：

- 保留原 `product_id`、分析、图片、确认状态和历史运行。
- 为旧产品建立同名系列。
- 旧产品 `sku` 保持 `NULL`，页面显示“待补 SKU”。
- 旧产品继续支持原有单条生成，但不能参与 SKU 精确匹配。
- 新建产品必须填写真实 SKU。

### 困难 3：SKU 和别名可能产生歧义

解决：SKU 和别名共用同一个规范化标识空间：

- 使用 NFKC，并统一大小写、空格、下划线和连字符。
- SKU 唯一、别名唯一。
- 别名不能占用其他产品 SKU，新 SKU 不能占用其他产品别名。
- 别名校验与 SKU upsert 放在同一事务，冲突时整行回滚。

### 困难 4：系列共享事实会影响已确认 SKU

系列共用卖点或禁用声明变化后，系列下的 SKU 不能继续静默使用旧确认状态。

解决：系列保存共享卖点和禁用声明；共享事实变化时相关 SKU 的确认失效，需要重新人工确认。产品快照同时带上系列事实。

### 困难 5：ZIP 路径穿越和压缩炸弹

解决：读取文件内容前检查全部 `ZipInfo`：

- 拒绝绝对路径、`..`、反斜杠路径和符号链接。
- 限制 ZIP 500 MB、解压后 1 GB、最多 2000 文件、单图 20 MB。
- 只接受可由 Pillow 解码的 PNG/JPEG/WebP。
- 支持 `<SKU>.<ext>`、`<SKU>__<order>.<ext>` 和表格显式 ZIP 路径。
- 不任意落地解压，直接受限读取并写入受控数据目录。

### 困难 6：远程图片存在 SSRF 和 DNS rebinding

只在请求前检查 DNS 不够，因为域名可能在检查后解析到内网。

计划中的解决方案：

- 只接受 HTTPS，每次请求和重定向都重新验证。
- 拒绝回环、内网、链路本地、保留、多播、未指定和云元数据地址。
- DNS 校验后把请求固定到已验证的公网 IP。
- 保留原域名作为 HTTP `Host` 和 TLS SNI。
- 禁用环境代理和连接复用，避免绕过固定目标。
- 限制重定向、超时、`Content-Length` 和实际流式响应大小。

这一实现尚未进入生产代码。必须先用测试证明私网 URL 在请求前被拒绝，重定向到私网也被拒绝。

### 困难 7：一行失败不能拖垮全部导入

解决：

- 文件级损坏或 ZIP 级非法属于整体错误。
- CSV/XLSX 单行错误只产生该行 issue。
- SKU/别名冲突只回滚该行。
- 图片失败不回滚合法元数据，但产品保持缺图、不可启动。
- 导入报告保存到 `data/catalog-imports/<import_id>/report.json`。
- 同 SKU 重复导入执行更新；图片按 SHA-256 确定性命名并去重。

### 困难 8：保持当前单条工作流稳定

阶段 1 只扩展产品目录层，不改变 `runs`、`stages`、Worker、服务商模型、15 秒约束和媒体验收；每个任务包含现有 Web/Workflow 回归测试。

## 7. 下一位 Codex 的执行步骤

### 第一步：先读文件，不直接写代码

完整阅读：

1. `docs/superpowers/specs/2026-07-19-batch-video-generation-design.md`
2. `docs/superpowers/plans/2026-07-19-batch-video-catalog-import.md`
3. 当前仓库中的 `AGENTS.md` 或会话级指令

重新检查：

```bash
git status --short
git branch --show-current
git log -3 --oneline --decorate
```

### 第二步：处理 worktree 和未跟踪计划

当前目录不是已确认的隔离 worktree，而且实施计划未跟踪。不要先创建 worktree，再发现新工作区里没有计划。

安全顺序：

1. 询问小陈是否允许先把“实施计划 + 本交接文档”作为纯文档提交。
2. 获得确认后，只暂存这两个 Markdown，禁止 `git add .`。
3. 创建或切换到 `codex/batch-video-catalog-import` 隔离 worktree/分支。
4. 在隔离工作区重新运行基线测试。

如果小陈不允许提交文档，先询问是否直接在当前分支实施；不要丢弃未跟踪计划。

### 第三步：从 Task 1 的 RED 开始

严格从数据库迁移测试开始：

```bash
.venv/bin/pytest tests/unit/test_catalog_schema.py -q
```

第一次必须因为目录表/字段不存在而失败。确认失败原因正确后，才修改 `schema.sql` 和 `db.py`。

### 第四步：逐任务推进

按计划 Task 1 到 Task 7 顺序执行。每个任务完成时：

1. 运行任务指定测试。
2. 运行相关回归和 Ruff。
3. 检查 `git diff --check` 与 `git status --short`。
4. 只提交任务列出的源码、测试和必要配置。
5. 不提交本地素材或产物。

### 第五步：第一阶段最终验收

```bash
.venv/bin/ruff check src tests
.venv/bin/pytest -q
.venv/bin/video-director doctor
git status --short
git diff --check
```

没有以上命令的新鲜成功输出，不能声称第一阶段完成。

### 第六步：再写后续计划

阶段 1 通过后创建：

`docs/superpowers/plans/2026-07-19-batch-video-matching-review.md`

覆盖自由格式 Word/Excel、Qdrant、SQL 精确匹配、硬冲突规则、LLM 证据复核、置信度、人工选择和审核 UI。

阶段 2 通过后创建：

`docs/superpowers/plans/2026-07-19-batch-video-orchestration.md`

覆盖批次预算、全局/批次并发、run 绑定、全部/勾选启动、暂停恢复、失败重试、CSV 导出和故障恢复。

## 8. 不要做的事情

- 不要把“实施计划已完成”误报成“批量功能已完成”。
- 不要跳过测试 RED，直接复制计划中的生产代码。
- 不要修改现有单条视频生成阶段的业务语义。
- 不要在阶段 1 引入 Qdrant、`batch_items` 或并发调度器。
- 不要自动发布 TikTok，它明确不属于当前版本。
- 不要用向量库代替 SQL 产品事实库。
- 不要自动生成旧 SKU。
- 不要让缺图、未确认或低置信度条目创建付费任务。
- 不要提交 `.env`、密钥、数据库、用户图片、ZIP、视频、缓存或 `.superpowers/`。
- 不要使用 `git add .`。
- 不要推送或创建 PR，除非小陈再次明确授权。

## 9. 给下一位 Codex 的一句话任务说明

> 继续执行已确认的批量视频生成设计：先安全处理未跟踪的第一阶段计划和 worktree，再严格按 `2026-07-19-batch-video-catalog-import.md` 从 Task 1 的失败测试开始，用 TDD 完成产品系列、SKU、别名、CSV/XLSX 和安全图片导入；保持现有单条工作流不变，阶段 1 完整验收后再规划匹配审核与批次调度。
