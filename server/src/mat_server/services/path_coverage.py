"""Graph-based Model-Based Testing (MBT) full-branch coverage path generator, diagnostics & deduplication (Opt 2 & Opt 5)."""

from __future__ import annotations

import hashlib
import re
from collections import deque
from typing import Any

_LAUNCHER_NAME_HINTS = ("手机桌面", "桌面主屏幕", "系统桌面", "launcher")
_LOGIN_SUBMIT_HINTS = ("登录", "login", "sign in", "同意并继续", "账号登录")
_TIMESTAMP_DESC_RE = re.compile(r"(\d{1,2}:\d{2}|拍摄时间[:：]|草稿\s)")


def _resolve_node_id(nid: str, merge_map: dict[str, str]) -> str:
    cur = nid
    seen: set[str] = set()
    while cur in merge_map and cur not in seen:
        seen.add(cur)
        cur = merge_map[cur]
    return cur


def _is_launcher_node(node: Any | None) -> bool:
    if node is None:
        return False
    nm = str(getattr(node, "page_name", "") or "").lower()
    return any(h in nm for h in _LAUNCHER_NAME_HINTS)


def _is_login_submit_edge(edge: Any) -> bool:
    lbl = str(getattr(edge, "action_label", "") or "").lower()
    st = dict(getattr(edge, "dsl_step_json", None) or {})
    if st.get("composite_steps"):
        return True
    desc = str(st.get("desc") or "").lower()
    return any(h in lbl or h in desc for h in _LOGIN_SUBMIT_HINTS)


def _is_login_prereq_self_edge(edge: Any) -> bool:
    st = dict(getattr(edge, "dsl_step_json", None) or {})
    act = str(st.get("action") or "")
    lbl = str(getattr(edge, "action_label", "") or "")
    if act == "INPUT_TEXT" and (
        "{{account." in str(st.get("text") or "")
        or st.get("secure")
        or any(k in lbl for k in ("输入账号", "输入密码", "验证码"))
    ):
        return True
    if act == "TAP" and any(k in lbl for k in ("勾选用户协议", "同意协议")):
        return True
    return False


