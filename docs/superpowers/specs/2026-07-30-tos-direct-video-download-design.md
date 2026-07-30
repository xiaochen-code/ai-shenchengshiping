# 火山成片直连下载设计

## 背景与已确认根因

任务 `18ac1edc-d82b-4979-83eb-f7a7583dbefb` 的 Seedance 视频已正常生成，
但 `download_video` 阶段经本机系统代理 `127.0.0.1:7897` 下载火山 TOS 文件时：

- 第一次在收到 1,916,928 / 5,338,222 字节后被对端提前关闭；
- 第二次发生读取超时；
- 第三次才成功。

同一签名 URL 直连下载 1 MiB 约需 2 秒，因此瓶颈不是 Seedance 生成、TOS 源文件、
本地磁盘或 FFmpeg，而是该次代理连接不稳定。现有 `httpx.get()` 默认读取系统代理设置，
使每次自动重试仍进入同一代理路径。

## 目标

只让火山 TOS 成片文件下载绕过系统代理，避免代理连接中断导致任务长期停留在 80%。

成功标准：

1. Seedance 创建任务和查询任务的网络行为保持不变；
2. `download_video` 下载客户端明确使用 `trust_env=False`；
3. HTTPS、重定向、120 秒读取超时和现有工作流重试继续生效；
4. 下载成功后不残留先前重试的错误信息；
5. 不重新提交 Seedance，不增加任何模型费用；
6. 全量自动测试通过。

## 方案比较

### 方案 A：仅 TOS 下载客户端禁用环境代理（采用）

在 `download_video` 中创建短生命周期 `httpx.Client`：

```python
with httpx.Client(
    trust_env=False,
    follow_redirects=True,
    timeout=httpx.Timeout(120, connect=15),
) as client:
    response = client.get(url)
```

优点是改动最小，直接命中已确认根因，不影响 OpenAI、Seedance API 或浏览器代理。
当前网络已经验证可以直连 TOS。

### 方案 B：启动 worker 时设置 `NO_PROXY`

无需改代码，但重启方式一旦恢复原样，问题也会恢复；部署状态不可见、容易遗忘，因此只适合
临时救援，不作为永久方案。

### 方案 C：分块下载、断点续传和进度上报

最稳健，但需要持久化 `.part` 文件、校验 Range 响应、恢复偏移量和新增 UI 进度模型。
本次源文件约 5 MiB，属于超出当前问题所需的复杂度，暂不实施。

## 组件与数据流

现有数据流保持不变：

```text
Seedance 任务成功
  → 获得 HTTPS 签名 URL
  → 专用直连 httpx.Client 下载完整响应
  → MediaValidator 转为 1080×1920、15 秒、有声 MP4
  → 写入 final.mp4
  → validate_media
```

只改变下载边界，不改变 Seedance 请求、提示词、参考图或媒体转码参数。

## 错误处理

- 连接错误、读取超时或响应体不完整：继续转换为 `TransientProviderError`，沿用现有指数退避；
- HTTP 429 或 5xx：继续走可重试错误；
- 非空校验和 HTTPS 校验：保持现状；
- 某次重试成功后，阶段的历史 `error_code` 和 `error_message` 应清空，避免“状态成功但仍显示旧错误”；
- 不自动重新创建 Seedance 任务。

## 测试

新增回归测试验证：

1. 下载所用客户端设置 `trust_env=False`；
2. 客户端仍启用重定向并使用明确超时；
3. 成功响应仍进入现有媒体规范化和成片写入；
4. 阶段成功会清除旧的下载错误信息；
5. 原有下载异常重试测试继续通过；
6. 全量测试和 Ruff 检查通过。

## 部署

代码和测试完成后先检查是否仍有活动任务。若有，不中断正在执行的 Seedance 查询或下载；
待安全窗口再重启 worker。Web 服务无需为了该修复中断，且部署验证不得创建付费任务。
