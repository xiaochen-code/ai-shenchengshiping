# 欧智 AI 产品视频工作流 30 秒竖屏宣传片 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 ChatCut 中制作一条可编辑的 1080 × 1920、30 秒中文产品宣传片，面向抖音和视频号的电商商家及短视频运营团队。

**Architecture:** 以真实产品界面截图和现有 AI 成片为底层视觉素材，在 ChatCut 时间线上按六段叙事搭建主画面；旁白和配乐位于独立音轨，品牌标题、字幕、流程标签和转场使用可编辑 Motion Graphic 图层。先锁定 30 秒画面结构，再完成声音和动效，最后用时间线帧与音频状态做独立验证。

**Tech Stack:** ChatCut 多轨时间线、ChatCut Motion Graphic JSX、ChatCut TTS、ChatCut Music、项目现有 PNG/JPG/MP4 素材。

## Global Constraints

- 成片画幅必须为 1080 × 1920，时长必须为 30 秒，投放平台为抖音和视频号。
- 视觉必须沿用深色科技风格、橙红强调色和暖白文字。
- 前 3 秒必须出现痛点钩子；结尾必须出现“欧智 AI 产品视频工作流”和“从商品资料到营销成片，一套流程完成”。
- 中文旁白语气干练可靠，屏幕字幕每行不超过 14 个汉字且最多两行。
- 不展示 `.env`、API 密钥、内部路径、用户隐私数据或调试信息。
- 不调用新的付费视频生成接口；可在用户已确认的范围内生成一条旁白和一条配乐。
- 画面、字幕、旁白、配乐和动效必须在 ChatCut 中保持可编辑。
- 本轮交付为可编辑时间线供预览；用户确认后才导出 MP4。

---

## File and Asset Map

- Read: `docs/superpowers/specs/2026-07-20-product-promo-video-design.md` — 已批准的脚本、镜头和验收标准。
- Import: `src/video_director/static/assets/ouzhi-logo-mark.png` — 片头和片尾品牌标志。
- Import: `src/video_director/static/assets/ouzhi-hero-ribbon.png` — 品牌背景光带。
- Import: `docs/design-qa/marketing-homepage-final.jpg` — 产品定位与首页展示。
- Import: `docs/design-qa/product-picker-open.jpg` — 商品选择和资料流展示。
- Import: `batch-page-implementation.png` — 批量导入、匹配和任务控制展示。
- Import: `data/runs/2bb677c5-c8e2-4aeb-8141-3294b95a1dd2/final.mp4` — 真实生成案例候选 A。
- Import: `data/runs/2f322bd8-0b98-4ae6-8e14-1ac9c5bb2f47/final.mp4` — 真实生成案例候选 B。
- Import: `data/runs/a06ac2c6-f714-4051-ad4b-9d406fdcdcf9/final.mp4` — 真实生成案例候选 C。
- Create in ChatCut: `欧智宣传片-标题系统` — 六段标题、关键词和结尾落版的 Motion Graphic 资产。
- Create in ChatCut: `欧智宣传片-旁白` — 唯一中文 TTS 资产。
- Create in ChatCut: `欧智宣传片-科技节奏配乐` — 唯一背景音乐资产。

---

### Task 1: 素材审计与镜头候选确认

**Files:**
- Read: `docs/superpowers/specs/2026-07-20-product-promo-video-design.md`
- Read: 上述 6 个界面/品牌图片和 3 个案例 MP4

**Interfaces:**
- Consumes: 已批准的六段脚本和本地素材路径。
- Produces: 精确素材清单、3 个案例视频的可用源区间、六段镜头的素材映射。

- [ ] **Step 1: 检查素材文件存在且可读**

Run:

```bash
for f in \
  src/video_director/static/assets/ouzhi-logo-mark.png \
  src/video_director/static/assets/ouzhi-hero-ribbon.png \
  docs/design-qa/marketing-homepage-final.jpg \
  docs/design-qa/product-picker-open.jpg \
  batch-page-implementation.png \
  data/runs/2bb677c5-c8e2-4aeb-8141-3294b95a1dd2/final.mp4 \
  data/runs/2f322bd8-0b98-4ae6-8e14-1ac9c5bb2f47/final.mp4 \
  data/runs/a06ac2c6-f714-4051-ad4b-9d406fdcdcf9/final.mp4; do
  test -r "$f" || exit 1
done
```

