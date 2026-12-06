# MAA Pipeline 节点开发指南（界面流程类任务）

> 面向在本仓库内**新增/修改 pipeline 节点**（非战斗任务：活动页、指挥局、战区、
> 拟真围剿等界面流程）的开发者。
> 与 `docs/自动战斗框架开发指南.md` 的分工：那份讲 **agent 侧战斗循环**（Python 状态机），
> 这份讲 **pipeline 节点侧**（jsonc 配置 + MAA 识别/动作语义）。
>
> 全部结论来自 2026-12-06 issue #194 的真机调试（围剿/纷争战区/指挥局三条流程），
> 每条都有实测数据支撑。

---

## 0. 三条铁律（都是踩坑换来的）

1. **OCR `expected` 是「块内匹配」，不跨块拼接**
   一句 UI 文案被 OCR 切成几块，就**不可能**用整句匹配上。
   实测：「需要等待下一期活动开启后才可参与」被切成
   `需要等待下一其` + `期活动开启后才可参与`（且「期」误识为「其」）。
   → **写多个短片段候选**，别指望整句。

2. **`next` 列表是「按顺序匹配、命中即停」**
   排在后面的节点，前面一旦有节点命中就**永远轮不到**。
   实测：终点判据挂在第 3 位 → 求值 **0 次**；挪到入口第 1 位 → 求值并命中。
   → **新判据节点一律挂在入口 next 的最前面**。

3. **判据节点的判据本身不命中 → 下一层永远走不到**
   实测：指挥局有**两套 UI**——旧版标题「新版指挥局」、推荐页标题「指挥局推荐」。
   挂在「检查是否在指挥局内部」（判据 OCR「新版指挥局」）后面的终点判据，
   在推荐页上求值 0 次。→ **挂层级前先确认父节点的判据在该场景能命中**。

---

## 1. Pipeline 节点的执行语义

### 1.1 `next` 与 `timeout`

| 字段 | 含义 | 坑 |
|------|------|-----|
| `next` | 命中当前节点后**依次尝试**的候选节点列表 | **按顺序、命中即停**；`[JumpBack]xxx` 表示跳回该节点重新走 |
| `timeout` | **当前节点的 next 列表**能被识别多久（默认 20000ms，−1 无限） | **不是**「当前节点被识别的等待时间」——那要看**父节点**的 timeout |
| `max_hit` | 该节点最多命中几次 | 配合 `on_error` 防死循环 |
| `on_error` | next 全部超时未命中时的兜底 | 防卡死的关键 |

> 想「等某个节点被识别」，应该调**上一节点**的 `timeout`。

### 1.2 动作与延时

| 字段 | 时机 | 用途 |
|------|------|------|
| `pre_delay` | 命中后、执行动作前 | 给界面响应留时间 |
| `post_delay` | 动作后、识别 next 前 | **瞬态 UI（toast）场景的关键** |
| `post_wait_freezes` | 动作后等画面稳定 | 目标区域连续 N ms 无明显变化才继续 |
| `pre_wait_freezes` | 执行动作前等稳定 | |

`post_wait_freezes` 对象形式：

```jsonc
"post_wait_freezes": {
    "time": 800,        // 目标区域需连续稳定多久
    "timeout": 3000,    // 最多等多久
    "target": [112, 56, 394, 461]  // 监控区域（true=当前识别框）
}
```

**瞬态 toast 场景**：toast 弹出后几秒自动消失。
点击后若**立刻** OCR，往往还没弹出 → miss → 反复点同一处死循环。
实测（围剿）：19:45:10~19:45:25 期间 `进入拟真围剿` **命中 16 次**，
`拟真围剿无法进入` **miss 18 次** —— 全是时序问题，不是识别能力问题。
→ 点击后加 `post_wait_freezes` + `post_delay`，给 toast 出现的时间。

### 1.3 识别类型

| 类型 | 用途 | 注意 |
|------|------|------|
| `OCR` | 文字 | `expected` 支持**数组**（任一命中即可）；`only_rec: true` 只识别不比对 |
| `TemplateMatch` | 图像模板 | 需 `resource/base/image/` 下的模板文件 |
| `ColorMatch` | 颜色 | `method: 40` = HSV；`connected: true` 连通域（**相邻元素会粘连**） |
| `And` / `Or` | 组合 | `And` + 单子节点是冗余，直接用子节点 |
| `Custom` | 自定义动作 | 走 agent 注册的 `custom_action`（如 `ClickAnchor`） |

**OCR 的 ROI**：
- `[0, 0, 0, 0]` = **全图**（跨分辨率安全，但慢且噪音多）
- 固定区域 = 快但**分辨率相关**；MAA 会按 pipeline 坐标缩放，
  同一套 ROI 在 960×540 / 1920×1080 下都能用（框架自动换算）

**瞬态文字优先用全图**：toast 位置随界面变、分辨率不固定。

