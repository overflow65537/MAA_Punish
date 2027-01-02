# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 角色配置载入
作者:HCX0426,overflow65537
"""

# 角色名称到动作的映射表
ROLE_ACTIONS = {
    "露西亚·逆冕": {
        # 部分场景下会识别这个名字
        "name": "逆冕",
        # 角色型号 Attacker:进攻,Tank:装甲,Support:支援, 注意!终焉被算作进攻型,幻日被算作装甲型,所有的增幅算作支援型,所有破甲被算做装甲型
        "type": "Attacker",
        # 自动战斗的动作名
        "cls_name": "InverseCrown",
        "metadata": {  # 角色的属性
            "ice": 100,
            # 代数
            "generation": 3,
        },
        # 角色头像模板
        "template": [
            "人物索引/露西亚/逆冕/逆冕.png",
            "人物索引/露西亚/逆冕/逆冕_终解.png",
            "人物索引/露西亚/逆冕/逆冕_迷霧中的輓歌.png",
        ],
        # 角色攻击按键模板,用来在战斗内识别角色
        "attack_template": ["自定义战斗/露西亚/逆冕/逆冕_大太刀.png", "自定义战斗/露西亚/逆冕/逆冕_小太刀.png"],
    },
    "里·超刻": {
        "name": "超刻",
        "type": "Attacker",
        "cls_name": "Hyperreal",
        "metadata": {
            "fire": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/里/超刻/矩阵_超刻.png",
            "人物索引/里/超刻/矩阵_超刻_终解.png",
            "人物索引/里/超刻/超刻.png",
            "人物索引/里/超刻/超刻_终解.png",
            "人物索引/里/超刻/矩阵队伍_超刻.png",
            "人物索引/里/超刻/矩阵队伍_超刻_终解.png",
        ],
        "attack_template": ["自定义战斗/里/超刻/超刻.png"],
        # 角色技能模板,用来自动释放三消
        "skill_template": {
            "red": {"识别信号球": {"template": ["信号球/超刻_红.png"]}},
            "blue": {"识别信号球": {"template": ["信号球/超刻_蓝.png"]}},
            "yellow": {"识别信号球": {"template": ["信号球/超刻_黄.png"]}},
        },
        # 策略配置（归一化 Step 3 首个数据落地）：核心被动=任意三消后消红球触发，
        # 优先为红球凑三消、跳过移球凑无关三连
        "profile": {
            "ball_target": "red",
            "ball_strategy": "target_first",
        },
    },
    "卡俄斯·卡俄斯": {
        "name": "卡俄斯",
        "type": "Attacker",
        "cls_name": "Chaos",
        "metadata": {"nihil": 100, "generation": 3},
        "template": ["人物索引/卡俄斯/卡俄斯/卡俄斯.png"],
        "attack_template": [
            "自定义战斗/卡俄斯/卡俄斯/卡俄斯.png",
            "自定义战斗/卡俄斯/卡俄斯/卡俄斯_圣胤.png",
        ],
    },
    "露娜·终焉": {
        "name": "终焉",
        "type": "Attacker",
        "cls_name": "Oblivion",
        "metadata": {
            "nihil": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/露娜/终焉/矩阵_终焉.png",
            "人物索引/露娜/终焉/矩阵_终焉_终解.png",
            "人物索引/露娜/终焉/矩阵_终焉_弥月寒调.png",
            "人物索引/露娜/终焉/矩阵_终焉_涂鸦法则.png",
            "人物索引/露娜/终焉/矩阵_终焉_罪妄月华.png",
            "人物索引/露娜/终焉/终焉.png",
            "人物索引/露娜/终焉/终焉_弥月寒调.png",
            "人物索引/露娜/终焉/终焉_涂鸦法则.png",
            "人物索引/露娜/终焉/终焉_璃蓝眸转.png",
            "人物索引/露娜/终焉/终焉_终解.png",
            "人物索引/露娜/终焉/终焉_罪妄月华.png",
            "人物索引/露娜/终焉/矩阵队伍_终焉.png",
            "人物索引/露娜/终焉/矩阵队伍_终焉_终解.png",
            "人物索引/露娜/终焉/矩阵队伍_终焉_弥月寒调.png",
            "人物索引/露娜/终焉/矩阵队伍_终焉_涂鸦法则.png",
            "人物索引/露娜/终焉/矩阵队伍_终焉_罪妄月华.png",
                    "人物索引/露娜/终焉/矩阵队伍_终焉_璃蓝眸转.png",
                    "人物索引/露娜/终焉/矩阵_终焉_璃蓝眸转.png",
                    "人物索引/露娜/终焉/肉鸽4_终焉.png",
            "人物索引/露娜/终焉/肉鸽4_终焉_弥月寒调.png",
            "人物索引/露娜/终焉/肉鸽4_终焉_涂鸦法则.png",
            "人物索引/露娜/终焉/肉鸽4_终焉_璃蓝眸转.png",
            "人物索引/露娜/终焉/肉鸽4_终焉_终解.png",
            "人物索引/露娜/终焉/肉鸽4_终焉_罪妄月华.png",
        ],
        "attack_template": ["自定义战斗/露娜/终焉/终焉.png"],
    },
    "比安卡·深痕": {
        "name": "深痕",
        "type": "Attacker",
        "cls_name": "Stigmata",
        "metadata": {
            "physical": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/比安卡/深痕/深痕.png",
            "人物索引/比安卡/深痕/深痕_拾梦白苑.png",
            "人物索引/比安卡/深痕/深痕_终解.png",
            "人物索引/比安卡/深痕/深痕_赤红璨烟.png",
            "人物索引/比安卡/深痕/深痕_逐魇幽芒.png",
            "人物索引/比安卡/深痕/矩阵_深痕.png",
            "人物索引/比安卡/深痕/矩阵_深痕_拾梦白苑.png",
            "人物索引/比安卡/深痕/矩阵_深痕_终解.png",
            "人物索引/比安卡/深痕/矩阵队伍_深痕.png",
            "人物索引/比安卡/深痕/矩阵队伍_深痕_拾梦白苑.png",
            "人物索引/比安卡/深痕/矩阵队伍_深痕_终解.png",
                    "人物索引/比安卡/深痕/矩阵队伍_深痕_赤红璨烟.png",
            "人物索引/比安卡/深痕/矩阵队伍_深痕_逐魇幽芒.png",
                    "人物索引/比安卡/深痕/矩阵_深痕_赤红璨烟.png",
            "人物索引/比安卡/深痕/矩阵_深痕_逐魇幽芒.png",
        ],
        "attack_template": [
            "自定义战斗/比安卡/深痕/深痕.png",
            "自定义战斗/比安卡/深痕/深痕_p2.png",
        ],
    },
    "拉弥亚·深谣": {
        "name": "深谣",
        "type": "Attacker",
        "cls_name": "LostLullaby",
        "metadata": {
            "dark": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/拉弥亚/深谣/深谣.png",
            "人物索引/拉弥亚/深谣/深谣_海渊殊色.png",
            "人物索引/拉弥亚/深谣/深谣_终解.png",
            "人物索引/拉弥亚/深谣/深谣_绛鳞游虹.png",
            "人物索引/拉弥亚/深谣/深谣_茕心溯愿.png",
            "人物索引/拉弥亚/深谣/矩阵_深谣.png",
            "人物索引/拉弥亚/深谣/矩阵_深谣_终解.png",
            "人物索引/拉弥亚/深谣/矩阵_深谣_茕心溯愿.png",
            "人物索引/拉弥亚/深谣/矩阵队伍_深谣.png",
            "人物索引/拉弥亚/深谣/矩阵队伍_深谣_终解.png",
            "人物索引/拉弥亚/深谣/矩阵队伍_深谣_茕心溯愿.png",
                    "人物索引/拉弥亚/深谣/矩阵队伍_深谣_海渊殊色.png",
            "人物索引/拉弥亚/深谣/矩阵队伍_深谣_绛鳞游虹.png",
                    "人物索引/拉弥亚/深谣/矩阵_深谣_海渊殊色.png",
            "人物索引/拉弥亚/深谣/矩阵_深谣_绛鳞游虹.png",
                    "人物索引/拉弥亚/深谣/肉鸽4_深谣.png",
            "人物索引/拉弥亚/深谣/肉鸽4_深谣_海渊殊色.png",
            "人物索引/拉弥亚/深谣/肉鸽4_深谣_终解.png",
            "人物索引/拉弥亚/深谣/肉鸽4_深谣_绛鳞游虹.png",
            "人物索引/拉弥亚/深谣/肉鸽4_深谣_茕心溯愿.png",
        ],
        "attack_template": [
            "自定义战斗/拉弥亚/深谣/深谣_p1.png",
            "自定义战斗/拉弥亚/深谣/深谣_p2.png",
        ],
    },
    "露西亚·深红囚影": {
        "name": "深红囚影",
        "type": "Attacker",
        "cls_name": "CrimsonWeave",
        "metadata": {
            "lightning": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/露西亚/深红囚影/深红囚影.png",
            "人物索引/露西亚/深红囚影/深红囚影_终解.png",
            "人物索引/露西亚/深红囚影/深红囚影_绛龙佑岁.png",
            "人物索引/露西亚/深红囚影/深红囚影_蚩龙渊渺.png",
            "人物索引/露西亚/深红囚影/深红囚影_赤樗椿.png",
            "人物索引/露西亚/深红囚影/矩阵_深红囚影.png",
            "人物索引/露西亚/深红囚影/矩阵_深红囚影_终解.png",
            "人物索引/露西亚/深红囚影/矩阵_深红囚影_赤樗椿.png",
            "人物索引/露西亚/深红囚影/矩阵队伍_深红囚影.png",
            "人物索引/露西亚/深红囚影/矩阵队伍_深红囚影_终解.png",
            "人物索引/露西亚/深红囚影/矩阵队伍_深红囚影_赤樗椿.png",
                    "人物索引/露西亚/深红囚影/矩阵队伍_深红囚影_绛龙佑岁.png",
            "人物索引/露西亚/深红囚影/矩阵队伍_深红囚影_蚩龙渊渺.png",
                    "人物索引/露西亚/深红囚影/矩阵_深红囚影_绛龙佑岁.png",
            "人物索引/露西亚/深红囚影/矩阵_深红囚影_蚩龙渊渺.png",
                    "人物索引/露西亚/深红囚影/肉鸽4_深红囚影.png",
            "人物索引/露西亚/深红囚影/肉鸽4_深红囚影_终解.png",
            "人物索引/露西亚/深红囚影/肉鸽4_深红囚影_绛龙佑岁.png",
            "人物索引/露西亚/深红囚影/肉鸽4_深红囚影_蚩龙渊渺.png",
            "人物索引/露西亚/深红囚影/肉鸽4_深红囚影_赤樗椿.png",
        ],
        "attack_template": ["自定义战斗/露西亚/深红囚影/深红囚影.png"],
    },
    "露西亚·誓焰": {
        "name": "誓焰",
        "type": "Attacker",
        "cls_name": "Pyroath",
        "metadata": {
            "fire": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/露西亚/誓焰/矩阵_誓焰.png",
            "人物索引/露西亚/誓焰/矩阵_誓焰_拂晓长誓.png",
            "人物索引/露西亚/誓焰/矩阵_誓焰_终解.png",
            "人物索引/露西亚/誓焰/誓焰.png",
            "人物索引/露西亚/誓焰/誓焰_光耀颂赞.png",
            "人物索引/露西亚/誓焰/誓焰_拂晓长誓.png",
            "人物索引/露西亚/誓焰/誓焰_粼海浮荧.png",
            "人物索引/露西亚/誓焰/誓焰_终解.png",
            "人物索引/露西亚/誓焰/矩阵队伍_誓焰.png",
            "人物索引/露西亚/誓焰/矩阵队伍_誓焰_拂晓长誓.png",
            "人物索引/露西亚/誓焰/矩阵队伍_誓焰_终解.png",
                    "人物索引/露西亚/誓焰/矩阵队伍_誓焰_光耀颂赞.png",
            "人物索引/露西亚/誓焰/矩阵队伍_誓焰_粼海浮荧.png",
                    "人物索引/露西亚/誓焰/矩阵_誓焰_光耀颂赞.png",
            "人物索引/露西亚/誓焰/矩阵_誓焰_粼海浮荧.png",
                    "人物索引/露西亚/誓焰/肉鸽4_誓焰.png",
            "人物索引/露西亚/誓焰/肉鸽4_誓焰_光耀颂赞.png",
            "人物索引/露西亚/誓焰/肉鸽4_誓焰_拂晓长誓.png",
            "人物索引/露西亚/誓焰/肉鸽4_誓焰_粼海浮荧.png",
            "人物索引/露西亚/誓焰/肉鸽4_誓焰_终解.png",
        ],
        "attack_template": ["自定义战斗/露西亚/誓焰/誓焰.png"],
    },
    "曲·启明": {
        "name": "启明",
        "type": "Attacker",
        "cls_name": "Shukra",
        "metadata": {
            "ice": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/曲/启明/启明.png",
            "人物索引/曲/启明/启明_梨缘韶华.png",
            "人物索引/曲/启明/启明_灰翎飞翩.png",
            "人物索引/曲/启明/启明_终解.png",
            "人物索引/曲/启明/矩阵_启明.png",
            "人物索引/曲/启明/矩阵_启明_梨缘韶华.png",
            "人物索引/曲/启明/矩阵_启明_终解.png",
            "人物索引/曲/启明/矩阵队伍_启明.png",
            "人物索引/曲/启明/矩阵队伍_启明_梨缘韶华.png",
            "人物索引/曲/启明/矩阵队伍_启明_终解.png",
                    "人物索引/曲/启明/矩阵队伍_启明_灰翎飞翩.png",
                    "人物索引/曲/启明/矩阵_启明_灰翎飞翩.png",
        ],
        "attack_template": ["自定义战斗/曲/启明/启明.png"],
        "skill_template": {
            "red": {"识别信号球": {"template": ["信号球/启明_红.png"]}},
            "blue": {"识别信号球": {"template": ["信号球/启明_蓝.png"]}},
            "yellow": {"识别信号球": {"template": ["信号球/启明_黄.png"]}},
        },
    },
    "比安卡·晖暮": {
        "name": "晖暮",
        "type": "Attacker",
        "cls_name": "Crepuscule",
        "metadata": {
            "dark": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/比安卡/晖暮/晖暮.png",
            "人物索引/比安卡/晖暮/晖暮_终解.png",
            "人物索引/比安卡/晖暮/晖暮_绯烬黯棘.png",
            "人物索引/比安卡/晖暮/晖暮_旖夜咏奏.png",
                    "人物索引/比安卡/晖暮/肉鸽4_晖暮.png",
            "人物索引/比安卡/晖暮/肉鸽4_晖暮_旖夜咏奏.png",
            "人物索引/比安卡/晖暮/肉鸽4_晖暮_终解.png",
            "人物索引/比安卡/晖暮/肉鸽4_晖暮_绯烬黯棘.png",
        ],
        "attack_template": ["自定义战斗/比安卡/晖暮/晖暮.png"],
    },
    "赛琳娜·希声": {
        "name": "希声",
        "type": "Attacker",
        "cls_name": "Pianissimo",
        "metadata": {
            "physical": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/赛琳娜/希声/希声.png",
            "人物索引/赛琳娜/希声/希声_终解.png",
            "人物索引/赛琳娜/希声/希声_缘纺祈糸.png",
        ],
        "attack_template": [
            "自定义战斗/赛琳娜/希声/希声.png",
            "自定义战斗/赛琳娜/希声/希声_p2.png",
        ],
        "skill_template": {
            "red": {"识别信号球": {"template": ["信号球/希声_红.png"]}},
            "blue": {"识别信号球": {"template": ["信号球/希声_蓝.png"]}},
            "yellow": {"识别信号球": {"template": ["信号球/希声_黄.png"]}},
        },
    },
    "维罗妮卡·铮骨": {
        "name": "铮骨",
        "type": "Support",
        "cls_name": "Aegis",
        "metadata": {
            "physical": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/维罗妮卡/铮骨/铮骨.png",
            "人物索引/维罗妮卡/铮骨/铮骨_冥神绶寂.png",
            "人物索引/维罗妮卡/铮骨/铮骨_终解.png",
        ],
        "attack_template": ["自定义战斗/维罗妮卡/铮骨/铮骨.png"],
    },
    "丽芙·霁梦": {
        "name": "霁梦",
        "type": "Attacker",
        "cls_name": "Limpidity",
        "metadata": {
            "lightning": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/丽芙/霁梦/霁梦.png",
            "人物索引/丽芙/霁梦/霁梦_终解.png",
            "人物索引/丽芙/霁梦/霁梦_莲歌行.png",
            "人物索引/丽芙/霁梦/霁梦_悠羽倾舞.png",
        ],
        "attack_template": ["自定义战斗/丽芙/霁梦/霁梦_普攻1.png"],
        "skill_template": {
            "red": {"识别信号球": {"template": ["信号球/霁梦红球.png"]}},
            "blue": {"识别信号球": {"template": ["信号球/霁梦蓝球.png"]}},
            "yellow": {"识别信号球": {"template": ["信号球/霁梦黄球.png"]}},
        },
    },
    "布偶熊·骇影": {
        "name": "骇影",
        "type": "Support",
        "cls_name": "Spectre",
        "metadata": {
            "ice": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/布偶熊/骇影/骇影.png",
            "人物索引/布偶熊/骇影/骇影_熊迹旅诗.png",
            "人物索引/布偶熊/骇影/骇影终解.png",
        ],
        "attack_template": ["自定义战斗/布偶熊/骇影/骇影.png"],
    },
    "莉莉丝·谬影": {
        "name": "谬影",
        "type": "Support",
        "cls_name": "Daemonissa",
        "metadata": {
            "dark": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/莉莉丝/谬影/谬影.png",
            "人物索引/莉莉丝/谬影/谬影_终解.png",
            "人物索引/莉莉丝/谬影/谬影_诡诈轮契.png",
        ],
        "attack_template": ["自定义战斗/莉莉丝/谬影/谬影.png"],
    },
    "亚里莎·回音": {
        "name": "回音",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "physical": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/亚里莎/回音/回音.png",
            "人物索引/亚里莎/回音/回音_暮色黯星.png",
            "人物索引/亚里莎/回音/回音_沙飞虹芒.png",
            "人物索引/亚里莎/回音/回音_终解.png",
            "人物索引/亚里莎/回音/回音_长夜瞭望.png",
        ],
        "attack_template": ["自定义战斗/亚里莎/回音/回音.png"],
    },
    "艾拉·万华": {
        "name": "万华",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "ice": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/艾拉/万华/万华.png",
            "人物索引/艾拉/万华/万华_滨海涟漪.png",
            "人物索引/艾拉/万华/万华_竞跃纷斓.png",
            "人物索引/艾拉/万华/万华_终解.png",
        ],
        "attack_template": ["自定义战斗/艾拉/万华/万华.png"],
    },
    "丽芙·流光": {
        "name": "流光",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "lightning": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/丽芙/流光/流光.png",
            "人物索引/丽芙/流光/流光_纺光同尘.png",
            "人物索引/丽芙/流光/流光_终解.png",
        ],
        "attack_template": ["自定义战斗/通用/浮游炮.png"],
    },
    "丽芙·仰光": {
        "name": "仰光",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "physical": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/丽芙/仰光/仰光.png",
            "人物索引/丽芙/仰光/仰光_深海少女.png",
            "人物索引/丽芙/仰光/仰光_终解.png",
        ],
        "attack_template": ["自定义战斗/通用/浮游炮.png"],
    },
    "丽芙·蚀暗": {
        "name": "蚀暗",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "physical": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/丽芙/蚀暗/蚀暗.png",
            "人物索引/丽芙/蚀暗/蚀暗_终解.png",
        ],
        "attack_template": ["自定义战斗/通用/浮游炮.png"],
    },
    "薇拉·瑰丽": {
        "name": "瑰丽",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "dark": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/薇拉/瑰丽/瑰丽.png",
            "人物索引/薇拉/瑰丽/瑰丽_终解.png",
        ],
        "attack_template": ["自定义战斗/通用/太刀.png"],
    },
    "阿德莱德·破渊": {
        "name": "破渊",
        "type": "Support",
        "cls_name": "Anabasis",
        "metadata": {
            "dark": 100,
            "generation": 3,
        },
        "template": ["人物索引/阿德莱德/破渊/破渊.png"],
        "attack_template": ["自定义战斗/阿德莱德/破渊/破渊.png"],
    },
    "21号·森息": {
        "name": "森息",
        "type": "Support",
        "cls_name": "Feral",
        "metadata": {
            "lightning": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/21号/森息/森息.png",
            "人物索引/21号/森息/森息_终解.png",
            "人物索引/21号/森息/矩阵_森息.png",
            "人物索引/21号/森息/矩阵_森息_终解.png",
            "人物索引/21号/森息/矩阵队伍_森息.png",
            "人物索引/21号/森息/矩阵队伍_森息_终解.png",
            "人物索引/21号/森息/肉鸽4_森息.png",
            "人物索引/21号/森息/肉鸽4_森息_终解.png",
        ],
        "attack_template": ["自定义战斗/21号/森息/森息.png"],
    },
    "万事·明觉": {
        "name": "明觉",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "ice": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/万事/明觉/明觉.png",
            "人物索引/万事/明觉/明觉_终解.png",
        ],
        "attack_template": ["自定义战斗/万事/明觉/明觉.png"],
    },
    "赛琳娜·幻奏": {
        "name": "幻奏",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "dark": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/赛琳娜/幻奏/幻奏.png",
            "人物索引/赛琳娜/幻奏/幻奏_晴喻天音.png",
            "人物索引/赛琳娜/幻奏/幻奏_梦隙流形.png",
            "人物索引/赛琳娜/幻奏/幻奏_终解.png",
        ],
        "attack_template": ["自定义战斗/赛琳娜/幻奏/幻奏.png"],
    },
    "七实·芒星之迹": {
        "name": "芒星之迹",
        "type": "Tank",
        "cls_name": "Startrail",
        "metadata": {
            "lightning": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/七实/芒星之迹/芒星之迹.png",
            "人物索引/七实/芒星之迹/芒星之迹_甜莓绯轮.png",
            "人物索引/七实/芒星之迹/芒星之迹_秘龙驰星.png",
            "人物索引/七实/芒星之迹/芒星之迹_终解.png",
            "人物索引/七实/芒星之迹/芒星之迹_虹夜漫游.png",
                    "人物索引/七实/芒星之迹/肉鸽4_芒星之迹.png",
            "人物索引/七实/芒星之迹/肉鸽4_芒星之迹_甜莓绯轮.png",
            "人物索引/七实/芒星之迹/肉鸽4_芒星之迹_秘龙驰星.png",
            "人物索引/七实/芒星之迹/肉鸽4_芒星之迹_终解.png",
            "人物索引/七实/芒星之迹/肉鸽4_芒星之迹_虹夜漫游.png",
        ],
        "attack_template": [
            "自定义战斗/七实/芒星之迹/芒星之迹.png",
            "自定义战斗/七实/芒星之迹/芒星之迹_p2.png",
        ],
    },
    "渡边·尘铭": {
        "name": "尘铭",
        "type": "Tank",
        "cls_name": "GeneralFight",
        "metadata": {
            "fire": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/渡边/尘铭/尘铭.png",
            "人物索引/渡边/尘铭/尘铭_终解.png",
            "人物索引/渡边/尘铭/尘铭_逐孽游骑.png",
        ],
        "attack_template": ["自定义战斗/渡边/尘铭/尘铭.png"],
    },
    "万事·明晰梦": {
        "name": "明晰梦",
        "type": "Tank",
        "cls_name": "LucidDreamer",
        "metadata": {
            "ice": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/万事/明晰梦/明晰梦.png",
            "人物索引/万事/明晰梦/明晰梦_冥土渡魂.png",
            "人物索引/万事/明晰梦/明晰梦_终解.png",
            "人物索引/万事/明晰梦/矩阵_明晰梦.png",
            "人物索引/万事/明晰梦/矩阵_明晰梦_冥土渡魂.png",
            "人物索引/万事/明晰梦/矩阵_明晰梦_终解.png",
            "人物索引/万事/明晰梦/矩阵队伍_明晰梦.png",
            "人物索引/万事/明晰梦/矩阵队伍_明晰梦_冥土渡魂.png",
            "人物索引/万事/明晰梦/矩阵队伍_明晰梦_终解.png",
        ],
        "attack_template": ["自定义战斗/万事/明晰梦/明晰梦.png"],
    },
    "罗塞塔·凛冽": {
        "name": "凛冽",
        "type": "Tank",
        "cls_name": "GeneralFight",
        "metadata": {
            "physical": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/罗塞塔/凛冽/凛冽.png",
            "人物索引/罗塞塔/凛冽/凛冽_尼刻US1000.png",
            "人物索引/罗塞塔/凛冽/凛冽_终解.png",
        ],
        "attack_template": ["自定义战斗/罗塞塔/凛冽/凛冽.png"],
    },
    "含英·檀心": {
        "name": "檀心",
        "type": "Tank",
        "cls_name": "GeneralFight",
        "metadata": {
            "physical": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/含英/檀心/檀心.png",
            "人物索引/含英/檀心/檀心_泠泫旖碧.png",
            "人物索引/含英/檀心/檀心_瑶云流华.png",
            "人物索引/含英/檀心/檀心_终解.png",
            "人物索引/含英/檀心/檀心_鸿韵绣春.png",
        ],
        "attack_template": ["自定义战斗/含英/檀心/檀心.png"],
    },
    "丽芙·极昼": {
        "name": "极昼",
        "type": "Support",
        "cls_name": "GeneralFight",
        "metadata": {
            "fire": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/丽芙/极昼/极昼.png",
            "人物索引/丽芙/极昼/极昼_祈晓织翼.png",
            "人物索引/丽芙/极昼/极昼_终解.png",
            "人物索引/丽芙/极昼/极昼_绮愿稚梦.png",
        ],
        "attack_template": ["自定义战斗/丽芙/极昼/极昼.png"],
    },
    "薇拉·灼惘": {
        "name": "灼惘",
        "type": "Support",
        "cls_name": "Geiravor",
        "metadata": {
            "fire": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/薇拉/灼惘/灼惘.png",
            "人物索引/薇拉/灼惘/灼惘_焰骸孤冕.png",
            "人物索引/薇拉/灼惘/灼惘_终解.png",
        ],
        "attack_template": [
            "自定义战斗/薇拉/灼惘/灼惘.png",
            "自定义战斗/薇拉/灼惘/灼惘_p2.png",
        ],
    },
    "七实·遥星之座": {
        "name": "遥星之座",
        "type": "Tank",
        "cls_name": "GeneralFight",
        "metadata": {
            "fire": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/七实/遥星之座/遥星之座.png",
            "人物索引/七实/遥星之座/遥星之座_终解.png",
        ],
        "attack_template": ["自定义战斗/七实/遥星之座/遥星之座.png"],
    },
    "薇拉·绯耀": {
        "name": "绯耀",
        "type": "Tank",
        "cls_name": "GeneralFight",
        "metadata": {
            "lightning": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/薇拉/绯耀/绯耀.png",
            "人物索引/薇拉/绯耀/绯耀_终解.png",
            "人物索引/薇拉/绯耀/绯耀_绮影凛然.png",
            "人物索引/薇拉/绯耀/绯耀_绯澜盛律.png",
        ],
        "attack_template": ["自定义战斗/薇拉/绯耀/绯耀.png"],
    },
    "伊什梅尔·幻日": {
        "name": "幻日",
        "type": "Support",
        "cls_name": "Parhelion",
        "metadata": {
            "nihil": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/伊什梅尔/幻日/幻日.png",
            "人物索引/伊什梅尔/幻日/幻日_夜诏终章.png",
            "人物索引/伊什梅尔/幻日/幻日_巫渺魂祀.png",
            "人物索引/伊什梅尔/幻日/幻日_终解.png",
                    "人物索引/伊什梅尔/幻日/肉鸽4_幻日.png",
            "人物索引/伊什梅尔/幻日/肉鸽4_幻日_夜诏终章.png",
            "人物索引/伊什梅尔/幻日/肉鸽4_幻日_巫渺魂祀.png",
            "人物索引/伊什梅尔/幻日/肉鸽4_幻日_终解.png",
        ],
        "attack_template": ["自定义战斗/伊什梅尔/幻日/幻日.png"],
    },
    "卡列尼娜·辉晓": {
        "name": "辉晓",
        "type": "Tank",
        "cls_name": "GeneralFight",
        "metadata": {
            "dark": 100,
            "generation": 0,
        },
        "template": [
            "人物索引/卡列尼娜/辉晓/辉晓.png",
            "人物索引/卡列尼娜/辉晓/辉晓_晓兔阗春.png",
            "人物索引/卡列尼娜/辉晓/辉晓_炸裂霓虹.png",
            "人物索引/卡列尼娜/辉晓/辉晓_终解.png",
        ],
        "attack_template": ["自定义战斗/卡列尼娜/辉晓/辉晓.png"],
    },
    "罗塞塔·极锋": {
        "name": "极锋",
        "type": "Tank",
        "cls_name": "Arete",
        "metadata": {
            "dark": 100,
            "generation": 2,
        },
        "template": [
            "人物索引/罗塞塔/极锋/极锋.png",
            "人物索引/罗塞塔/极锋/极锋_终解.png",
        ],
        "attack_template": [
            "自定义战斗/罗塞塔/极锋/极锋.png",
            "自定义战斗/罗塞塔/极锋/极锋_p2.png",
        ],
    },
    "涅缇娅·亡歌": {
        "name": "亡歌",
        "type": "Support",
        "cls_name": "Dirge",
        "metadata": {
            "nihil": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/涅缇娅/亡歌/亡歌.png",
            "人物索引/涅缇娅/亡歌/亡歌_终解.png",
        ],
        "attack_template": ["自定义战斗/涅缇娅/亡歌/亡歌.png"],
    },
    "神威·不落日": {
        "name": "不落日",
        "type": "Tank",
        "cls_name": "Aeternion",
        "metadata": {
            "fire": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/神威/不落日/不落日.png",
            "人物索引/神威/不落日/不落日_终解.png",
        ],
        "attack_template": [
            "自定义战斗/神威/不落日/不落日.png",
            "自定义战斗/神威/不落日/不落日_释能.png",
        ],
    },
    "海伦汀·安魂": {
        "name": "安魂",
        "type": "Support",
        "cls_name": "Lacrimosa",
        "metadata": {
            "lightning": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/海伦汀/安魂/安魂.png",
            "人物索引/海伦汀/安魂/安魂_终解.png",
        ],
        "attack_template": [
            "自定义战斗/海伦汀/安魂/安魂.png",
            "自定义战斗/海伦汀/安魂/安魂_核心.png",
        ],
    },
    "卡列尼娜·烬航": {
        "name": "烬航",
        "type": "Tank",
        "cls_name": "Effulgence",
        "metadata": {
            "physical": 100,
            "generation": 3,
        },
        "template": [
            "人物索引/卡列尼娜/烬航/烬航.png",
            "人物索引/卡列尼娜/烬航/烬航_终解.png",
        ],
        "attack_template": [
            "自定义战斗/卡列尼娜/烬航/烬航.png",
            "自定义战斗/卡列尼娜/烬航/烬航_p2.png",
        ],
    },
}