def _sanitize_locators(raw_locs: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Opt 2: Replace brittle timestamp/draft-polluted desc locators with resilient text_contains fallbacks."""
    if not raw_locs:
        return []
    out: list[dict[str, Any]] = []
    for loc in raw_locs:
        if not isinstance(loc, dict):
            continue
        by = str(loc.get("by") or "")
        val = str(loc.get("value") or "")
        if by == "desc" and _TIMESTAMP_DESC_RE.search(val):
            # e.g. "二姑妈, ,草稿 13800138000,09:54" -> extract leading stable entity name "二姑妈"
            prefix = re.split(r"[,，\s]", val.strip(), maxsplit=1)[0].strip()
            if len(prefix) >= 2 and "拍摄时间" not in prefix and "照片" not in prefix:
                out.append({"by": "text_contains", "value": prefix})
                continue
        out.append(dict(loc))
    return out


def _edge_step_token(edge: Any, to_node: Any | None) -> str:
    step = dict(getattr(edge, "dsl_step_json", None) or {})
    act = str(step.get("action") or "TAP")
    locs = step.get("locators") or []
    if locs and isinstance(locs[0], dict):
        loc_key = f"{locs[0].get('by', '')}:{locs[0].get('value', '')}"
    elif step.get("direction"):
        loc_key = f"dir:{step['direction']}"
    else:
        loc_key = str(getattr(edge, "action_label", "") or "")
    extra_txt = str(step.get("text") or "")
    to_act = str(getattr(to_node, "activity", "") or "") if to_node else ""
    to_hash = str(getattr(to_node, "structure_simhash", "") or "") if to_node else ""
    return f"{act}|{loc_key}|{extra_txt}|{to_act}|{to_hash}"


def compute_path_signature(app_id: str, edge_path: list[Any], node_map: dict[str, Any]) -> str:
    """Compute a deterministic UUID-independent SHA256 signature for a business path (Req 2 dedup)."""
    tokens = [_edge_step_token(e, node_map.get(e.to_node_id)) for e in edge_path]
    raw = f"{app_id}||" + "->".join(tokens)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def compute_dsl_signature(dsl_json: dict[str, Any]) -> str:
    """Fallback signature computed directly from a CaseDraft's dsl_json for legacy draft dedup."""
    app_id = str(dsl_json.get("app_id") or "")
    parts: list[str] = []
    for st in dsl_json.get("steps") or []:
        act = str(st.get("action") or "")
        if act in (
            "LAUNCH_APP",
            "RESTART_APP",
            "WAIT",
            "ASSERT_PAGE",
            "ASSERT_EXISTS",
            "ASSERT_NOT_EXISTS",
            "ASSERT_TEXT",
        ):
            continue
        locs = st.get("locators") or []
        loc_key = (
            f"{locs[0].get('by', '')}:{locs[0].get('value', '')}"
            if locs and isinstance(locs[0], dict)
            else str(st.get("direction") or st.get("desc") or "")
        )
        hint = st.get("page_hint") or {}
        parts.append(f"{act}|{loc_key}|{st.get('text', '')}|{hint.get('activity', '')}")
    raw = f"dsl:{app_id}||" + "->".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _is_interactive_self_edge(edge: Any) -> bool:
    """Allow meaningful in-page interactive self-edges (INPUT_TEXT / SWIPE) to generate dedicated cases."""
    st = dict(getattr(edge, "dsl_step_json", None) or {})
    return str(st.get("action") or "") in ("INPUT_TEXT", "SWIPE")


def compute_graph_diagnostics(nodes: list[Any], edges: list[Any]) -> dict[str, Any]:
    """Opt 5: Compute state-graph health metrics (connected components, islands, duplicates, fragile edges)."""
    merge_map = {
        n.id: n.merged_into_node_id for n in nodes if getattr(n, "merged_into_node_id", None)
    }
    node_map = {n.id: n for n in nodes if not getattr(n, "merged_into_node_id", None)}
    if not node_map:
        return {
            "component_count": 0,
            "unreachable_node_ids": [],
            "duplicate_groups": [],
            "fragile_point_edge_count": 0,
        }

    undir: dict[str, set[str]] = {nid: set() for nid in node_map}
    dir_adj: dict[str, set[str]] = {nid: set() for nid in node_map}
    in_deg: dict[str, int] = {nid: 0 for nid in node_map}
    fragile_point_edges = 0

    for e in edges:
        if not getattr(e, "is_effective", True) or not getattr(e, "is_reliable", True):
            continue
        u = _resolve_node_id(e.from_node_id, merge_map)
        v = _resolve_node_id(e.to_node_id, merge_map)
        st = dict(getattr(e, "dsl_step_json", None) or {})
        locs = st.get("locators") or []
        if locs and isinstance(locs[0], dict) and locs[0].get("by") == "point":
            fragile_point_edges += 1
        if u in node_map and v in node_map and u != v:
            undir[u].add(v)
            undir[v].add(u)
            dir_adj[u].add(v)
            in_deg[v] += 1

    # Weakly connected components
    visited: set[str] = set()
    components: list[list[str]] = []
    for nid in node_map:
        if nid in visited:
            continue
        comp: list[str] = []
        q = deque([nid])
        visited.add(nid)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nb in undir[cur]:
                if nb not in visited:
                    visited.add(nb)
                    q.append(nb)
        components.append(comp)

    # Primary root reachability
    ordered = list(node_map.keys())
    primary_root = next(
        (nid for nid in ordered if in_deg.get(nid, 0) == 0 and dir_adj.get(nid)),
        next((nid for nid in ordered if dir_adj.get(nid)), ordered[0]),
    )
    reached: set[str] = {primary_root}
    dq = deque([primary_root])
    while dq:
        u = dq.popleft()
        for v in dir_adj.get(u, ()):
            if v not in reached:
                reached.add(v)
                dq.append(v)
    unreachable_ids = [nid for nid in ordered if nid not in reached]

    # Duplicate groups sharing same (activity, page_name)
    by_key: dict[tuple[str, str], list[str]] = {}
    for nid, n in node_map.items():
        pname = (getattr(n, "page_name", "") or "").strip()
        act = (getattr(n, "activity", "") or "").strip()
        if pname:
            by_key.setdefault((act, pname), []).append(nid)
    dup_groups = [
        {"activity": act, "page_name": pname, "node_ids": nids, "count": len(nids)}
        for (act, pname), nids in by_key.items()
        if len(nids) >= 2
    ]

    return {
        "component_count": len(components),
        "unreachable_node_ids": unreachable_ids,
        "duplicate_groups": dup_groups,
        "fragile_point_edge_count": fragile_point_edges,
    }


def extract_full_coverage_paths(
    nodes: list[Any],
    edges: list[Any],
) -> tuple[list[list[Any]], dict[str, int]]:
    """Multi-Component Edge/Branch-Cover Minimal Simple Path Decomposition (Opt 2 enhanced).

    Guarantees:
    - Covers ALL weakly connected components (never drops 31 post-login nodes when 1 async frame breaks!)
    - Automatically bundles legacy login-form self-edges (account/password/agreement) with the outgoing submit edge
    - Automatically skips spurious Android launcher desktop hops (N01 手机桌面 -> N02 欢迎页)
    - Prunes redundant strict-prefix subpaths & noisy global nav-hub returns
    """
    if not nodes or not edges:
        return [], {
            "nodes_covered": 0,
            "nodes_total": len(nodes),
            "edges_covered": 0,
            "edges_total": 0,
        }

    merge_map = {
        n.id: n.merged_into_node_id for n in nodes if getattr(n, "merged_into_node_id", None)
    }
    node_map = {n.id: n for n in nodes if not getattr(n, "merged_into_node_id", None)}

    adj: dict[str, list[Any]] = {nid: [] for nid in node_map}
    undir: dict[str, set[str]] = {nid: set() for nid in node_map}
    in_deg: dict[str, int] = {nid: 0 for nid in node_map}
    valid_edges: list[Any] = []
    interactive_self_edges: list[Any] = []
    login_prereq_self_by_node: dict[str, list[Any]] = {}
    seen_edge_keys: set[tuple[str, str, str]] = set()

    for e in edges:
        if not getattr(e, "is_effective", True) or not getattr(e, "is_reliable", True):
            continue
        u = _resolve_node_id(e.from_node_id, merge_map)
        v = _resolve_node_id(e.to_node_id, merge_map)
        if u not in node_map or v not in node_map:
            continue
        key = (u, v, str(e.action_label or ""))
        if key in seen_edge_keys:
            continue
        seen_edge_keys.add(key)
        if u == v:
            if _is_login_prereq_self_edge(e):
                login_prereq_self_by_node.setdefault(u, []).append(e)
            elif _is_interactive_self_edge(e):
                interactive_self_edges.append(e)
            continue
        adj[u].append(e)
        undir[u].add(v)
        undir[v].add(u)
        in_deg[v] = in_deg.get(v, 0) + 1
        valid_edges.append(e)

    if not valid_edges and not interactive_self_edges:
        return [], {
            "nodes_covered": 0,
            "nodes_total": len(node_map),
            "edges_covered": 0,
            "edges_total": 0,
        }

    # Partition active nodes into weakly connected components (preserve discovery order)
    ordered_nodes = list(node_map.keys())
    visited_wcc: set[str] = set()
    components: list[list[str]] = []
    for nid in ordered_nodes:
        if nid in visited_wcc:
            continue
        comp_set: set[str] = {nid}
        q = deque([nid])
        visited_wcc.add(nid)
        while q:
            cur = q.popleft()
            for nb in undir.get(cur, ()):
                if nb not in visited_wcc:
                    visited_wcc.add(nb)
                    comp_set.add(nb)
                    q.append(nb)
        comp_ordered = [x for x in ordered_nodes if x in comp_set]
        components.append(comp_ordered)

    def _decompose_component(comp_nodes: list[str]) -> tuple[list[list[Any]], set[str], int]:
        comp_set = set(comp_nodes)
        comp_edges = [
            e
            for e in valid_edges
            if _resolve_node_id(e.from_node_id, merge_map) in comp_set
            and _resolve_node_id(e.to_node_id, merge_map) in comp_set
        ]
        comp_self = [
            e
            for e in interactive_self_edges
            if _resolve_node_id(e.from_node_id, merge_map) in comp_set
        ]
        if not comp_edges and not comp_self:
            return [], set(), 0

        # Choose natural component root (skipping spurious Android launcher desktop node if it only has 1 outgoing edge)
        root = next(
            (nid for nid in comp_nodes if in_deg.get(nid, 0) == 0 and adj.get(nid)),
            next((nid for nid in comp_nodes if adj.get(nid)), comp_nodes[0]),
        )
        if _is_launcher_node(node_map.get(root)) and len(adj.get(root, [])) == 1:
            nxt_root = _resolve_node_id(adj[root][0].to_node_id, merge_map)
            if nxt_root in comp_set and adj.get(nxt_root):
                root = nxt_root

        # BFS shortest simple prefix from component root
        prefix: dict[str, list[Any]] = {root: []}
        q = deque([root])
        while q:
            u = q.popleft()
            for e in adj.get(u, []):
                v = _resolve_node_id(e.to_node_id, merge_map)
                if v in comp_set and v not in prefix:
                    prefix[v] = prefix[u] + [e]
                    q.append(v)

        # Also cover any sub-roots inside a multi-entry directed component (e.g. N13 / N18 / N26 in Component #3)
        for cand_r in comp_nodes:
            if cand_r not in prefix and adj.get(cand_r):
                prefix[cand_r] = []
                sq = deque([cand_r])
                while sq:
                    u = sq.popleft()
                    for e in adj.get(u, []):
                        v = _resolve_node_id(e.to_node_id, merge_map)
                        if v in comp_set and v not in prefix:
                            prefix[v] = prefix[u] + [e]
                            sq.append(v)

        # Identify global nav-hub return noise (3+ child pages jumping back to same hub via identical action label)
        hub_nodes = {nid for nid in comp_nodes if len(adj.get(nid, [])) >= 3}
        return_label_counts: dict[tuple[str, str], int] = {}
        for e in comp_edges:
            u = _resolve_node_id(e.from_node_id, merge_map)
            v = _resolve_node_id(e.to_node_id, merge_map)
            if u in prefix and v in hub_nodes and v != root:
                anc = {root} | {_resolve_node_id(pe.to_node_id, merge_map) for pe in prefix[u]}
                if v in anc:
                    lbl_k = (v, str(e.action_label or "").strip().lower())
                    return_label_counts[lbl_k] = return_label_counts.get(lbl_k, 0) + 1

        def _is_noisy_hub_return(e: Any) -> bool:
            u = _resolve_node_id(e.from_node_id, merge_map)
            v = _resolve_node_id(e.to_node_id, merge_map)
            if v not in hub_nodes or v == root or u not in prefix:
                return False
            anc = {root} | {_resolve_node_id(pe.to_node_id, merge_map) for pe in prefix[u]}
            if v not in anc:
                return False
            lbl_k = (v, str(e.action_label or "").strip().lower())
            return return_label_counts.get(lbl_k, 0) >= 3

        reachable_edges = [
            e
            for e in comp_edges
            if _resolve_node_id(e.from_node_id, merge_map) in prefix and not _is_noisy_hub_return(e)
        ]
        reachable_self = [
            e for e in comp_self if _resolve_node_id(e.from_node_id, merge_map) in prefix
        ]

        covered_eids: set[str] = set()
        comp_paths: list[list[Any]] = []

        def _nodes_in_path(ep: list[Any]) -> set[str]:
            s: set[str] = set()
            for edge in ep:
                s.add(_resolve_node_id(edge.from_node_id, merge_map))
                s.add(_resolve_node_id(edge.to_node_id, merge_map))
            return s

        # Phase A: Root-to-leaf maximal paths
        leaves = [
            nid
            for nid in prefix
            if prefix[nid]
            and not any(
                not _is_noisy_hub_return(e)
                and _resolve_node_id(e.to_node_id, merge_map) not in _nodes_in_path(prefix[nid])
                for e in adj.get(nid, [])
            )
        ]
        leaves.sort(key=lambda nid: len(prefix[nid]), reverse=True)
        for leaf in leaves:
            path = prefix[leaf]
            if any(e.id not in covered_eids for e in path):
                comp_paths.append(path)
                for e in path:
                    covered_eids.add(e.id)

        # Phase B: Remaining uncovered branches
        uncovered_sorted = sorted(
            [e for e in reachable_edges if e.id not in covered_eids],
            key=lambda e: len(prefix[_resolve_node_id(e.from_node_id, merge_map)]),
        )
        for edge in uncovered_sorted:
            if edge.id in covered_eids:
                continue
            u = _resolve_node_id(edge.from_node_id, merge_map)
            v = _resolve_node_id(edge.to_node_id, merge_map)
            path = list(prefix[u]) + [edge]
            visited_p = _nodes_in_path(path)
            cur = v
            while len(path) < 16:
                nxt = next(
                    (
                        ne
                        for ne in adj.get(cur, [])
                        if not _is_noisy_hub_return(ne)
                        and ne.id not in covered_eids
                        and _resolve_node_id(ne.to_node_id, merge_map) not in visited_p
                    ),
                    None,
                )
                if nxt is None:
                    break
                path.append(nxt)
                cur = _resolve_node_id(nxt.to_node_id, merge_map)
                visited_p.add(cur)
            comp_paths.append(path)
            for e in path:
                covered_eids.add(e.id)

        # Phase C: Meaningful in-page interactive steps (INPUT_TEXT / SWIPE)
        for se in reachable_self:
            u = _resolve_node_id(se.from_node_id, merge_map)
            comp_paths.append(list(prefix[u]) + [se])
            covered_eids.add(se.id)

        # Bundle legacy login-form prerequisite self-edges directly ahead of outgoing login submit edge!
        enriched_paths: list[list[Any]] = []
        for p in comp_paths:
            expanded: list[Any] = []
            for edge in p:
                u = _resolve_node_id(edge.from_node_id, merge_map)
                st = dict(getattr(edge, "dsl_step_json", None) or {})
                if (
                    not st.get("composite_steps")
                    and _is_login_submit_edge(edge)
                    and u in login_prereq_self_by_node
                ):
                    for prereq in login_prereq_self_by_node[u]:
                        expanded.append(prereq)
                expanded.append(edge)
            enriched_paths.append(expanded)

        return enriched_paths, set(prefix.keys()), len(reachable_edges) + len(reachable_self)

    all_selected: list[list[Any]] = []
    total_meaningful_edges = 0
    for comp in components:
        c_paths, _, c_edge_cnt = _decompose_component(comp)
        all_selected.extend(c_paths)
        total_meaningful_edges += c_edge_cnt

    # Strict-prefix pruning across all selected paths
    id_tuples = [tuple(e.id for e in p) for p in all_selected]
    pruned_paths: list[list[Any]] = []
    for i, tup in enumerate(id_tuples):
        is_strict_prefix = any(
            j != i and len(other) > len(tup) and other[: len(tup)] == tup
            for j, other in enumerate(id_tuples)
        )
        if not is_strict_prefix:
            pruned_paths.append(all_selected[i])

    covered_nodes: set[str] = set()
    covered_final_edges: set[str] = set()
    for p in pruned_paths:
        for e in p:
            u = _resolve_node_id(e.from_node_id, merge_map)
            v = _resolve_node_id(e.to_node_id, merge_map)
            covered_nodes.add(u)
            covered_nodes.add(v)
            if u != v or _is_interactive_self_edge(e):
                covered_final_edges.add(e.id)

    coverage = {
        "nodes_covered": len(covered_nodes),
        "nodes_total": len(node_map),
        "edges_covered": min(len(covered_final_edges), total_meaningful_edges),
        "edges_total": total_meaningful_edges,
    }
    return pruned_paths, coverage


def build_deterministic_draft_dsl(
    *,
    app_id: str,
    edge_path: list[Any],
    node_map: dict[str, Any],
    merge_map: dict[str, str],
    sig: str,
) -> tuple[str, dict[str, Any], int, list[str]]:
    """Build deterministic MobileDSL v1 JSON with composite step expansion, strong assertions & secret safety (Opt 2)."""
    page_names: list[str] = []
    if edge_path:
        first_nid = _resolve_node_id(edge_path[0].from_node_id, merge_map)
        if first_nid in node_map:
            page_names.append(
                node_map[first_nid].page_name or node_map[first_nid].activity.rsplit(".", 1)[-1]
            )

    dsl_steps: list[dict[str, Any]] = [
        {"id": "s_launch", "action": "LAUNCH_APP", "desc": f"冷启动被测应用 {app_id}"}
    ]
    step_seq = 0

    def _append_step(raw_step: dict[str, Any], fallback_label: str) -> None:
        nonlocal step_seq
        step_seq += 1
        clean_step: dict[str, Any] = {
            "id": f"s{step_seq}",
            "action": raw_step.get("action") or "TAP",
            "desc": raw_step.get("desc") or fallback_label or f"执行步骤 {step_seq}",
        }
        if raw_step.get("locators"):
            clean_step["locators"] = _sanitize_locators(raw_step["locators"])
        if raw_step.get("page_hint"):
            clean_step["page_hint"] = raw_step["page_hint"]
        if raw_step.get("text") is not None:
            clean_step["text"] = raw_step["text"]
        if raw_step.get("secure"):
            clean_step["secure"] = True
        if raw_step.get("key") is not None:
            clean_step["key"] = raw_step["key"]
        if raw_step.get("direction") is not None:
            clean_step["direction"] = raw_step["direction"]
        if raw_step.get("duration_ms") is not None:
            clean_step["duration_ms"] = raw_step["duration_ms"]
        dsl_steps.append(clean_step)

    for edge in edge_path:
        to_nid = _resolve_node_id(edge.to_node_id, merge_map)
        to_node = node_map.get(to_nid)
        if to_node is not None:
            pg_name = to_node.page_name or to_node.nav_title or to_node.activity.rsplit(".", 1)[-1]
            if not page_names or page_names[-1] != pg_name:
                page_names.append(pg_name)

        base_step = dict(edge.dsl_step_json or {})
        comp_steps = base_step.get("composite_steps")
        if isinstance(comp_steps, list) and comp_steps:
            for sub in comp_steps:
                if isinstance(sub, dict):
                    _append_step(sub, edge.action_label)
        else:
            _append_step(base_step, edge.action_label)

    # Strong assertions — NEVER assert plaintext secrets/placeholders (secure=True / {{account.*}})!
    distinct_activities = {n.activity for n in node_map.values() if getattr(n, "activity", "")}
    is_single_activity_app = len(distinct_activities) <= 1

    assert_count = 0
    last_edge = edge_path[-1]
    last_base = dict(last_edge.dsl_step_json or {})
    last_nid = _resolve_node_id(last_edge.to_node_id, merge_map)
    last_node = node_map.get(last_nid)

    candidate_input_txt = ""
    if (
        last_base.get("action") == "INPUT_TEXT"
        and not last_base.get("secure")
        and "{{" not in str(last_base.get("text") or "")
    ):
        candidate_input_txt = str(last_base.get("text") or "")

    strong_text = str(
        last_base.get("target_assert_text")
        or (last_node.nav_title if last_node else "")
        or candidate_input_txt
        or ""
    ).strip()
    if "{{" in strong_text or "}}" in strong_text:
        strong_text = ""

    if strong_text:
        dsl_steps.append(
            {
                "id": f"a{len(dsl_steps)}",
                "action": "ASSERT_EXISTS",
                "desc": f"验证目标界面包含特征文本「{strong_text}」",
                "locators": [{"by": "text_contains", "value": strong_text}],
            }
        )
        assert_count += 1

    if last_node is not None and last_node.activity and (not is_single_activity_app or assert_count == 0):
        dsl_steps.append(
            {
                "id": f"a{len(dsl_steps)}",
                "action": "ASSERT_PAGE",
                "desc": f"验证进入页面「{last_node.page_name or last_node.activity.rsplit('.', 1)[-1]}」",
                "activity": last_node.activity,
            }
        )
        assert_count += 1

    if len(page_names) >= 2:
        if len(page_names) <= 4:
            chain = " → ".join(page_names)
        else:
            chain = f"{page_names[0]} → {page_names[-3]} → {page_names[-2]} → {page_names[-1]}"
        title = f"{chain}（{last_edge.action_label}）"[:200]
    else:
        title = f"{page_names[0] if page_names else '路径用例'}（{last_edge.action_label}）"[:200]

    dsl_json = {
        "dsl_version": "1.0",
        "case_id": f"auto_{sig[:12]}",
        "title": title,
        "app_id": app_id,
        "steps": dsl_steps,
    }
    return title, dsl_json, assert_count, page_names