---

## 2. 新增「结束节点」的标准套路

需求形态高度一致：**某界面弹提示 → 视为该活动/任务结束 → 点返回回主界面**。

### 2.1 模板

```jsonc
"<界面>未参与": {
    "recognition": {
        "type": "OCR",
        "param": {
            "roi": [0, 0, 0, 0],           // 全图：toast 位置不定
            "expected": [
                "完整文案",                // 整块成一句时
                "短片段",                  // 被切块时列多个候选
                "片段2"
            ]
        }
    },
    "next": [
        "返回主菜单"                     // 复用现成节点，不要自己造
    ]
}
```

### 2.2 挂载位置（铁律 2/3）

挂到**入口节点的 next 最前面**：

```jsonc
"<任务名>": {
    "next": [
        "<界面>未参与",      // ← 最前：保证能被求值
        "[JumpBack]覆盖布局菜单",
        ...原有节点不动...
    ]
}
```

### 2.3 收尾方式

用现成的 **`返回主菜单`**（`resource/base/pipeline/General.jsonc`），
它是「OCR 识别『返回』→ `ClickAnchor` 点右侧 → next 检查主界面2」的完整收尾链。
**不要**自己写 `StopTask`——与其它任务不一致。

---

## 3. 真机验证：从 Python 驱动 MAA Tasker

写 jsonc 容易，但要证明「节点会被求值并命中」，必须**真机跑**。
本仓库已提供 `tools/run_task.py`（见 §5），它能绕开 FOS GUI 直接跑真实任务。

### 3.1 初始化序列（顺序错就失败）

```python
res = Resource()
res.post_ocr_model(BUNDLE / "resource/base/model/ocr").wait()   # 收【目录】
res.post_image(BUNDLE / "resource/base/image").wait()
res.post_pipeline(BUNDLE / "resource/base/pipeline").wait()       # 收【目录】！
res.register_custom_action("ClickAnchor", ClickAnchor())         # 名字 + 实例

ctl = Win32Controller(hwnd, screencap_method=PrintWindow,
                      mouse_method=Seize, keyboard_method=Seize)
ctl.post_connection().wait()          # 返回 Job，必须 wait
tasker = Tasker()
tasker.bind(res, ctl)
job = tasker.post_task("纷争战区")
job.wait()
```

### 3.2 十个坑（逐个踩过的）

| 坑 | 现象 | 解法 |
|----|------|------|
| **单文件 post_pipeline** | `res.loaded == False` | **整目录** post（单文件时跨文件节点引用校验失败，整个 resource 失效） |
| **post_ocr_model 传文件** | `path not exists or not a directory` | 传**目录**（det.onnx/rec.onnx/keys.txt 同级） |
| **不 post 模型/图片** | `Tasker.inited == False` | 先 post_ocr_model + post_image |
| **post_connection 不 wait** | `connected == False`、`screencap_ is null` | `.wait()` |
| **import maa.agent.agent_server** | `Failed to create resource` | 会切到 AgentServer 模式，**绝不能 import** |
| **register_custom_action 参数** | `expected WinFunctionType instance instead of property` | 签名是 `(name: str, action)`，且要传**实例**不是类 |
| **资源目录缺 OCR 模型** | OCR `all_results_=[]`、`cost=0ms`，**任务在原地不动** | 仓库 `resource/base/model/` 是**空的**（模型是构建产物，不入库）→ 必须挑**带模型**的目录（发布包） |
| **多个历史发布包** | 挑到旧包 → `task not exist` | 候选按 pipeline 目录的**修改时间新的优先** |
| **ScreenDC 截图** | 窗口不在前台时 `Invalid window size width=0` | 用 **PrintWindow**（直接抓窗口内容，不吃前台状态） |
| **Seize 输入会抢焦点** | 每次点击都把窗口拉到前台，打断用户 | Unity 需要前台输入，**无法规避**；跑真机验证时别同时操作电脑 |

> `AgentServer.register_custom_action` 与 `Resource.register_custom_action` 二选一，
> 用后者（前者会改变库的运行模式）。
>
> `post_bundle(dir)` 也能加载资源目录（CI 的 `tools/ci/check_resource.py` 用法），
> 但**它不会带上 OCR 模型**——仍需显式 `post_ocr_model`。

### 3.3 读结果

```python
detail = tasker.get_task_detail(job.job_id)
for node in detail.nodes:
    reco = node.recognition
    print(node.name, reco.name, reco.hit)
    for r in reco.all_results:      # OCRResult
        print(r.text, r.score, r.box)
```

- `TaskDetail` / `NodeDetail` 是 **dataclass**（不是 dict），用属性访问
- OCR 文本在 `recognition.all_results[].text`，**不是** JSON 正则能抓的格式

### 3.4 看节点求值情况

