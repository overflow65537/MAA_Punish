---
name: maa-mcp
description: MaaMCP（基于 MaaFramework 的 MCP 服务器）的接入方式、工具集、标准操作流程与测试用法。当需要把 Android 模拟器/真机或 Windows 窗口的截图、OCR、点击、滑动、输入与 Pipeline 运行能力接入 AI 客户端，或要用它做设备、OCR、Pipeline 节点的端到端测试验证（run_pipeline / benchmark_node / OCR ROI）时使用。
---

# MaaMCP

MaaMCP 是基于 MaaFramework 的 MCP 服务器（上游 [MistEO/MaaMCP](https://github.com/MistEO/MaaMCP)，PyPI 包名 `maa-mcp`，AGPL-3.0）。它把 ADB / Win32 设备的截图、OCR、点击、滑动、输入，以及 Pipeline 的加载与运行暴露成 MCP 工具。服务器本身与客户端无关：任何支持 MCP 的客户端都能接，接入方式统一是 stdio。

## 接入方式

| 项 | 值 |
|---|---|
| 传输 | `stdio` —— 由客户端启动子进程通信。**没有 HTTP 地址、端口或 SSE 端点**，不需要探测网络 |
| 安装 | `uvx maa-mcp`（免安装）；或 `pip install maa-mcp`；源码 `git clone` 后 `pip install -e .` |
| 标准入口 | `maa-mcp`（等价 `python -m maa_mcp`） |
| 流水线入口 | `maa-mcp-server`（等价 `python -m maa_mcp.pipeline_server`），额外注册后台 OCR 队列工具 |
| 快速自检 | 调一次 `get_current_datetime`：有返回值说明链路通；报 unknown tool 说明工具名或入口不对 |

客户端配置（命令按实际安装方式替换）：

```json
{ "mcpServers": { "maa": { "command": "uvx", "args": ["maa-mcp"] } } }
```

工具名以服务器注册的裸名为准；客户端若按 server 名加前缀（形如 `mcp__<server>__<tool>`），调用时带上前缀。

## 运行数据

数据目录由 `platformdirs` 决定（Windows `%LOCALAPPDATA%`、macOS `~/Library/Application Support`、Linux `~/.local/share`，子目录带应用与作者标识），其中的关键位置：

- `resource/model/ocr/` —— OCR 模型。首次 `ocr` 若提示模型缺失，调 `check_and_download_ocr` 下载
- `screenshots/` —— `screencap` 落盘位置
- `debug/on_error/` —— 识别失败时的自动截图，会持续累积
- `pipelines/` —— `save_pipeline` / `load_pipeline` 允许的唯一目录，越界会被拒绝

需要绝对路径时以工具返回值或日志为准，不要按文档猜。

## 工具集

按用途分组；具体可用集合随版本与入口不同，以客户端实际列出的工具为准：

- 发现/连接：`find_adb_device_list`、`find_window_list`、`connect_adb_device`、`connect_window`
- 识别：`ocr`（可传 `region`）、`screencap`（可传 `region`）、`check_and_download_ocr`
- 动作：`click`、`double_click`、`click_key`、`keyboard_shortcut`、`input_text`、`swipe`、`scroll`
- Pipeline：`get_pipeline_protocol`、`load_pipeline`、`save_pipeline`、`run_pipeline`、`benchmark_node`、`save_captured_image`、`clear_pipeline_resources`
- 收尾/辅助：`stop_pipeline`、`wait`、`get_current_datetime`

`start_pipeline` / `get_pipeline_status` / `get_new_messages` 只在 `maa-mcp-server` 入口注册，标准入口调用会报 unknown tool。

## 标准流程

1. **发现**：`find_adb_device_list` / `find_window_list`。出现多个目标时列给用户选，不自动挑。
2. **连接**：`connect_adb_device` / `connect_window`，记住返回的 controller_id；多设备分别保存。
   - 模拟器（MuMu 等）只能走 ADB，用 Win32 方式连模拟器会持续黑屏。
   - 普通 Windows 窗口走 `connect_window`；截图异常时再按 FramePool → PrintWindow → GDI 顺序换截图方式。
3. **观察**：优先 `ocr`；只有判断图标、颜色、布局时才 `screencap` 后读图（图片消耗大量 token）。
4. **动作**：一次一个最小动作，先说明预期效果。
5. **复核**：`wait` 约 1 秒后重新 `ocr` 确认；结果不符就停下，不连续补偿点击。
6. **收尾**：Pipeline 跑完调 `stop_pipeline(controller_id)`，否则 Tasker / Agent 子进程会留在后台。

约束（MaaMCP 服务端说明同样要求）：

- 同一台设备不要同时被 MCP 和别的通道（直接 `adb`、窗口句柄 API、其他框架）操作，避免状态互相踩。
- `run_pipeline` 不会自动导航：跑之前把界面恢复到入口节点假设的起始状态。
- Pipeline 文件路径被限制在数据目录的 `pipelines/` 内；项目自带的 resource 用 `run_pipeline(..., resource_path=...)` 读取。

## 可以用于测试

MaaMCP 不只是"点点点"，它是做 Maa 行为验证的实用入口：

- **Pipeline 端到端**：`run_pipeline(controller_id, pipeline_path, entry?)` 返回 TaskDetail（`status` / `nodes` / `recognition.all_results`），失败节点与 score 直接可读。
- **识别节点调参**：`benchmark_node(控制器, pipeline, 节点名, iterations)` 跑 N 次，给出 min/max/mean score 与每次延迟；用来定 OCR `expected`、template threshold、ROI 稳定性。score 全 None 通常意味着阈值过高、ROI 错位或模板漂移。
- **ROI 验证**：`ocr(controller_id, region=[x, y, w, h])` 只识别一块区域，比全屏快 4–8 倍；region 返回空时先扩大范围再回退全屏对比。
- **模板素材**：`screencap(region=...)` 裁图 → `save_captured_image(...)` 写进项目 bundle 的 `image/<子分类>/<名称>.png`，供 TemplateMatch 引用。
- **切换 pipeline 集**：`clear_pipeline_resources()` 清掉 Resource 已加载节点，避免上一轮节点干扰。
- **失败取证**：识别报错的截图落在数据目录的 `debug/on_error/`。

测试纪律：

- 在真机或模拟器上执行前，先说清会动哪些进程、触发哪些点击、退出条件。
- 每轮测试结束调 `stop_pipeline(controller_id)`，不留后台 controller 与 agent 子进程。
- 阈值结论以 `benchmark_node` 的多次结果为准，不要凭单次 score 下判断。

## 分工

- Pipeline 写法与审查：本仓库 `.agents/skills/maa-punish-pipeline-guide/`；协议本身用 `get_pipeline_protocol` 或 MaaFramework 官方文档。
- 需要严格 JSON 输出、脚本化或 CI：用 maafw-cli 一类的命令行工具。它与 MaaMCP 是两条并行通道，不要同时操作同一台设备。
