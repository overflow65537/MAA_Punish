// 生成可直接调试的固定 ROI 节点。只在修改棋盘布局或识别参数时运行。
import { writeFileSync } from "node:fs";

const output = new URL("../resource/base/pipeline/GuardianBoard.jsonc", import.meta.url);
// 从起点顺时针排列的底座中心。
const centers = [
    [690, 233], [821, 266], [959, 300], [1102, 338],
    [1153, 417], [1043, 461], [890, 421], [773, 465],
    [650, 510], [501, 467], [361, 423], [232, 383],
    [230, 306], [347, 267], [458, 233], [566, 201],
];
const cells = centers.map((_, i) => "维系者_格" + String(i).padStart(2, "0"));
const rewards = ["战斗任务", "废弃仓库", "支援箱"];

function node(name, type, param) {
    const value = JSON.stringify({ recognition: { type, param } }).replaceAll('":', '": ').replaceAll(",", ", ");
    return `    "${name}": ${value}`;
}

const groups = [node("维系者_棋盘", "And", { all_of: cells })];
centers.forEach(([x, y], index) => {
    const cell = cells[index];
    const name = (suffix) => `${cell}_${suffix}`;
    const label = [x - 39, y - 46, 78, 26];
    const icon = [x - 34, y - 58, 68, 68];
    const ocr = { only_rec: true, threshold: 0.75 };
    const nodes = [
        node(cell, "Or", { any_of: ["当前位置", ...rewards, "未探索", "格名"].map(name) }),
        node(name("当前位置"), "And", { all_of: ["棋子外圈", "棋子就位", "脚下格名"].map(name) }),
        node(name("棋子外圈"), "TemplateMatch", {
            roi: [x - 47, y - 94, 95, 95], template: "维系者行动/棋子外圈.png", green_mask: true, threshold: 0.68,
        }),
        // 预览时蓝圈移到预计落点，其他时候蓝圈和棋子分离说明仍在移动。
        node(name("棋子就位"), "Or", { any_of: [name("底座高亮"), "维系者_正在预览"] }),
        node(name("底座高亮"), "ColorMatch", {
            roi: [x - 56, y - 15, 112, 30], lower: [0, 90, 144], upper: [159, 255, 255], count: 300,
        }),
        node(name("脚下格名"), "OCR", { roi: [x - 39, y - 13, 78, 26], ...ocr }),
        ...rewards.map((event) => node(name(event), "TemplateMatch", {
            roi: icon, template: `维系者行动/${event}.png`, threshold: 0.78,
        })),
        // 只有底座可见且上方无标记才算未探索，OCR 失败不算。
        node(name("未探索"), "And", { all_of: ["格名空白", "底座可见"].map(name) }),
        node(name("格名空白"), "ColorMatch", {
            roi: label, lower: [0, 0, 0], upper: [105, 255, 255], count: 2004,
        }),
        node(name("底座可见"), "ColorMatch", {
            roi: [x - 42, y + 8, 84, 14], lower: [41, 41, 41], upper: [255, 255, 255], count: 45,
        }),
        node(name("格名"), "OCR", { roi: label, ...ocr }),
    ];
    groups.push(nodes.join(",\n"));
});

const header = "// 由 node tools/gen_guardian_board.mjs 生成。格00 为起点，按顺时针编号。";
writeFileSync(output, `{\n    ${header}\n${groups.join(",\n\n")}\n}\n`);