Expected: exit 0 with no missing file.

- [ ] **Step 2: 探测三个案例视频**

Run:

```bash
for f in data/runs/{2bb677c5-c8e2-4aeb-8141-3294b95a1dd2,2f322bd8-0b98-4ae6-8e14-1ac9c5bb2f47,a06ac2c6-f714-4051-ad4b-9d406fdcdcf9}/final.mp4; do
  ffprobe -v error -show_entries format=filename,duration -show_entries stream=codec_type,width,height,r_frame_rate -of json "$f"
done
```

Expected: 三个文件均至少包含视频流，且 duration 大于 0。

- [ ] **Step 3: 生成只读接触表并目视筛选案例区间**

Run:

```bash
promo_tmp="$(mktemp -d)"
for f in data/runs/{2bb677c5-c8e2-4aeb-8141-3294b95a1dd2,2f322bd8-0b98-4ae6-8e14-1ac9c5bb2f47,a06ac2c6-f714-4051-ad4b-9d406fdcdcf9}/final.mp4; do
  clip_name="$(basename "$(dirname "$f")")"
  duration="$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$f")"
  for pct in 0.2 0.5 0.8; do
    timestamp="$(awk -v d="$duration" -v p="$pct" 'BEGIN { printf "%.3f", d*p }')"
    ffmpeg -v error -ss "$timestamp" -i "$f" -frames:v 1 "$promo_tmp/${clip_name}-${pct}.jpg"
  done
done
find "$promo_tmp" -type f -name '*.jpg' -print
```

Expected: 输出 9 个临时 JPEG 路径。逐张使用本地图片查看工具检查，选出最多三个无黑帧、无明显瑕疵、产品主体清楚的 1.5–2 秒区间，并记录源时间。

- [ ] **Step 4: 固定镜头素材映射**

Mapping:

```text
0–3s   商品/任务卡片蒙太奇 + marketing-homepage-final.jpg
3–8s   ouzhi-logo-mark.png + marketing-homepage-final.jpg
8–14s  product-picker-open.jpg + batch-page-implementation.png
14–20s batch-page-implementation.png 的预算、并发、进度区域
20–26s 三个 final.mp4 的已筛选片段
26–30s ouzhi-logo-mark.png + ouzhi-hero-ribbon.png
```

Expected: 每一段都有真实素材，不依赖生成占位画面。

### Task 2: 创建并打开 ChatCut 宣传片工程

**Files:**
- Create in ChatCut: project `欧智 AI 产品视频工作流｜30秒竖屏宣传片`

**Interfaces:**
- Consumes: 六段镜头素材映射。
- Produces: `projectId`、`timelineId`、1080 × 1920 时间线及可见编辑器链接。

- [ ] **Step 1: 检查 ChatCut MCP 连接**

Run:

```bash
codex mcp get chatcut
```

Expected: ChatCut server enabled. If authentication is required, run `codex mcp login chatcut` once and retry.

- [ ] **Step 2: 创建独立项目**

Call: `mcp__chatcut__create_project`，名称为 `欧智 AI 产品视频工作流｜30秒竖屏宣传片`，画幅指定为 1080 × 1920。

Expected: 返回明确的 `projectId`、`timelineId` 和 `editorUrl`。

- [ ] **Step 3: 打开可见编辑器**

Call: 按 ChatCut 返回的 `browserHandoff.url` 使用应用内浏览器打开；中文用户路径保留 `/zh/` 和所有查询参数。

Expected: 浏览器控制返回已打开或已聚焦，当前项目 ID 与新建项目一致。

- [ ] **Step 4: 读取空时间线基线**

Call: `mcp__chatcut__read_project({projectId, view: "timeline"})`。

Expected: 时间线画布为 1080 × 1920，无未知素材或锁定轨道。

### Task 3: 导入真实素材并搭建 30 秒画面结构

**Files:**
- Import: File and Asset Map 中列出的 5 个 PNG/JPG 和 3 个 MP4。

