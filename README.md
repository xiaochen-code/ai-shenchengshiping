# 本地 AI 产品视频生成器

这是一个只监听 `127.0.0.1` 的本地工具。上传并确认产品资料后，它会按固定流程生成一条 15 秒、9:16、马来西亚场景、自然马来语对白、无字幕的产品视频。

## 安装

需要 macOS、Python 3.12、FFmpeg/FFprobe。首次运行：

```bash
./scripts/setup.command
cp .env.example .env
chmod 600 .env
```

在 `.env` 中填写 `OPENAI_API_KEY` 和 `ARK_API_KEY`。密钥不会写入数据库、页面或产物，`.env` 和 `data/` 已被 Git 忽略。

## 启动

```bash
./scripts/run.command
```

浏览器会打开 [http://127.0.0.1:8765/products](http://127.0.0.1:8765/products)。启动脚本同时运行网页和 Worker；退出脚本会停止 Worker。重启后，Worker 会从 SQLite 保存的未完成阶段继续。

使用顺序：

1. 在“产品”页上传产品名称、事实备注和参考图片。
2. 点击“GPT 分析”，人工核对并编辑分析 JSON，再点击“确认资料”。
3. 在“开始生成”页选择已确认产品并创建任务。
4. 在任务详情页查看进度，完成后预览或下载视频。

产品外观和事实仍需人工复核。Seedance 的实际分辨率、帧率等是模型输出结果，不是提示词能绝对保证的；系统会在下载后用 FFprobe 检查并显示警告。

## 本地诊断与离线测试

```bash
.venv/bin/video-director doctor
.venv/bin/ruff check src tests
.venv/bin/pytest -q
```

默认测试全部使用假接口，不会产生真实 GPT、GPT Image 或 Seedance 费用。

## 真实付费冒烟测试

仅在你再次明确决定付费验证后执行：

```bash
CONFIRM_PAID_SMOKE=YES PAID_SMOKE_PRODUCT_ID=replace-with-confirmed-product-id \
  .venv/bin/pytest tests/e2e/test_paid_smoke.py -q
```

这条命令会真实调用 GPT、GPT Image 和 Seedance，并产生费用。`PAID_SMOKE_PRODUCT_ID` 必须是本地数据库中已确认的产品 ID。

## 故障恢复

- 普通临时错误会自动重试，超过上限后可在任务详情页手动重试。
- Seedance 创建结果不明时会进入 `submission_unknown`，系统不会自动重复提交，避免重复扣费。
- 数据库和所有产物位于 `DATA_DIR`（默认 `data/`）；备份该目录即可保留本地状态。
# 批量导入产品目录

在“产品库 → 批量导入产品”下载 XLSX 模板，或上传同表头的 UTF-8 CSV。表头顺序固定为：

`SKU | 产品名称 | 系列 | 品牌 | 型号 | 颜色 | 规格JSON | 系列共用卖点 | 系列禁用声明 | 别名 | 图片 | 产品备注`

- SKU、产品名称和系列必填；同一标准化 SKU 会更新原产品，不会新建副本。
- 多个别名或图片引用用 `|` 分隔；别名和 SKU 共用唯一标识空间。
- ZIP 图片使用 `<SKU>.<ext>` 或 `<SKU>__<order>.<ext>`，支持 PNG、JPEG、WebP。
- 图片 URL 只接受可公开访问的 HTTPS 地址；内网、回环、链路本地、元数据地址和超限重定向会被拒绝。
- 目录最大 20 MB、2000 行；ZIP 最大 500 MB、解压后最大 1 GB/2000 文件；单图最大 20 MB。
- 旧产品不会被伪造 SKU，页面显示“待补 SKU”，仍可继续使用原有单条视频流程。
- 导入只建立产品资料。制作视频前仍需完成 AI 产品分析并人工确认；缺少图片的 SKU 请使用相同 SKU 重新导入。

## 批量需求匹配与审核

在“批量生成”上传标准 CSV/XLSX 或自由格式 DOCX/XLSX。系统优先使用 SQL 精确匹配 SKU/别名；未命中时才使用 Qdrant 候选、属性冲突规则和大模型证据复核。审核页会保留源行、原文片段、候选、得分、冲突和人工选择理由。

- 自动通过阈值为 `0.90`，人工审核阈值为 `0.65`；明确的品牌、型号、颜色或规格冲突禁止自动通过。
- Qdrant 只保存可重建检索数据，SQL 始终是产品事实来源。
- 产品确认后会尝试同步索引；Qdrant 或嵌入服务不可用时，SQL 确认仍然保留，产品状态维持“索引待更新”。
- 配置好 Qdrant 和 OpenAI 后，可运行 `.venv/bin/video-director rebuild-index` 全量重建已确认 SKU 的索引。
- 匹配审核阶段不会创建视频任务，也不会提交 Seedance；批次预算和调度在下一阶段启用。
