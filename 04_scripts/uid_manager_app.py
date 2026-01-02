from pathlib import Path
import yaml
import pandas as pd
import re
import streamlit as st
from difflib import SequenceMatcher

# === Paths & YAML helpers ===
DEFAULT_EXERCISES_PATH = Path("02_configs/exercises.yml")
DEFAULT_UID_PATH = Path("02_configs/uid.yml")

def load_yaml(path: Path):
    try:
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
    except Exception:
        pass
    return None

def save_yaml(path: Path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    except Exception:
        pass

# === List/alias helpers ===
def to_list_from_comma(v):
    """Normalize values to a list of strings by splitting on English/Chinese commas."""
    if v is None:
        return []
    if isinstance(v, list):
        out = []
        for item in v:
            if item is None:
                continue
            if isinstance(item, str):
                parts = re.split(r"[,，\uFF0C]", item)
                out.extend([p.strip() for p in parts if p and p.strip()])
            else:
                out.append(str(item))
        # de-duplicate while preserving order
        seen = set()
        res = []
        for x in out:
            if x not in seen:
                seen.add(x)
                res.append(x)
        return res
    if isinstance(v, str):
        parts = re.split(r"[,，\uFF0C]", v)
        return [p.strip() for p in parts if p and p.strip()]
    return [str(v)]

def normalize_exercises_inplace(exs):
    """Ensure exercises' aliases_cn is a YAML list (split if comma-separated). Returns True if changed."""
    changed = False
    try:
        for ex in exs:
            if isinstance(ex, dict) and "aliases_cn" in ex:
                before = ex.get("aliases_cn")
                after = to_list_from_comma(before)
                if before != after:
                    ex["aliases_cn"] = after
                    changed = True
    except Exception:
        pass
    return changed

# --- Helper: Score exercise for duplicate keep ---
def score_exercise_for_keep(ex: dict) -> tuple:
    """Higher score means better candidate to keep.
    Score by presence of key fields and alias count; tie-breaker by larger UID number.
    """
    score = 0
    for field in ("equipment", "bodypart", "difficulty", "movement_type", "notes"):
        if ex.get(field):
            score += 1
    aliases = ex.get("aliases_cn")
    if isinstance(aliases, list):
        score += len([a for a in aliases if a])
    # tie-breaker: prefer larger numeric uid (newer) if present
    try:
        import re as _re
        uid_num = int(_re.sub(r"\D+", "", str(ex.get("uid", "0"))) or 0)
    except Exception:
        uid_num = 0
    return (score, uid_num)

def build_duplicate_preview_by_name(exercises: list[dict]):
    """Group by exact name_cn. For each group with len>1, choose the best to keep and list others to delete."""
    from collections import defaultdict
    groups = defaultdict(list)
    for ex in exercises:
        name = str(ex.get("name_cn", "")).strip()
        if not name:
            continue
        groups[name].append(ex)
    preview = []
    for name, items in groups.items():
        if len(items) <= 1:
            continue
        primary = max(items, key=score_exercise_for_keep)
        dup_uids = [e.get("uid") for e in items if e is not primary]
        preview.append({
            "name": name,
            "keep_uid": primary.get("uid"),
            "delete_uids": [u for u in dup_uids if u],
        })
    return preview

def generate_new_uid(exercises):
    """自动生成新的唯一 UID，例如 UID0001、UID0029。"""
    existing = [ex.get("uid") for ex in exercises if isinstance(ex.get("uid"), str)]
    prefix = "UID"
    nums = []
    for uid in existing:
        m = re.match(rf"{prefix}(\d+)", uid)
        if m:
            nums.append(int(m.group(1)))
    new_num = max(nums) + 1 if nums else 1
    return f"{prefix}{new_num:04d}"

# === Session defaults ===
if "selected_uids" not in st.session_state:
    st.session_state["selected_uids"] = set()
if "bodypart_filter" not in st.session_state:
    st.session_state["bodypart_filter"] = "全部"
if "name_cn_filter" not in st.session_state:
    st.session_state["name_cn_filter"] = ["全部"]

# === Load data ===
if "exercises" not in st.session_state:
    st.session_state["exercises"] = load_yaml(DEFAULT_EXERCISES_PATH) or []
exercises = st.session_state["exercises"]
# Normalize aliases_cn to YAML list form on load
if normalize_exercises_inplace(exercises):
    save_yaml(DEFAULT_EXERCISES_PATH, exercises)

# Load uid.yml once into session and expose a local alias
if "uid_data" not in st.session_state:
    st.session_state["uid_data"] = load_yaml(DEFAULT_UID_PATH) or {}
uid_data = st.session_state["uid_data"]

# === Helper to collect unique values from uid.yml (flexible structure) ===
def collect_unique(uid_data_obj, field):
    vals = set()
    if isinstance(uid_data_obj, dict) and field in uid_data_obj and isinstance(uid_data_obj[field], list):
        vals.update(str(v).strip() for v in uid_data_obj[field] if v not in (None, ""))
        return sorted(vals)
    def extract(obj):
        if isinstance(obj, dict):
            if field in obj:
                v = obj[field]
                if isinstance(v, list):
                    vals.update(str(x).strip() for x in v if x not in (None, ""))
                elif v not in (None, ""):
                    vals.add(str(v).strip())
            for sub in obj.values():
                extract(sub)
        elif isinstance(obj, list):
            for it in obj:
                extract(it)
    extract(uid_data_obj)
    return sorted(vals)

bodypart_filter = st.session_state.get("bodypart_filter", "全部")
name_cn_filter = st.session_state.get("name_cn_filter", ["全部"])

# === 确保 exercises 已加载 ===
if "exercises" not in st.session_state:
    st.session_state["exercises"] = load_yaml(DEFAULT_EXERCISES_PATH) or []
exercises = st.session_state["exercises"]

# === 动态列检测 ===
# 从所有动作中提取出现过的键（字段名）
all_fields = sorted({k for ex in exercises for k in ex.keys()})

# 保证 uid 和 name_cn 在最前
ordered_fields = ["uid", "name_cn"] + [f for f in all_fields if f not in ("uid", "name_cn")]

# 动态生成 DataFrame
ex_rows = []
for ex in exercises:
    row = {field: ex.get(field, "") for field in ordered_fields}
    # 所有 list 字段都转为字符串（兼容 data_editor）
    for key, val in row.items():
        if isinstance(val, list):
            row[key] = ", ".join(str(v) for v in val)
    ex_rows.append(row)

ex_df = pd.DataFrame(ex_rows)

# ——— Persistent working copy across reruns ———
ex_signature = (len(exercises), tuple(sorted(str(ex.get("uid","")) for ex in exercises)))
need_rebuild = (
    "working_df" not in st.session_state
    or not isinstance(st.session_state["working_df"], pd.DataFrame)
    or st.session_state.get("working_df_signature") != ex_signature
    or st.session_state.get("force_rebuild_working_df", False)
)
if need_rebuild:
    st.session_state["working_df"] = ex_df.copy()
    st.session_state["working_df_signature"] = ex_signature
    st.session_state["force_rebuild_working_df"] = False
else:
    # Ensure working_df has all columns that ex_df has (schema drift safe)
    missing_cols = [c for c in ex_df.columns if c not in st.session_state["working_df"].columns]
    for c in missing_cols:
        st.session_state["working_df"][c] = ex_df.get(c, "")
    # Also drop columns no longer in ex_df
    st.session_state["working_df"] = st.session_state["working_df"][ex_df.columns]

# 动态构造列配置
colcfg = {"selected": st.column_config.CheckboxColumn("选择")}
for field in ordered_fields:
    sample_val = next((ex.get(field) for ex in exercises if ex.get(field) not in [None, ""]), "")
    if field == "uid":
        colcfg[field] = st.column_config.TextColumn("uid")
    elif field == "equipment":
        colcfg[field] = st.column_config.SelectboxColumn("equipment", options=[""] + collect_unique(uid_data, "equipment"))
    elif field == "bodypart":
        colcfg[field] = st.column_config.SelectboxColumn("bodypart", options=[""] + collect_unique(uid_data, "bodypart"))
    elif field == "aliases_cn":
        colcfg[field] = st.column_config.TextColumn("aliases_cn", help="用逗号分隔；保存时会写成 YAML 列表")
    elif isinstance(sample_val, (int, float)):
        colcfg[field] = st.column_config.NumberColumn(field)
    else:
        colcfg[field] = st.column_config.TextColumn(field)

# 为每行添加选中列（基于 uid 保存选中状态），并将其作为第一列
working_df = st.session_state["working_df"]
if not working_df.empty:
    working_df = working_df.copy()
    if "selected" not in working_df.columns:
        working_df.insert(0, "selected", working_df["uid"].apply(lambda u: u in st.session_state["selected_uids"]))
    else:
        working_df["selected"] = working_df["uid"].apply(lambda u: u in st.session_state["selected_uids"])
else:
    working_df["selected"] = False

# 根据筛选条件过滤 working_df
base_view = working_df.copy()
filtered_df = base_view
if bodypart_filter != "全部":
    filtered_df = filtered_df[filtered_df["bodypart"] == bodypart_filter]
if name_cn_filter and "全部" not in name_cn_filter:
    filtered_df = filtered_df[filtered_df["name_cn"].isin(name_cn_filter)]

# === Baseline for editor diff (persisted across reruns) ===
# Keep the exact DataFrame the user saw when the editor rendered, to diff reliably after the edit.
def _same_schema(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    try:
        return list(a.columns) == list(b.columns)
    except Exception:
        return False
if "editor_baseline" not in st.session_state or not isinstance(st.session_state["editor_baseline"], pd.DataFrame):
    st.session_state["editor_baseline"] = filtered_df.copy()
else:
    # Recreate baseline if schema or index diverges (e.g., after add/delete/filter change)
    baseline_ok = _same_schema(st.session_state["editor_baseline"], filtered_df) and st.session_state["editor_baseline"].index.equals(filtered_df.index)
    if not baseline_ok:
        st.session_state["editor_baseline"] = filtered_df.copy()

# === 页面渲染 ===
st.title("🏋️ 动作管理器（UID Manager）")

# === 字段管理器（Schema Manager） ===
with st.expander("🧩 字段管理器（Schema Manager）", expanded=True):
    st.markdown("**当前所有字段：**")
    st.code(", ".join(ordered_fields), language="text")
    st.divider()
    st.markdown("**添加新字段**")
    col_add1, col_add2, col_add3 = st.columns([2,2,1])
    with col_add1:
        new_field_name = st.text_input("新字段名", key="schema_new_field")
    with col_add2:
        new_field_default = st.text_input("默认值（可选）", key="schema_new_field_default")
    with col_add3:
        add_field_btn = st.button("添加字段", key="add_field_btn")
    if add_field_btn:
        field = new_field_name.strip()
        if not field:
            st.warning("请输入字段名。")
        elif field in ordered_fields:
            st.warning("该字段已存在。")
        elif field in ("uid", "name_cn"):
            st.warning("不能添加保留字段。")
        else:
            # Add to all exercises
            default_val = new_field_default if new_field_default != "" else ""
            for ex in st.session_state["exercises"]:
                ex[field] = default_val
            save_yaml(DEFAULT_EXERCISES_PATH, st.session_state["exercises"])
            st.success(f"已添加字段：{field}")
            st.rerun()
    st.divider()
    st.markdown("**删除现有字段**")
    deleteable_fields = [f for f in ordered_fields if f not in ("uid", "name_cn")]
    col_del1, col_del2 = st.columns([2,1])
    with col_del1:
        field_to_delete = st.selectbox("选择要删除的字段", options=[""] + deleteable_fields, key="schema_del_field")
    with col_del2:
        del_field_btn = st.button("删除字段", key="del_field_btn")
    if del_field_btn:
        field = field_to_delete.strip()
        if not field:
            st.warning("请选择要删除的字段。")
        elif field not in deleteable_fields:
            st.warning("不能删除该字段。")
        else:
            for ex in st.session_state["exercises"]:
                if field in ex:
                    del ex[field]
            save_yaml(DEFAULT_EXERCISES_PATH, st.session_state["exercises"])
            st.success(f"已删除字段：{field}")
            st.rerun()


st.subheader("🆕 新建动作")
# 新建动作按钮：基于当前所有字段动态生成新动作（所有字段均为空/默认）
if st.button("➕ 新建动作"):
    new_uid = generate_new_uid(exercises)
    # 用所有当前字段，uid为新，其他为空/默认
    new_entry = {field: "" for field in ordered_fields}
    new_entry["uid"] = new_uid
    # Ensure aliases_cn is a list if present
    if "aliases_cn" in new_entry and isinstance(new_entry["aliases_cn"], str):
        new_entry["aliases_cn"] = []
    st.session_state["exercises"].append(new_entry)
    save_yaml(DEFAULT_EXERCISES_PATH, st.session_state["exercises"])
    st.success(f"已创建新动作：{new_uid}")
    st.rerun()


# 显示当前加载状态
st.caption(f"已加载 {len(ex_df)} 个动作，筛选后剩余 {len(filtered_df)} 个。")

# 显示主表格
if not filtered_df.empty:
    edited_df = st.data_editor(
        filtered_df,
        column_config=colcfg,
        hide_index=True,
        use_container_width=True,
        key="exercise_editor"
    )

    # 将“已选中”持久化到 session，避免下一次 rerun 丢失
    if "selected" in edited_df.columns:
        st.session_state["selected_uids"] = set(edited_df.loc[edited_df["selected"] == True, "uid"].tolist())
    else:
        st.session_state["selected_uids"] = set()

    # === 删除选中动作（放在表格之后，确保拿到最新状态）===
    st.subheader("🗑️ 删除选中动作")
    if st.button("❌ 删除选中动作"):
        selected_uids = set(st.session_state.get("selected_uids", set()))
        if selected_uids:
            before_n = len(st.session_state["exercises"])
            st.session_state["exercises"] = [
                ex for ex in st.session_state["exercises"]
                if ex.get("uid") not in selected_uids
            ]
            removed_n = before_n - len(st.session_state["exercises"])
            save_yaml(DEFAULT_EXERCISES_PATH, st.session_state["exercises"])
            # Clear selection and force working_df to rebuild next run
            st.session_state["selected_uids"] = set()
            st.session_state["force_rebuild_working_df"] = True
            st.success(f"✅ 已删除 {removed_n} 个动作")
            st.rerun()
        else:
            st.warning("未选择任何动作。")

    # ——— Commit edits (baseline-diff, resilient to reruns) ———
    if "editor_baseline" in st.session_state and isinstance(st.session_state["editor_baseline"], pd.DataFrame):
        baseline = st.session_state["editor_baseline"]
        compare_cols = [c for c in edited_df.columns if c in baseline.columns and c != "selected"]
        # Only proceed if any cell changed vs. the baseline the user actually edited
        changed = False
        if edited_df.shape == baseline.shape and list(edited_df.columns) == list(baseline.columns) and edited_df.index.equals(baseline.index):
            changed = not edited_df[compare_cols].equals(baseline[compare_cols])
        else:
            # schema/index changed -> treat as changed
            changed = True
        if changed:
            # 1) write back to working_df by uid
            wd = st.session_state["working_df"]
            if "uid" in edited_df.columns:
                edited_map = {row["uid"]: row for _, row in edited_df.iterrows()}
                uid_idx = {u: i for i, u in enumerate(wd["uid"].tolist()) if pd.notna(u)}
                for uid_key, row in edited_map.items():
                    if uid_key in uid_idx:
                        i = uid_idx[uid_key]
                        for col in compare_cols:
                            wd.at[i, col] = row[col]
            st.session_state["working_df"] = wd
            # 2) merge working_df -> exercises (drop transient 'selected')
            wd_no_selected = st.session_state["working_df"].drop(columns=[c for c in ["selected"] if c in st.session_state["working_df"].columns], errors="ignore")
            new_exercises = []
            for _, r in wd_no_selected.iterrows():
                uid_val = r.get("uid")
                ex = next((e for e in st.session_state["exercises"] if e.get("uid") == uid_val), None)
                if ex is None:
                    ex = {}
                for k, v in r.items():
                    if pd.isna(v):
                        continue
                    ex[k] = v
                new_exercises.append(ex)
            st.session_state["exercises"] = new_exercises
            # Normalize list-like fields (aliases_cn) before persisting to YAML
            normalize_exercises_inplace(st.session_state["exercises"])
            save_yaml(DEFAULT_EXERCISES_PATH, st.session_state["exercises"])
            # 3) update baseline to the latest editor value so next edit diffs correctly
            st.session_state["editor_baseline"] = edited_df.copy()
            st.toast("💾 已自动保存修改", icon="✅")
else:
    st.info("暂无符合条件的动作。")

#
# === 检查日志中未注册的动作 ===
st.divider()
st.subheader("🧩 检查日志中未注册的动作")

# 初始化未注册动作集合，防止首次加载时报错
if "unregistered" not in st.session_state:
    st.session_state["unregistered"] = set()
unregistered = st.session_state["unregistered"]

if st.button("扫描 01_data/logs"):
    from pathlib import Path
    logs_dir = Path("01_data/logs")
    logs_names = set()
    # 1. Iterate all .xlsx files
    xlsx_files = list(logs_dir.glob("*.xlsx"))
    for file in xlsx_files:
        try:
            df = pd.read_excel(file)
        except Exception as e:
            st.warning(f"⚠️ 无法读取 {file}: {e}")
            continue
        # 3. Find columns whose name includes 'name' or 'name_cn'
        col_candidates = [c for c in df.columns if ("name" in str(c)) or ("name_cn" in str(c))]
        # 4. For each such column, collect all non-null, non-empty cell values that contain Chinese
        for c in col_candidates:
            vals = df[c].dropna()
            for v in vals:
                vstr = str(v).strip()
                if vstr and re.search(r"[\u4e00-\u9fa5]", vstr):
                    logs_names.add(vstr)
    # 6. Build set from exercises: name_cn and aliases_cn
    exercises_names = set()
    for ex in exercises:
        nc = ex.get("name_cn")
        if nc:
            exercises_names.add(str(nc).strip())
        aliases = ex.get("aliases_cn")
        if isinstance(aliases, list):
            for a in aliases:
                if a:
                    exercises_names.add(str(a).strip())
        elif aliases:
            exercises_names.add(str(aliases).strip())
    # 7. Compute difference
    unregistered = logs_names - exercises_names
    # Persist unregistered set in session_state
    st.session_state["unregistered"] = unregistered
    # 8. Display result
    if unregistered:
        st.write(f"日志中出现但未注册的动作数量: {len(unregistered)}")
        st.write(sorted(unregistered))
    else:
        st.success("✅ 所有日志动作均已注册")

with st.expander('🧩 未注册动作处理器', expanded=True):
    if unregistered:
        st.subheader('⚙️ 快速处理未注册动作')

        def fuzzy_match_name(name, exercises, threshold=0.7):
            matches = []
            try:
                for ex in exercises:
                    # Check name_cn
                    name_cn = ex.get("name_cn", "")
                    if isinstance(name_cn, str) and name_cn:
                        score = SequenceMatcher(None, name, name_cn).ratio()
                        if score >= threshold:
                            matches.append((score, name_cn, ex.get("uid", "")))
                    # Check aliases_cn list
                    aliases = ex.get("aliases_cn", [])
                    if isinstance(aliases, list):
                        for alias in aliases:
                            if not alias or not isinstance(alias, str):
                                continue
                            score = SequenceMatcher(None, name, alias).ratio()
                            if score >= threshold:
                                matches.append((score, alias, ex.get("uid", "")))
                matches = sorted(matches, key=lambda x: x[0], reverse=True)
                return matches[:3]
            except Exception:
                return []

        # Store user choices in session state to persist selections
        if "unregistered_choices" not in st.session_state:
            st.session_state["unregistered_choices"] = {}
        if "unregistered_alias_targets" not in st.session_state:
            st.session_state["unregistered_alias_targets"] = {}

        # Prepare list of existing name_cn for alias target selection
        existing_name_cn = [ex.get("name_cn", "") for ex in exercises if ex.get("name_cn")]
        existing_name_cn = sorted(set(existing_name_cn))

        for name in sorted(unregistered):
            with st.container():
                st.markdown(f"**未注册动作：** {name}")
                matches = fuzzy_match_name(name, exercises)
                if matches:
                    st.markdown("可能的匹配（相似度，动作名，UID）：")
                    for score, match_name, uid in matches:
                        st.markdown(f"- {score:.2f}，{match_name}，{uid}")
                else:
                    st.markdown("_无相似匹配_")

                choice_key = f"choice_{name}"
                alias_target_key = f"alias_target_{name}"

                choice = st.radio(
                    "请选择处理方式",
                    options=['添加为新动作', '作为别名'],
                    key=choice_key,
                    index=0
                )
                st.session_state["unregistered_choices"][name] = choice

                if choice == '作为别名':
                    selected_target = st.selectbox(
                        "选择目标动作（作为别名）",
                        options=[""] + existing_name_cn,
                        key=alias_target_key
                    )
                    st.session_state["unregistered_alias_targets"][name] = selected_target
                else:
                    st.session_state["unregistered_alias_targets"][name] = ""

        if st.button('💾 应用更改'):
            try:
                changed = False
                for name in sorted(unregistered):
                    choice = st.session_state["unregistered_choices"].get(name, '添加为新动作')
                    if choice == '添加为新动作':
                        new_uid = generate_new_uid(exercises)
                        new_entry = {"uid": new_uid, "name_cn": name}
                        exercises.append(new_entry)
                        changed = True
                    elif choice == '作为别名':
                        target_name = st.session_state["unregistered_alias_targets"].get(name, "")
                        if not target_name:
                            st.warning(f"未为别名 '{name}' 选择目标动作，跳过。")
                            continue
                        # Find target exercise by name_cn
                        target_ex = next((ex for ex in exercises if ex.get("name_cn") == target_name), None)
                        if target_ex is None:
                            st.warning(f"未找到目标动作 '{target_name}'，跳过。")
                            continue
                        aliases = target_ex.get("aliases_cn")
                        if not isinstance(aliases, list):
                            aliases = []
                        if name not in aliases:
                            aliases.append(name)
                            target_ex["aliases_cn"] = aliases
                            changed = True
                if changed:
                    save_yaml(DEFAULT_EXERCISES_PATH, exercises)
                    st.success('✅ 已更新 exercises.yml')
                    st.rerun()
                else:
                    st.info("无更改需要保存。")
            except Exception as e:
                st.error(f"应用更改时出错: {e}")
# === 动作清理与优化工具 ===
st.divider()
st.subheader("🧩 动作清理与优化工具")

REQUIRED_FIELDS = {
    "uid": "",
    "name_cn": "",
    "aliases_cn": [],
    "bodypart": "",
    "equipment": "",
    "difficulty": "",
    "movement_type": "",
    "stabilizer_muscles": [],
    "synergist_muscles": [],
    "notes": ""
}
# —— 两个动作合并：将源动作的名称和所有别名并入目标为别名 ——
st.markdown("### 🔀 合并两个动作（名称和别名 → 目标别名）")

# 构建下拉选项（显示 name_cn 与 uid），便于唯一定位
def _display_ex_label(ex: dict) -> str:
    n = str(ex.get("name_cn") or "").strip()
    u = str(ex.get("uid") or "").strip()
    return f"{n} ({u})" if n else f"{u}"

_all_labels = [_display_ex_label(ex) for ex in exercises]
_label_to_uid = { _display_ex_label(ex): ex.get("uid") for ex in exercises }

col_m1, col_m2, col_m3 = st.columns([2,2,1])
with col_m1:
    merge_src_label = st.selectbox("源动作（其名称和别名将并入目标）", options=[""] + _all_labels, key="merge_src_label")
with col_m2:
    merge_dst_label = st.selectbox("目标动作（添加别名到此）", options=[""] + _all_labels, key="merge_dst_label")
with col_m3:
    merge_delete_src = st.checkbox("合并后删除源动作", value=False, key="merge_delete_src")

if st.button("执行合并", key="merge_exec"):
    src_uid = _label_to_uid.get(merge_src_label, "")
    dst_uid = _label_to_uid.get(merge_dst_label, "")

    if not src_uid or not dst_uid:
        st.warning("请同时选择源动作和目标动作。")
    elif src_uid == dst_uid:
        st.warning("源与目标不能相同。")
    else:
        src_ex = next((e for e in exercises if e.get("uid") == src_uid), None)
        dst_ex = next((e for e in exercises if e.get("uid") == dst_uid), None)
        if src_ex is None or dst_ex is None:
            st.error("未找到所选动作。")
        else:
            # 源动作的 name_cn 和所有别名都要并入目标的别名列表
            src_name = str(src_ex.get("name_cn") or "").strip()
            src_aliases = src_ex.get("aliases_cn")
            if not isinstance(src_aliases, list):
                src_aliases = [] if not src_aliases else [src_aliases]
            # 合并的候选别名：包括源name_cn和所有源别名
            merge_names = [src_name] if src_name else []
            merge_names += [a for a in src_aliases if a and isinstance(a, str)]
            # 目标动作的别名列表
            dst_aliases = dst_ex.get("aliases_cn")
            if not isinstance(dst_aliases, list):
                dst_aliases = [] if not dst_aliases else [dst_aliases]
            dst_name = str(dst_ex.get("name_cn") or "").strip()
            # 合并并去重，排除目标自身 name_cn 和空字符串
            combined_aliases = dst_aliases.copy()
            for n in merge_names:
                n = str(n).strip()
                if n and n != dst_name and n not in combined_aliases:
                    combined_aliases.append(n)
            dst_ex["aliases_cn"] = combined_aliases
            # 可选：删除源动作
            if merge_delete_src:
                exercises[:] = [e for e in exercises if e.get("uid") != src_uid]
            # 归一化并保存
            normalize_exercises_inplace(exercises)
            save_yaml(DEFAULT_EXERCISES_PATH, exercises)
            st.session_state["force_rebuild_working_df"] = True
            st.success(f"✅ 已将 ‘{src_name}’ 及其别名并入 {dst_ex.get('name_cn') or dst_uid} 的别名列表。")
            st.rerun()

# —— 快速删除重复动作（按 name_cn 同名） ——
st.markdown("### 🗑️ 快速删除重复动作（同名）")
if st.button("🔎 扫描同名重复（预览）"):
    st.session_state["dup_preview"] = build_duplicate_preview_by_name(exercises)

preview = st.session_state.get("dup_preview", None)
if preview is not None:
    if not preview:
        st.success("✅ 未发现同名重复。")
    else:
        st.info(f"发现 {len(preview)} 组同名重复。默认勾选删除每组中的重复项，仅保留信息最完整的一条。")
        # maintain the selection state across reruns
        if "quick_delete_uids" not in st.session_state:
            st.session_state["quick_delete_uids"] = set()
        # render each group
        for grp in preview:
            name = grp["name"]
            keep_uid = grp["keep_uid"]
            del_uids = grp["delete_uids"]
            with st.container():
                st.markdown(f"**{name}**  → 保留: `{keep_uid}` ；将删除: `{', '.join(del_uids)}`")
                checked = st.checkbox("删除此组中的重复项", value=True, key=f"qd_{name}")
                # update selection set
                if checked:
                    for u in del_uids:
                        st.session_state["quick_delete_uids"].add(u)
                else:
                    for u in del_uids:
                        st.session_state["quick_delete_uids"].discard(u)
        # action buttons
        col_a, col_b = st.columns([1,1])
        with col_a:
            if st.button("全不选"):
                st.session_state["quick_delete_uids"] = set()
                st.rerun()
        with col_b:
            if st.button("⚠️ 确认删除所选重复项"):
                to_del = set(st.session_state.get("quick_delete_uids", set()))
                if not to_del:
                    st.warning("未勾选任何需要删除的重复项。")
                else:
                    before = len(exercises)
                    st.session_state["exercises"] = [ex for ex in exercises if ex.get("uid") not in to_del]
                    save_yaml(DEFAULT_EXERCISES_PATH, st.session_state["exercises"])
                    st.session_state["force_rebuild_working_df"] = True
                    st.success(f"✅ 已删除 {before - len(st.session_state['exercises'])} 个重复动作。")
                    st.rerun()
#
# === 全局按钮样式：防止换行 + 自动宽度调整（方案 A） ===
st.markdown("""
    <style>
    div[data-testid="stButton"] button {
        white-space: nowrap !important;
        overflow: hidden !important;
        text-overflow: ellipsis !important;
        min-width: 90px !important;   /* 最小宽度 */
        max-width: 180px !important;  /* 最大宽度 */
    }
    </style>
""", unsafe_allow_html=True)

# === 防止按钮重叠的全局布局样式 ===
st.markdown("""
    <style>
    div[data-testid="stButton"] {
        display: flex !important;
        justify-content: center !important;
        align-items: center !important;
        margin: 2px !important;
        padding: 2px !important;
    }
    div[data-testid="column"] {
        padding-right: 4px !important;
        padding-left: 4px !important;
    }
    </style>
""", unsafe_allow_html=True)

# === 批量分配 bodypart / equipment（精简版） ===
st.divider()
with st.expander("⚙️ 批量分配 bodypart / equipment（精简版）", expanded=True):
    tab1, tab2 = st.tabs(["Bodypart 分配", "Equipment 分配"])

    # --- Bodypart 分配 ---
    with tab1:
        # 精简界面，减少说明、紧凑布局
        st.markdown('<div style="font-size:15px; margin-bottom:2px;">选择未定义部位的动作 <span style="color:#888;">→</span> 右侧分配</div>', unsafe_allow_html=True)
        bodyparts = collect_unique(uid_data, "bodypart")
        unassigned_bp = [ex for ex in exercises if not ex.get("bodypart")]
        # 关键词优先排序
        keywords_bp = ["划船", "飞鸟", "卷腹"]
        def bp_sort_key(name):
            for i, kw in enumerate(keywords_bp):
                if kw in name:
                    return i
            return len(keywords_bp)
        names_bp = sorted([ex.get("name_cn", ex.get("uid", "")) for ex in unassigned_bp], key=bp_sort_key)
        col1, col2 = st.columns([2.5, 1.5])
        with col1:
            valid_selected_bp = [
                s for s in st.session_state.get("selected_bp", [])
                if s in [ex.get("name_cn", ex.get("uid", "")) for ex in unassigned_bp]
            ]

            selected_bp = st.multiselect(
                "",
                options=names_bp,
                default=valid_selected_bp,
                key="bodypart_unassigned"
            )
            st.session_state["selected_bp"] = selected_bp
        with col2:
            # bodypart buttons layout: compact horizontal grid, no overlap
            num_cols = 4
            rows = (len(bodyparts) + num_cols - 1) // num_cols
            for row in range(rows):
                cols = st.columns(num_cols, gap="small")
                for col_idx in range(num_cols):
                    idx = row * num_cols + col_idx
                    if idx < len(bodyparts):
                        part = bodyparts[idx]
                        with cols[col_idx]:
                            if st.button(part, key=f"assign_bp_{part}"):
                                count = 0
                                for ex in exercises:
                                    if ex.get("name_cn") in selected_bp:
                                        ex["bodypart"] = part
                                        count += 1
                                if count:
                                    save_yaml(DEFAULT_EXERCISES_PATH, exercises)
                                    st.toast(f"✅ 分配 {count} 个到 {part}")
                                    st.rerun()

    # --- Equipment 分配 ---
    with tab2:
        st.markdown('<div style="font-size:15px; margin-bottom:2px;">选择未定义器械的动作 <span style="color:#888;">→</span> 右侧分配</div>', unsafe_allow_html=True)
        equipments = collect_unique(uid_data, "equipment")
        unassigned_eq = [ex for ex in exercises if not ex.get("equipment")]
        # 关键词优先排序
        keywords_eq = ["杠铃", "史密斯", "哑铃"]
        def eq_sort_key(name):
            for i, kw in enumerate(keywords_eq):
                if kw in name:
                    return i
            return len(keywords_eq)
        names_eq = sorted([ex.get("name_cn", ex.get("uid", "")) for ex in unassigned_eq], key=eq_sort_key)
        col1, col2 = st.columns([2.5, 1.5])
        with col1:
            valid_selected_eq = [
                s for s in st.session_state.get("selected_eq", [])
                if s in [ex.get("name_cn", ex.get("uid", "")) for ex in unassigned_eq]
            ]

            selected_eq = st.multiselect(
                "",
                options=names_eq,
                default=valid_selected_eq,
                key="equipment_unassigned"
            )
            st.session_state["selected_eq"] = selected_eq
        with col2:
            # equipment buttons layout: compact horizontal grid, no overlap
            num_cols = 4
            rows = (len(equipments) + num_cols - 1) // num_cols
            for row in range(rows):
                cols = st.columns(num_cols, gap="small")
                for col_idx in range(num_cols):
                    idx = row * num_cols + col_idx
                    if idx < len(equipments):
                        eq = equipments[idx]
                        with cols[col_idx]:
                            if st.button(eq, key=f"assign_eq_{eq}"):
                                count = 0
                                for ex in exercises:
                                    if ex.get("name_cn") in selected_eq:
                                        ex["equipment"] = eq
                                        count += 1
                                if count:
                                    save_yaml(DEFAULT_EXERCISES_PATH, exercises)
                                    st.toast(f"✅ 分配 {count} 个到 {eq}")
                                    st.rerun()