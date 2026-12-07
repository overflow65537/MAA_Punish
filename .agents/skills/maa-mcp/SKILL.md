---
name: maa-mcp
description: MaaMCP（MaaFramework 的 MCP 服务器，本机以 stdio 接入 DSH）的地址、启动方式、可用工具与测试用途。当需要确认 MaaMCP 装在哪/怎么接入、要用 mcp__maa__* 工具操作 Android 模拟器或 Windows 窗口、或要用它对设备、OCR、Pipeline 节点做测试验证（run_pipeline / benchmark_node / ocr ROI）时使用。
---

# MaaMCP

MaaMCP 是基于 MaaFramework 的 MCP 服务器，把 ADB / Win32 设备的截图、OCR、点击、滑动、输入以及 Pipeline 加载运行能力暴露成 MCP 工具。本机已接入 DSH，直接调用 `mcp__maa__*` 即可，不需要自己起服务、也不需要写 adb 命令。

## 地址与接入点

| 项 | 值 |
|---|---|
| 会话内工具前缀 | `mcp__maa__`（serverName `maa`） |
| DSH 接入配置 | `C:\Users\Overflow\.dsh\profiles\desktop\cordis.patch.yml` 的 `insert: mcp-maa`（`@deepseek-ai/dsh-mcp-client`） |
| 传输 | `stdio` —— 没有 HTTP 地址或端口，不要去找 URL，也不要探测网络 |
| 启动命令 | `C:\Users\Overflow\.local\bin\maa-mcp.exe`（args 为空） |
| 安装位置 | uv tool：`C:\Users\Overflow\AppData\Roaming\uv\tools\maa-mcp`；包 `maa-mcp==1.2.3`，依赖 `maafw 5.14.3` |
| 数据目录 | `C:\Users\Overflow\AppData\Local\MaaXYZ\MaaMCP`（`config/` `logs/` `screenshots/` `resource/` `debug/`；`pipelines/` 在首次保存时创建） |
| OCR 模型 | 已就位 `<data>\resource\model\ocr\{det.onnx,rec.onnx,keys.txt}`，不需要再下载 |
| 上游 | https://github.com/MistEO/MaaMCP |

其他 MCP 客户端的等价配置：

```json
{ "mcpServers": { "maa": { "command": "C:\\Users\\Overflow\\.local\\bin\\maa-mcp.exe" } } }
```

两个控制台入口：`maa-mcp`（标准，串行）与 `maa-mcp-server`（流水线，多线程后台 OCR 队列）。本机 DSH 接的是前者。

**先验证是否可用**：调一次 `mcp__maa__get_current_datetime`（无副作用）。返回 "unknown tool" 说明当前 profile 没接上，去核对上面那条配置，而不是换一条操作路径硬试。

## 工具（本机 1.2.3 实际暴露 24 个）

- 发现/连接：`find_adb_device_list`、`find_window_list`、`connect_adb_device`、`connect_window`
- 识别：`ocr`（可传 region）、`screencap`（可传 region）、`check_and_download_ocr`
- 动作：`click`、`double_click`、`click_key`、`keyboard_shortcut`、`input_text`、`swipe`、`scroll`
- Pipeline：`get_pipeline_protocol`、`load_pipeline`、`save_pipeline`、`run_pipeline`、`benchmark_node`、`save_captured_image`、`clear_pipeline_resources`
- 收尾与辅助：`stop_pipeline`(controller_id)、`wait`、`get_current_datetime`

注意：`start_pipeline` / `get_pipeline_status` / `get_new_messages` 属于流水线入口 `maa-mcp-server`，当前 `maa-mcp` 入口没有它们，调用会返回 unknown tool。确实需要后台 OCR 队列时，才考虑把 profile 里的 command 换成 `maa-mcp-server`（会改变整个工具集，先问用户）。

## 标准流程

1. **发现**：`find_adb_device_list` / `find_window_list`。出现多个目标时必须列给用户选，不要自动挑一个。
2. **连接**：`connect_adb_device` / `connect_window`，记住返回的 controller_id；多设备各自保存。
   - 模拟器（MuMu 等）只能走 ADB；用 Win32 连模拟器会持续黑屏。
   - 普通 Windows 窗口走 `connect_window`，截图异常时才按 FramePool → PrintWindow → GDI 顺序换截图方式。
3. **观察**：优先 `ocr`（便宜、结构化）；只有判断图标、颜色、布局时才 `screencap` 后读图。
4. **动作**：一次只做一个最小动作，先说清预期效果。
5. **复核**：`wait` 约 1 秒后重新 `ocr` 确认状态；结果不符就停下，不要连续补偿点击。
6. **收尾**：跑完 Pipeline 必须 `stop_pipeline(controller_id)`，否则 Tasker / Agent 子进程会留在后台。

硬约束（与 MaaMCP 自带的 instructions 一致）：

- 设备与窗口操作只能走这些工具。禁止在终端直接跑 `adb`、禁止用 `GetWindowText` 之类的窗口句柄命令、禁止绕开 MCP 自行实现控制逻辑。
- `save_pipeline` / `load_pipeline` 的路径被限制在 `<data>\pipelines` 内，越界直接拒绝；项目里的 pipeline 用 `run_pipeline(..., resource_path=...)` 读。
- `run_pipeline` 前要把界面恢复到入口节点假设的起始状态，它不会自动导航。

## 可以用于测试

MaaMCP 不只是“点点点”，它是本机做 Maa 行为验证的主入口：

- **Pipeline 端到端**：`run_pipeline(controller_id, pipeline_path, entry?)` 返回 TaskDetail（`status` / `nodes` / `recognition.all_results`），失败节点和 score 直接可读，是判断节点图能否走通的权威结果。
- **识别节点调参**：`benchmark_node(控制器, pipeline, 节点名, iterations)` 跑 N 次，给出 min/max/mean score 与每次延迟；用来定 OCR `expected`、template threshold、ROI 是否稳定。score 全 None 通常意味着阈值过高、ROI 错位或模板漂移。
- **ROI 验证**：`ocr(controller_id, region=[x, y, w, h])` 只识别一块区域，比全屏快 4–8 倍；用它确认框选确实盖住了目标文字（region 空结果时先扩大再全屏对比）。
- **模板素材**：`screencap(region=...)` 裁图 → `save_captured_image(...)` 直接写进项目 bundle 的 `image/<sub>/<name>.png`，供 TemplateMatch 引用。
- **切换 pipeline 集**：`clear_pipeline_resources()` 清掉 Resource 已加载节点，避免上一轮节点干扰下一轮测试。
- **失败取证**：识别报错时的截图落在 `<data>\debug\on_error\`（本机已累积 800+ 张，会持续增长，可按需清理）。

测试纪律：

- 在真机或模拟器上执行前，先说明会动哪些进程、触发哪些点击、退出条件是什么。
- 每轮测试结束调 `stop_pipeline(controller_id)`；不要留下 controller、agent 子进程和后台 OCR 线程。
- 阈值结论以 `benchmark_node` 的多次结果为准，不要凭一次 recognition score 下判断。

## 与其他 skill 的分工

- 写/改节点 → `maa-pipeline-guide`；画节点关系 → `maa-pipeline-graph`；系统性验证与资源检查 → `maa-pipeline-testing`。
- 需要命令行 JSON 输出、脚本化或 CI → `maa-cli-operate`（maafw-cli）。它与 MaaMCP 是两条并行通道，不要同时连同一台设备做同一件事。
