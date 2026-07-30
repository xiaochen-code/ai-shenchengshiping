# Seedance 受控安全提示词设计

## 背景

真实任务 `cgt-20260730151321-hf49k` 已成功创建并进入生成流程，最终由火山方舟返回
`OutputVideoSensitiveContentDetected`，且未返回 `video_url`。这说明需要降低模型输出意外画面的概率，
但不能通过更换 API Key、重复提交或增加未公开的 API 参数解决。

火山方舟当前公开的创建视频任务 API 以 `content` 中的文本和参考素材作为输入，没有公开
Seedance 2.0 Mini 专用的 `negative_prompt` 请求字段，也没有公布一份可直接照抄的完整负面词黑名单。
因此本设计把受控安全约束编译进现有文本提示词，不向请求 JSON 添加未公开字段。

参考：

- [Doubao Seedance 2.0 系列提示词指南](https://www.volcengine.com/docs/82379/2222480?lang=zh)
- [创建视频生成任务 API](https://api.volcengine.com/api-docs/view?action=CreateContentsGenerationsTasks&serviceCode=ark&version=2024-01-01)
- [查询视频生成任务及错误码](https://api.volcengine.com/api-docs/view?action=GetContentsGenerationsTask&serviceCode=ark&version=2024-01-01)

## 目标

- 保留不可覆盖的全局安全白名单。
- 让现有 GPT 创意调用根据产品和场景选择受控的禁止规则，并主动简化可能有风险的镜头。
- 把“允许画面”“禁止画面”和“安全回退”放在 Seedance 主提示词最前面。
- 保持现有 `@图片1` 私域虚拟成年人物和 `@图片2` 产品原图合同。
- 保持 Seedance 请求只提交一次，提示词不超过 1900 字符。
- GPT 安全输出不合法时停止流程，不提交付费 Seedance 任务。

## 非目标

- 不关闭、绕过或降低火山方舟的内容审核。
- 不保证每次输出都通过审核。
- 不添加 `negative_prompt`、`safety_level` 等未公开的请求字段。
- 不保存或维护一份声称来自火山方舟内部审核器的敏感词库。
- 不在本次自动发起新的付费烟测。
- 不在本次永久关闭视频音频生成。

## 采用方案

采用“系统固定规则 + GPT 受控选择 + GPT 主动改镜头”的混合方案。

系统维护不可删除的基础安全规则。GPT 不自由编写大段敏感词，而是在结构化
`SafetyPlan` 中选择内部规则代码和安全动作代码，同时直接把 8 个镜头概要改写成更简单的安全动作。
本地编译器再把代码映射成中性、明确的中文约束，加入 Seedance 文本。

相比只写固定规则，该方案能按产品场景调整。相比让 GPT 自由生成负面词，该方案避免把大量高风险词汇
原样发送给 Seedance，也避免出现互相矛盾、无法验证或超长的负面提示词。

## 数据模型

新增 `SafetyPlan`，并作为新生成 `CreativePlan` 的必填字段：

```python
SafetyRuleCode = Literal[
    "single_approved_adult",
    "bright_public_setting",
    "reference_outfit_only",
    "medium_or_wide_framing",
    "hands_touch_product_only",
    "empty_background",
    "no_human_contact",
    "no_eating_or_face_proximity",
    "no_hazardous_action",
    "no_generated_text_or_marks",
]

SafeActionCode = Literal[
    "standing_product_demo",
    "tabletop_organizing",
    "hands_only_product_demo",
    "product_still_life",
]

class SafetyPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_action_codes: list[SafeActionCode] = Field(min_length=2, max_length=4)
    forbidden_rule_codes: list[SafetyRuleCode] = Field(min_length=4, max_length=10)
    fallback_action_code: Literal["product_still_life"]
```

规则代码不直接发送给 Seedance。编译器使用本地固定映射生成自然语言安全约束。

为兼容已存在的历史 `creative-plan.json`，工作流读取旧文件时补入完整的系统基础
`SafetyPlan`；新 GPT 输出仍必须包含该字段。历史成品、历史失败记录和已提交任务不修改。

## 固定安全合同

所有新提示词都必须包含以下不可覆盖约束：

- 全片只出现 `@图片1` 这一位已审核入库的虚拟成年人物。
- 人物保持参考图完整日常服装、头巾、年龄段和外观。
- 场景保持明亮、整洁、公开、日常商业广告环境。
- 只使用全景、中景、侧面、肩后或清晰手部操作镜头。
- 人物只接触桌面和 `@图片2` 产品。
- 背景不创建其他人物、镜面人物或人物照片。
- 不生成身体接触、危险动作、物体靠近口鼻或进食动作。
- 不生成新增屏幕文字、字幕、标识、贴纸或水印。
- 无法可靠满足人物动作时，改为产品静物中景。

这些规则是输出画面的创作约束，不是火山方舟审核豁免。

## GPT 数据流

1. `generate_creative_plan` 使用现有 GPT 调用生成 `CreativePlan.safety_plan`。
2. GPT 根据产品使用方式选择规则代码，只能使用 Schema 中允许的代码。
3. GPT 同时把 8 个 `shot_outline.visual` 改写为符合安全计划的单一、可拍动作。
4. `generate_storyboard` 接收完整 `CreativePlan`，必须继续执行安全计划，不得恢复被删除的互动。
5. `compile_seedance_prompt` 合并系统基础规则和 GPT 选择规则，并映射为：
   - `【安全画面白名单】`
   - `【禁止生成画面】`
   - `【安全回退】`
6. 安全区块位于人物、产品、分镜说明之前；随后保持现有 8 镜头、产品事实和素材引用合同。
7. `_seedance_request` 继续只发送 `content`、`duration`、`ratio`、`resolution` 和
   `generate_audio`，不得出现 `negative_prompt`。

## 失败处理

- GPT 返回未知规则代码：Pydantic 校验失败，停止当前 GPT 阶段。
- GPT 缺失新 `SafetyPlan`：新生成流程校验失败，不提交 Seedance。
- 读取历史创意方案缺失 `SafetyPlan`：注入系统基础计划后继续。
- 编译后超过 1900 字符：使用紧凑预算重新编译；仍超长则本地失败。
- 安全规则与用户固定场景冲突：安全规则优先，GPT 将镜头回退为产品静物或桌面展示。
- 方舟仍返回内容审核错误：保留完整错误码，不自动进行付费重试。

## 测试与成功标准

- 模型测试确认 `SafetyPlan` 拒绝未知代码、额外字段、过少或过多规则。
- GPT 提示测试确认创意和分镜阶段都明确要求安全计划与安全改写。
- 兼容测试确认历史 `creative-plan.json` 缺失安全字段时可注入基础计划。
- 编译器测试确认三个安全区块位于分镜前，基础规则不可被 GPT 删除。
- 编译器测试确认 GPT 选择的代码按固定顺序映射，重复规则被去重。
- 长提示词测试确认最终长度不超过 1900 字符。
- 请求测试确认 JSON 中没有 `negative_prompt`，人物资产与产品图顺序保持不变。
- 运行 `ruff check src tests` 和完整 `pytest`。
- 自动测试全部通过后停止；真实付费测试需用户再次明确授权。
