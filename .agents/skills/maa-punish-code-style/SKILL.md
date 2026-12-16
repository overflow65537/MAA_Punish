---
name: maa-punish-code-style
description: MAA_Punish 编码指南（低代码优先）。加任务、改识别或流程、判断该写 Pipeline 还是 Python、审查 Custom 组件、决定测试留不留时使用。
---

# MAA_Punish 编码指南

任务由 `interface.json` 定义，流程走 Pipeline（`resource/base/pipeline/` 的 JSON/JSONC）；Python（`agent/`）只补低代码做不到的部分。文案在 `i18n/`（zh_cn / zh_tw / ja_jp / en_us）。Pipeline 语义查 `maa-punish-pipeline-guide`，排障查 `maa-punish-log-analysis`，ROI 裁字查 `maa-roi-clip-audit`。

**低代码优先是默认假设**：现在 135 个 pipeline 文件，Python 侧只有 30 个 Custom 注册。落笔前先假定「这段能写成节点」。

## Python 准入：四条硬规则

1. **只有低代码真做不到才用 Python**：计算、读写文件、跨帧状态、外部数据。「用 Python 写更方便」不算理由。
2. **禁止 `context.run_task`**。它把子任务塞进当前调用栈，日志层级逐层嵌套，流程无法从日志还原。
3. **页面导航不归 Python**。跳转、点确定、返回、进菜单、翻页一律写 `next`。Python 只完成低代码做不到的最后一步，做完立即返回，不再驱动界面。
4. **不保留低代码测试**。只断言 jsonc 结构（`next` / `roi` / 字段）的测试不要再写，已按此清理过一批。Python 单测按重要程度保留。唯一例外是**跨产物一致性守卫**（如 `test_role_check_nodes_json` 校验 `LoadSetting` 与 `_Role_Check.jsonc` 不漂移）——它防的是同步遗漏，不是低代码行为。

> 仍在用 `run_task` 的旧实现：`Notice.py`、`PrintInfo.py`、`RedmeeCode.py`、`InterfaceZone/ReadRoiZone.py`。属待修，不要当范本。

## 归属判断

| 要做的事 | 写在哪 |
|---|---|
| 识别目标 | Pipeline 节点：TemplateMatch / OCR / ColorMatch / And / Or |
| 点击、滑动、按键、输入、启停应用 | Pipeline `action` |
| 界面跳转、返回、翻页 | Pipeline `next` / `on_error` / `[JumpBack]` |
| 给用户看提示 | 节点 `focus` + i18n 键（已有 176 个 `focus.*`） |
| 失败后等画面稳定 | `pre_wait_freezes` / `post_wait_freezes` |
| 算一个值、存一个文件、跨帧累计、读外部数据 | Python |
| 需要组合或状态机的识别 | Python CustomRecognition |

## 项目约定（易漏）

- 坐标、ROI、模板图**严格按 1280×720 写**，这是全仓固定坐标系。即使用户实际跑 1920×1080，MaaFramework 也会自动换算到 1280×720 体系再识别——**不要按用户分辨率换算 ROI**，也不要为不同分辨率维护两套坐标。越靠边的 ROI 留内缘余量。
- **OCR `expected` 写完整文本**；确认完整文本识别不稳定时才截断，并在数组上方注释保留原文。
- 节点名用简体中文，描述界面状态或意图；复用 `Common/Shared_Recognition.jsonc` 的共享识别，不要复制同义节点。
- Pipeline 文件 4 空格缩进、UTF-8 **无 BOM**（Maa 严格解析会失败）。要快节奏时把 `pre_delay` / `post_delay` / `rate_limit` 显式写 `0`。
- **新增或修改 Custom 组件必须同步** `agent/agent_file.py` 的 `@AgentServer.custom_action("注册名")` / `custom_recognition`，注册名与 Pipeline 里的字符串**逐字**一致。
- **新增任务必须同步** `interface.json` 的 task/entry 与 `i18n/` 四语言文案。
- 资源目录下的文件夹名**不能以 `_` 开头**（Android 打包会漏掉）；节点名不受此限。

## 工作方式

- **先看已有素材**：写 Pipeline 前先看 `resource/base/image/` 模板和相邻节点怎么跳。缺 roi、模板图或操作前后画面时只补问缺的那点，不虚构识别值。
- **稳定性问题**先确认失败节点和界面状态，优先补识别或用 `pre_wait_freezes`，不盲加延迟、重试或 `max_hit`。
- **最小改动**：未经用户要求不新增 `focus`、不给 Custom 加参数。本仓库无格式化工具，不要顺手格式化无关文件。
- **验证分层**：Pipeline 改动由 CI `check.yml`（maa-checker）校验，Python 改动由 CI `agent_test.yml`（pytest）校验；本地跑 pytest 用 `.venv\Scripts\python.exe -m pytest -q`（conda 的 python 没装 `maa`）。区分本地验证、CI、用户实机验收，不把未验证写成通过。

## 协助贡献

- **设计归用户**：动手前确认设计由用户拍板。
- **别替用户做主**：可起草 PR 描述交用户确认；不要在用户不知情时提交 PR、发评论，也不要代写对 reviewer 的回复。

## 落笔前自检

- [ ] 这段真的写不进 Pipeline 吗？
- [ ] Python 里有没有 `run_task`？
- [ ] 对比运行这个 Python 自定义**前后**的画面：界面跳转了吗？**只要跳转了就不合格**——界面变化必须由 Pipeline 的 `next` 完成。
- [ ] 新 Custom 是否在 `agent_file.py` 登记，注册名与 Pipeline 逐字一致？
- [ ] ROI 是否严格写在 1280×720 体系内（不是按 1920×1080 换算的）？
- [ ] OCR `expected` 是完整文本吗？
- [ ] 改 `interface.json` 时同步了 `i18n/` 四语言吗？
- [ ] 有没有新增针对 Pipeline JSON 的断言测试？

## 参考

- `maa-punish-pipeline-guide` / `maa-punish-log-analysis` / `maa-roi-clip-audit`
- `docs/自动战斗框架开发指南.md`、`docs/角色战斗逻辑编写指南.md`
