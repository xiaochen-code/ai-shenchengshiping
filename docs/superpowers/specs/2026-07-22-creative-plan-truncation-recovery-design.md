# 创意方案截断恢复设计

## 目标

避免 8 镜头结构化创意方案因 1600 token 输出上限而在 JSON 字符串中途截断，并在模型偶发返回同类截断结果时安全恢复。

## 设计

- 新增独立配置 `openai_creative_plan_max_output_tokens`，默认值为 3000；仅 `CreativePlan` 使用，不改变产品分析和其他 GPT 调用的 1600 token 上限，也不改变 `Storyboard` 的 4000 token 上限。
- `OpenAIProvider.structured()` 调用 `CreativePlan` 时，若 SDK 抛出的 Pydantic `ValidationError` 明确包含 `EOF while parsing`，立即在同一次工作流阶段中重试一次。
- 其他校验错误不重试；第二次仍截断则原样抛出并让任务失败，防止无上限调用和重复计费。
- 不修改 Seedance 请求、任务状态机或前端页面。

## 验收

- CreativePlan 请求使用 3000 tokens。
- Storyboard 仍使用 4000 tokens，其他结构化请求仍使用 1600 tokens。
- CreativePlan 首次 EOF 截断、第二次成功时，阶段正常完成且总调用数为 2。
- 非 EOF ValidationError 不重试；连续两次 EOF 只调用 2 次并失败。

