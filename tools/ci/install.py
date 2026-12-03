from pathlib import Path
import argparse
import shutil
import sys

import jsonc

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_resource_hash import apply_resource_hashes

# 仓库根目录（本脚本位于 tools/ci/）
REPO_ROOT = Path(__file__).resolve().parents[2]
install_path = REPO_ROOT / "install"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="组装 install/ 安装包目录")
    parser.add_argument("version", nargs="?", default="v0.0.1", help="写入 interface.json 的版本号")
    parser.add_argument(
        "--no-resource-hash",
        action="store_true",
        help=(
            "不写入 resource.hash。maafw 的 hash 按目录遍历顺序计算，"
            "目标平台与构建平台的文件系统遍历顺序不同时（如 macOS 包在 ubuntu 上构建）"
            "写进去的值与目标平台运行时算出的不一致，应跳过"
        ),
    )
    return parser.parse_args(argv)


# 安装包资源（原 assets/ 下内容，现位于仓库根目录）
RESOURCE_ITEMS = (
    "agent",
    "resource",
    "tasks",
    "options",
    "i18n",
    "interface.json",
)

# agent 打包时排除开发/测试文件
_AGENT_COPY_IGNORE = shutil.ignore_patterns(
    "tests",
    "test_support",
    "pytest.ini",
    ".pytest_cache",
    "pytest-cache-files-*",
    "__pycache__",
    "*.pyc",
)


def install_resource(version: str, *, write_hash: bool = True):
    for name in RESOURCE_ITEMS:
        src = REPO_ROOT / name
        dst = install_path / name
        if src.is_dir():
            ignore = _AGENT_COPY_IGNORE if name == "agent" else None
            shutil.copytree(src, dst, dirs_exist_ok=True, ignore=ignore)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    shutil.copy2(
        REPO_ROOT / "logo.png",
        install_path / "logo.png",
    )
    shutil.copy2(
        REPO_ROOT / "CFA_setting.json",
        install_path / "CFA_setting.json",
    )

    interface_path = install_path / "interface.json"
    with open(interface_path, "r", encoding="utf-8") as f:
        interface = jsonc.load(f)

    interface["version"] = version
    if not write_hash:
        # 源文件里若残留 hash，跨平台构建发出去必然对不上，直接清掉
        for entry in interface.get("resource", []):
            if isinstance(entry, dict):
                entry.pop("hash", None)
    with open(interface_path, "w", encoding="utf-8") as f:
        jsonc.dump(interface, f, ensure_ascii=False, indent=4)

    # hash 依赖构建机的文件系统遍历顺序，跨平台构建时与目标平台不一致，故可跳过
    if write_hash:
        comment = apply_resource_hashes(interface_path, root=install_path)
        print(comment)
    else:
        print("skip resource hash: 目标平台与构建平台的文件系统遍历顺序不同")


def install_chores():
    shutil.copy2(
        REPO_ROOT / "README.md",
        install_path,
    )
    shutil.copy2(
        REPO_ROOT / "LICENSE",
        install_path,
    )
    shutil.copy2(
        REPO_ROOT / "AUTHORS.md",
        install_path,
    )
    # 默认简体副本（兼容未解析 i18n 的 Client）；多语言正文在 i18n/<lang>/
    shutil.copy2(
        REPO_ROOT / "i18n" / "zh_cn" / "DISCLAIMER.md",
        install_path / "DISCLAIMER.md",
    )
    shutil.copy2(
        REPO_ROOT / "i18n" / "zh_cn" / "CONTACT.md",
        install_path / "CONTACT.md",
    )
    for lang in ("zh_cn", "zh_tw"):
        src = REPO_ROOT / "i18n" / lang
        dst = install_path / "i18n" / lang
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("CONTACT.md", "DISCLAIMER.md"):
            shutil.copy2(src / name, dst / name)
    shutil.copy2(
        install_path / "logo.png",
        install_path / "dashboard.png",
    )


if __name__ == "__main__":
    args = parse_args()
    install_resource(args.version, write_hash=not args.no_resource_hash)
    install_chores()