```python
tasker.set_log_dir("docs/img-tmp/maa_log/xxx")   # 独立日志目录
```
日志里 `grep 'name=节点名'` 可看该节点被求值多少次；
`OCRer.cpp` 行里有 `all_results_` 全量识别文本和 `expected=` 参数。

**判读要点**：
- **求值 0 次** → 挂载位置不对（铁律 2/3）
- **求值 N 次全 miss** → 判据写错了（多半是铁律 1，OCR 切块）
- **miss 但 OCR 读到了字** → 立刻能看到读成什么样、被切成几块

---

## 4. 实例：issue #194 的三条流程

### 4.1 围剿：活动未开启（拟真围剿）

```
拟真围剿 → 拟真围剿内部 → 拟真围剿无法进入 ★HIT → 返回主菜单 → 返回主菜单_文字
```
耗时 26~30s。修了两处：
1. `进入拟真围剿` 加 `post_wait_freezes(800ms/3s)` + `post_delay(800ms)`
   （原逻辑点击后立刻 OCR，toast 还没弹出 → 死循环）
2. `拟真围剿无法进入` 的 `expected` 改**短片段多候选**（见 §0 铁律 1）

### 4.2 纷争战区：未参与本期活动

```
纷争战区 → 打开战斗 → 打开挑战_纷争战区 → 打开纷争战区 → 纷争战区未参与 ★HIT
        → 返回主菜单 → 返回主菜单_reco → 检查主界面2 → 空任务
```
耗时 10s。这句 toast **完整成一块**，整句匹配即可。

### 4.3 指挥局：推荐页作为终点

```
指挥局 → 打开指挥局 → 指挥局已结束 ★HIT → 返回主菜单 → 检查主界面2 → 空任务
```
耗时 6~8s。**注意指挥局有两套 UI**（见 §0 铁律 3）——
终点判据必须挂在**入口** next 最前。

### 4.4 复测要求

单次通过不算数。issue #194 三条各复测 ≥2 轮，确认：
- 求值次数 > 0 且命中
- 链路最终到「空任务」/「检查主界面2」
- 总耗时没有异常增长（防新增死循环）

---

## 5. 工具

| 工具 | 用途 | 入库 |
|------|------|------|
| `tools/run_task.py` | Python 驱动 MAA Tasker 跑真实任务，打印节点命中序列与耗时 | ✅ 已入库 |
| `tools/verify_issue194.py` | 整屏 OCR 读当前画面 + 点文字（场景导航用） | ❌ 本地探针 |
| `tools/probe_text.py` | 在当前画面 OCR 找目标文字并打印坐标 | ❌ 本地探针 |
| `tools/find_guild_title.py` | 滚动找标题（验证「需滚动才可见」的文案） | ❌ 本地探针 |

用法：

```bash
python tools/run_task.py --timeout 200 拟真围剿 纷争战区   # 按序跑两个任务
python tools/run_task.py --bundle <资源目录> 指挥局        # 指定资源目录
python tools/run_task.py --help                            # 全部参数
```

> `run_task.py` 的资源目录**自动探测**：优先仓库 `resource/base`，再按
> pipeline 修改时间**新的优先**找附近发布包；两者都必须**带 OCR 模型**
> （仓库里的 model/ 是空的）。也可以 `--bundle` 显式指定。
>
> 入口名是 `tasks/*.json` 的 **`entry` 字段**（不是显示名）——
> 例如 `tasks/进入游戏.json` 的 entry 是「启动」。
>
> 跑真机验证时注意：脚本用 `Seize` 输入（Unity 需要前台输入），
> **每次点击都会把游戏窗口拉到前台**，期间别操作电脑。

---

## 6. 排查速查表

| 症状 | 先查 |
|------|------|
| 任务卡住不动 | 节点序列在哪个节点打转？该节点的判据命中了吗？ |
| 反复点同一处 | 瞬态 UI 时序 → 加 `post_wait_freezes`；或模板误命中 |
| 新节点从没被求值 | 挂载位置（铁律 2/3）；父节点判据在该场景是否命中 |
| 节点求值但不命中 | `expected` 与 OCR 实际读到的文本比对（看日志 `all_results_`） |
| OCR 读到但匹配不上 | 是不是被切成多块（铁律 1）→ 改短片段候选 |
| 点击动作无反应 | `Custom` 动作是否注册；`ClickAnchor` 需要的识别框是否存在 |
| 分辨率不同就失效 | ROI 是否写死；考虑改全图 `[0,0,0,0]` |

---

## 7. 延伸阅读

- `docs/自动战斗框架开发指南.md` —— agent 侧战斗循环（Python 状态机）
- `docs/角色战斗逻辑编写指南.md` —— 角色逻辑七步流程 + 实战纪律
- `docs/迁移校验-选人节点.md` —— 节点迁移校验报告的写法
- MAA 官方文档：<https://github.com/MaaXYZ/MaaFramework>