**Interfaces:**
- Consumes: `projectId`、`timelineId`、素材映射、案例源区间。
- Produces: 30 秒连续主画面，V1 为六段顺序结构，V2 为案例卡片或界面叠层。

- [ ] **Step 1: 阅读并执行 ChatCut asset-import 规范**

Call: 使用 ChatCut 本地文件导入助手逐个导入明确路径；只传输上方已列出的素材，不导入整个 `data/` 目录。

Expected: 8 个素材均出现在项目资产库，视频素材具备可用时长和云端可读状态。

- [ ] **Step 2: 读取资产库并核对 ID**

Call: `mcp__chatcut__read_project({projectId, view: "assets"})`。

Expected: 每个目标文件名唯一匹配一个 `assetId`；记录真实 ID，不猜测前缀。

- [ ] **Step 3: 创建六段主画面**

Call: 使用 `mcp__chatcut__edit_item` 按 `0/3/8/14/20/26` 秒边界放置素材；仍图持续到下一边界，视频案例使用 Task 1 选定的源区间。

Expected: V1 从 0 秒连续覆盖至 30 秒，同轨无重叠、无空洞。

- [ ] **Step 4: 完成竖屏适配**

Call: 对横屏界面截图使用完整可读的缩放与居中裁切；为案例视频使用三卡片或单卡片轮播布局，不拉伸画面。

Expected: 关键 UI 位于上下各 180 像素安全区之外，页面文字仍可辨认。

- [ ] **Step 5: 验证结构帧**

Call: `mcp__chatcut__view_timeline_frames` 渲染帧 `[45, 165, 330, 510, 690, 840]`（按 30 fps 估算；若实际 fps 不同则换算为 1.5、5.5、11、17、23、28 秒）。

Expected: 六帧分别对应六段脚本，无黑帧、拉伸或错误素材。

### Task 4: 生成并放置中文旁白与科技配乐

**Files:**
- Create in ChatCut: `欧智宣传片-旁白`
- Create in ChatCut: `欧智宣传片-科技节奏配乐`

**Interfaces:**
- Consumes: 已批准旁白全文和锁定的 30 秒画面结构。
- Produces: A1 中文旁白、A2 30 秒背景配乐，两者与六段边界对齐。

- [ ] **Step 1: 阅读 voice 与 music 技能并选择可试听声音**

Call: 按 `chatcut:voice` 规范列出适合中文商务科技宣传的成年声音，按技能允许的默认规则选择一名声音；不生成多个收费变体。

Expected: 确定唯一 `provider` 和 `voiceId`，声音气质为干练、可靠。

- [ ] **Step 2: 生成唯一旁白资产**

Text:

```text
几十款商品，视频还在一条条做？欧智 AI 产品视频工作流，把重复制作变成自动流程。批量导入商品资料，AI 自动分析卖点、匹配素材。预算、并发和任务进度，全程清晰可控。一套商品资料，快速产出多条营销视频。欧智 AI 产品视频工作流，让规模化内容生产更简单。
```

Call: `mcp__chatcut__submit_voice`，只提交一次；随后用 `mcp__chatcut__track_progress` 读取完成状态。

Expected: 生成一个可用音频资产，时长不超过 29 秒；若超过 29 秒，只调整语速后重试一次，不改文案语义。

- [ ] **Step 3: 放置并对齐旁白**

Call: 使用 `mcp__chatcut__edit_item` 将旁白放入 A1，从第 0 帧开始；按语句停顿使六个语义段与画面边界大致一致。

Expected: 旁白在 30 秒前结束，结尾至少保留 0.4 秒音乐落点。

- [ ] **Step 4: 生成唯一科技感配乐**

Prompt:

```text
30秒现代科技产品宣传配乐，稳步推进，清晰电子鼓点，克制、有信任感，无人声；前3秒快速建立钩子，20秒处略微抬升，29秒形成干净品牌落点，适合中文商务旁白。
```

Call: 按 `chatcut:music` 规范提交一次配乐任务，并用 `track_progress` 读取完成状态。

Expected: 获得约 30 秒、无人声音频资产。

- [ ] **Step 5: 放置并混音**

Call: 将配乐放入 A2，从第 0 帧开始，裁至 30 秒；旁白期间降低配乐音量，结尾做短淡出。

