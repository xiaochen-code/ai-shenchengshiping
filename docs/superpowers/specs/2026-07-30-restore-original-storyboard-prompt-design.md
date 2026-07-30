# 恢复原始连续分镜提示词设计

## 目标

将连续分镜与 Seedance 提示词链路完整恢复到提交 `ffbba04` 时的运行行为，撤销以下三个实现提交带来的功能：

- `b70198a feat: add storyboard visual constraint fields`
- `f554d37 feat: update continuous storyboard prompt`
- `bab38c1 feat: send storyboard constraints to Seedance`

本次回退的目的是移除新增提示词实验，不承诺消除 Seedance 的随机成片审核失败。

## 运行行为

回退后：

1. `STORYBOARD_INSTRUCTIONS` 恢复为 `ffbba04` 中的原始版本，不再以“根据这张画板，帮我生成15秒的分镜头……”开头。
2. `StoryboardDraft` 不再要求 GPT 输出 `negative_prompt` 和 `forbidden_visuals`。
3. 分镜规范化流程不再保存上述两个字段。
4. Seedance 可读提示词不再包含：
   - `【负面提示词】`
   - `【禁止出现画面】`
5. 编译器的默认与紧凑字符预算恢复到修改前数值。
6. 产品事实限制、人物资产、固定规则、镜头 1–2 不出现产品、马来语对白和 1900 字限制保持原样。

## 数据与兼容性

- 不删除产品、人物资产、历史任务、成片或失败记录。
- 不修改 `.env`、API Key、Seedance 模型、分辨率或时长。
- 已经生成的 `storyboard.json` 和 `seedance-prompt.txt` 保持原样，仅新任务使用回退后的逻辑。
- 不自动重试任何失败任务，避免新增付费调用。

## 实施方式

在隔离功能分支中，按提交逆序撤销三个实现提交的代码与测试改动。设计文档和实施计划继续保留，作为变更记录。

由于主工作区存在用户未提交文件，实施不得覆盖、暂存或修改这些文件。完成后将功能分支安全合并回 `main`，再重启现有 Web 与 Worker 服务。

## 验证

验证必须全部使用本地测试和模拟 Provider，不调用 OpenAI 或 Seedance：

1. 单元测试证明分镜模型不再要求两个新增字段。
2. 提示词测试证明原始连续分镜指令已恢复。
3. 编译器测试证明 Seedance 提示词不再含两种新增标签，且仍不超过 1900 字。
4. E2E 模拟流程通过。
5. 完整 `pytest` 通过。
6. 合并并重启后，`GET /runs/new` 返回 HTTP 200。

## 验收标准

- 新任务完全不生成或提交两个新增约束字段。
- 原有产品事实限制和固定视频规则没有被误删。
- 历史数据与用户未提交文件保持不变。
- 不产生任何付费 API 调用。
