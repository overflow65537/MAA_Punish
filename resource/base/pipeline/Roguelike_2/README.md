# 厄愿潮声（Roguelike_2）pipeline 分区

节点按**游戏里看到的那一屏**分文件，一个文件管一件事。所有节点名在 bundle 内仍是全局唯一的，
`next` / `all_of` / `any_of` / `roi` 的跨文件引用照常生效——MaaFramework 会把 `pipeline/` 递归合并成一张全局节点表。

| 文件 | 管什么 | 代表节点 |
|------|--------|----------|
| `Roguelike_2.jsonc` | 任务入口、章节主循环、通用导航与奖励结算关页 | `厄愿潮声`、`肉鸽内部_厄愿潮声`、`下一步_厄愿潮声`、`返回_厄愿潮声`、`肉鸽失败_厄愿潮声`、`关闭奖励_厄愿潮声` |
| `Roguelike_2_Setup.jsonc` | 局外准备：打开玩法 → 选难度 → 调查团组建（策略 / 滑动）→ 开始旅途 | `打开厄愿潮声`、`选择难度_厄愿潮声`、`选择策略_厄愿潮声`、`滑动_厄愿潮声`、`开始旅途_厄愿潮声` |
| `Roguelike_2_Recruit.jsonc` | 战前选人（邀约）与局内招募 | `邀约选择_厄愿潮声`、`领取人物_厄愿潮声`、`选择羁绊_*`、`点击升星_*`、`刷新次数为0_厄愿潮声` |
| `Roguelike_2_Battle.jsonc` | 战斗卡 / 困难战斗卡、BOSS 与终局、编队读取与属性、结算与放弃 | `战斗事件_厄愿潮声`、`BOSS战_厄愿潮声`、`进入战斗_厄愿潮声`、`读取编队_厄愿潮声`、`战斗完成_厄愿潮声` |
| `Roguelike_2_Event.jsonc` | 地图上的对话 / 特殊事件卡、各事件对话选项、未知事件兜底 | `对话事件_厄愿潮声`、`事件确定`、`未知事件_厄愿潮声`、`悠久之歌_厄愿潮声` + `_对话1` / `_对话2` |
| `Roguelike_2_Shop.jsonc` | 鲨鲨特卖与购买流程 | `商店事件_厄愿潮声`、`商店_厄愿潮声`、`购买邀约_厄愿潮声`、`购买秘血_厄愿潮声` |
| `Roguelike_2_Collectible.jsonc` | 秘藏品识别原子节点与分档挑选 | `藏品界面_厄愿潮声`、`藏品文字_*`、`藏品色条_*`、`点击藏品_厄愿潮声` |

## 新节点放哪

1. **地图上的一张卡**：战斗 → `Battle`，对话 / 特殊 → `Event`，商店 → `Shop`，BOSS → `Battle`；
2. **某个事件里的对话选项**：`Event`，按 `事件名_对话1` / `事件名_对话2` 命名（现有事件都是两段式）；
3. **多个环节共用的通用动作**（下一步、返回、关奖励页、误触兜底）：`Roguelike_2.jsonc`；
4. **秘藏品界面**（文字 / 色条 / 挑哪一个）：`Collectible`；
5. 拿不准就按「这一屏属于哪一步」放，别把 `Roguelike_2.jsonc` 当垃圾桶——它只放入口、主循环和通用件。

## 语言包

- `resource/ja_JP/pipeline/Roguelike_2/`、`resource/zh_TW/pipeline/Roguelike_2/` 用**同名文件**放覆盖，只写 `expected` 之类
  的差分（写法见 `resource/zh_TW/README.md`）。base 里挪了节点，覆盖跟着挪到同名文件即可。
- `resource/en_US/pipeline/Roguelike_2/Roguelike_2.jsonc` 由 `tools/en_us/build_pack.py` 从 `strings.tsv` 生成，
  仍是单文件，**不要手改**。

## 测试

`agent/tests/test_roguelike2_*.py` 通过 `agent/test_support/r2_pipeline.py` 合并整个目录来读节点表，
所以这里的文件再拆一次也不用改测试；只有 `agent/tests/test_roguelike2_clear_run.py` 关心
「三个 BOSS 门节点的 enabled 是否在 pipeline 里默认为开」这类语义。
