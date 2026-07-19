# 单条视频预估价展示 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将单条视频的平均预估成本校正为 ¥3.83、预算拦截改为 ¥5.00，并让创建页和任务详情页只展示统一预估价。

**Architecture:** 预算估算继续集中在 `Settings`，用近期实际平均用量替换旧的保守额度；现有 `assert_budget_profile()` 继续在提交前校验。Jinja 模板只消费统一的 `estimated_cost_cny`，不再渲染服务商和阶段费用拆分。

**Tech Stack:** Python 3.12、Pydantic Settings、FastAPI、Jinja2、pytest

## Global Constraints

- 创建页和任务详情页只显示“预估约 ¥3.83/条”。
- 说明文案必须是“按近期平均用量测算，实际以服务商账单为准”。
- 预算上限为 ¥5.00，但不在前端展示。
- 不修改工作流、模型调用或媒体处理逻辑。
- 不提交或推送 Git。

---

### Task 1: 校正预算估算与拦截配置

**Files:**
- Modify: `tests/unit/test_foundation.py`
- Modify: `src/video_director/config.py`
- Modify: `.env`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `Settings.estimated_seedance_cost_cny`、`Settings.estimated_run_cost_cny`、`Settings.assert_budget_profile()`。
- Produces: 默认 Seedance 预估 `3.47`、OpenAI 预估 `0.36`、单条总预估 `3.83`、预算上限 `5.0`。

- [x] **Step 1: 先更新预算测试**

将默认预算测试改为断言：

```python
def test_default_profile_uses_recent_average_and_stays_below_five_yuan(tmp_path: Path) -> None:
    low_cost = settings(tmp_path)
    low_cost.assert_budget_profile()
    assert low_cost.max_run_cost_cny == 5.0
    assert low_cost.openai_cost_allowance_cny == 0.36
    assert low_cost.estimated_seedance_cost_cny == 3.47
    assert low_cost.estimated_run_cost_cny == 3.83
    assert sum(item["cost_cny"] for item in low_cost.cost_breakdown_cny) == pytest.approx(3.83)
```

- [x] **Step 2: 运行测试并确认因旧的 ¥7 配置失败**

Run: `.venv/bin/pytest tests/unit/test_foundation.py::test_default_profile_uses_recent_average_and_stays_below_five_yuan -q`

Expected: FAIL，实际默认值仍为 `max_run_cost_cny=7.0`、`openai_cost_allowance_cny=1.25`、`estimated_run_cost_cny=7.0`。

- [x] **Step 3: 最小修改预算配置**

在 `Settings` 中采用以下默认值和公式：

```python
max_run_cost_cny: float = Field(default=5.0, gt=0)
openai_cost_allowance_cny: float = Field(default=0.36, ge=0)

return round(
    151_078 * (self.seedance_duration_seconds / 15) * 23 / 1_000_000,
    2,
)
```

同步将 `assert_budget_profile()` 的 OpenAI 最低预估改为 `0.36`、预算策略改为 `<= 5.0`，并把错误文案改为“5 元预算策略”。更新估算说明，明确 `151,078 tokens` 来源于近期成功任务的实际平均用量。

- [x] **Step 4: 同步本机和示例环境配置**

只修改以下非敏感配置项，保留 `.env` 中其他内容原样：

```dotenv
MAX_RUN_COST_CNY=5.0
OPENAI_COST_ALLOWANCE_CNY=0.36
```

- [x] **Step 5: 运行预算测试确认通过**

Run: `.venv/bin/pytest tests/unit/test_foundation.py -q`

Expected: PASS。

---

### Task 2: 创建页和任务详情页只显示统一预估价

**Files:**
- Modify: `tests/integration/test_web.py`
- Modify: `src/video_director/templates/run_new.html`
- Modify: `src/video_director/templates/run_detail.html`

**Interfaces:**
- Consumes: `cost_context()` 提供的 `estimated_cost_cny=3.83`。
- Produces: 两个页面各显示一次统一预估价和说明，不显示预算上限、供应商拆分或阶段价格。

- [x] **Step 1: 先更新网页测试**

对创建页和详情页分别增加以下行为断言：

```python
assert page.text.count("预估约 ¥3.83/条") == 1
assert "按近期平均用量测算，实际以服务商账单为准" in page.text
assert "全链路费用拆分" not in page.text
assert "预算上限" not in page.text
assert "预估 ¥7.00" not in page.text
```

详情页另行断言阶段费用已移除：

```python
assert "GPT 文本/视觉 · 预估" not in detail.text
assert "Seedance 15 秒 · 预估" not in detail.text
```

- [x] **Step 2: 运行网页测试并确认旧页面失败**

Run: `.venv/bin/pytest tests/integration/test_web.py::test_redesigned_dashboard_pages_and_thumbnail_render -q`

Expected: FAIL，因为旧页面仍显示费用拆分、¥7.00 和阶段价格。

- [x] **Step 3: 最小修改创建页**

用单一提示替换旧的预算提示和费用拆分区：

```html
<div class="cost-notice">
  <svg viewBox="0 0 24 24"><path d="M12 3 2.5 20h19L12 3Z"/><path d="M12 9v5M12 17h.01"/></svg>
  <div>
    <strong>预估约 ¥{{ '%.2f' | format(estimated_cost_cny) }}/条</strong>
    <span>按近期平均用量测算，实际以服务商账单为准</span>
  </div>
</div>
```

- [x] **Step 4: 最小修改任务详情页**

从输出规格中删除预算文案；用统一预估卡替换费用拆分；从阶段时间线中删除 `stage-cost` 标签：

```html
<section class="panel task-cost-panel">
  <div class="cost-breakdown-heading">
    <div><span>ESTIMATED COST</span><h2>预估约 ¥{{ '%.2f' | format(estimated_cost_cny) }}/条</h2></div>
  </div>
  <p class="cost-disclaimer">按近期平均用量测算，实际以服务商账单为准</p>
</section>
```

- [x] **Step 5: 运行网页测试确认通过**

Run: `.venv/bin/pytest tests/integration/test_web.py::test_redesigned_dashboard_pages_and_thumbnail_render -q`

Expected: PASS。

- [x] **Step 6: 运行完整自动化检查**

Run: `.venv/bin/pytest -q`

Expected: 全部非付费测试通过，付费烟雾测试按既有条件跳过。

Run: `.venv/bin/ruff check src tests`

Expected: `All checks passed!`。

- [x] **Step 7: 确认未修改生成链路且未提交 Git**

Run: `git diff -- src/video_director/workflow.py src/video_director/providers`

Expected: 无输出。

Run: `git status --short`

Expected: 只显示现有未提交改动以及本次预算、模板、测试和文档改动；没有新增提交。