Expected: A1 始终清楚可懂，A2 不盖住旁白，无削波或突兀中断。

### Task 5: 制作标题系统、动态字幕和品牌动效

**Files:**
- Create in ChatCut: 六个职责明确的 Motion Graphic 资产；共享色板和字体，不复用不相干的信息结构。

**Interfaces:**
- Consumes: 六段画面边界、旁白节奏、品牌 PNG。
- Produces: V3 标题/关键词图层、V4 局部焦点与流程动效、完整静音可读版本。

- [ ] **Step 1: 阅读 create-motion-graphics 规范并读取当前时间线**

Call: 先读取技能全文，再调用 `read_project({projectId, view: "timeline"})` 获取真实 fps、轨道和帧边界。

Expected: 所有 Motion Graphic 使用真实帧号和安全区，不依赖先前估算。

- [ ] **Step 2: 创建开场痛点与品牌定位动效**

Create:

```text
MG1 0–3s：几十款商品，视频还在一条条做？
MG2 3–8s：欧智 AI 产品视频工作流 / 批量管理 · 智能生成
```

Expected: 标题不超过两行，橙红色仅强调“几十款”“AI”“批量管理”。

- [ ] **Step 3: 创建功能关键词动效**

Create:

```text
MG3 8–14s：批量导入 / AI 分析 / 智能匹配
MG4 14–20s：预算可控 / 并发生成 / 断点恢复
MG5 20–26s：一套资料，多条营销视频
```

Expected: 关键词按旁白顺序进入，界面关键区域使用轻量焦点框，不遮挡真实数值和产品主体。

- [ ] **Step 4: 创建结尾品牌落版**

Create:

```text
MG6 26–30s：欧智 AI 产品视频工作流
主句：从商品资料到营销成片
副句：一套流程完成
```

Expected: 29 秒形成视觉落点，30 秒结束时无残留半截动画。

- [ ] **Step 5: 添加轻量转场和关键音效**

Call: 从 ChatCut Library 选择克制的 6–12 帧转场；音效只用于开场、界面切换、数字出现和片尾落版。

Expected: 不使用炫技式 3D 转场，不加入未批准的滤镜或额外内容。

### Task 6: 完整验证与可编辑工程交付

**Files:**
- Read in ChatCut: 当前项目资产库和时间线。

**Interfaces:**
- Consumes: 完整 30 秒时间线。
- Produces: 经视觉、结构和声音验证的可编辑 ChatCut 项目链接。

- [ ] **Step 1: 读取最终时间线状态**

Call: `mcp__chatcut__read_project({projectId, view: "timeline"})`。

Expected: 总时长精确为 30 秒；V1 连续覆盖；字幕、MG、旁白、配乐均在独立轨道；同轨无重叠冲突。

- [ ] **Step 2: 渲染六个验收帧**

Call: `view_timeline_frames` 渲染 1.5、5.5、11、17、23、28 秒对应帧，并实际检查像素内容。

Expected: 六段语义依次正确；无黑帧；中文无截断；关键文字在安全区；真实界面和案例清楚。

- [ ] **Step 3: 检查首尾和音频状态**

Call: 读取 0–3 秒和 26–30 秒时间线项目的帧范围、淡入淡出、音量和结束帧。

Expected: 前 3 秒痛点完整可读；旁白在 29.6 秒前结束；音乐在 30 秒干净落点。

- [ ] **Step 4: 对照规格逐项验收**

Checklist:

```text
[ ] 1080 × 1920
[ ] 30 秒
[ ] 前 3 秒明确痛点
[ ] 批量导入、AI 分析/匹配、预算/并发、成片案例均有真实证据
[ ] 静音观看可理解
[ ] 片尾包含品牌名称与核心传播句
[ ] 无敏感信息、调试信息或虚构能力
```

Expected: 七项全部通过；若任一项失败，修正后重新执行 Steps 1–4。

- [ ] **Step 5: 交付预览工程**

Action: 返回中文本地化的干净 `editorUrl`，说明项目仍可编辑，可直接在 ChatCut 点击播放预览；本步骤不调用 `submit_export`。

Expected: 用户能够打开正确项目并审片，后续只有在用户明确确认导出后才提交 MP4 渲染。
