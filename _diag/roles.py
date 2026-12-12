import sys, collections
sys.path.insert(0, "agent")
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.basics.selection.types import element_of

buckets = collections.defaultdict(list)
missing = []
for key, info in ROLE_ACTIONS.items():
    element = element_of(info)          # 传整个 role_info，element_of 自己取 metadata
    short = str(info.get("name") or "").strip()
    names = [key] + ([short] if short and short != key else [])
    if element:
        buckets[element].append((key, names))
    else:
        missing.append(key)

print("角色总数:", len(ROLE_ACTIONS), "| 无元素:", len(missing), missing[:5])
for el in ("physical", "fire", "ice", "lightning", "dark", "nihil"):
    groups = buckets.get(el) or []
    flat = sorted({n for _, ns in groups for n in ns})
    print(f"\n== {el}: {len(groups)} 角色 / {len(flat)} 名字")
    print("   " + " ".join(flat))
