from .utils import slugify


def build_component_id(block_id: str, title: str, used: dict):
    base = f"cmp_{slugify(block_id)}_{slugify(title)}"
    if base not in used:
        used[base] = 1
        return base
    used[base] += 1
    return f"{base}_{used[base]}"


def group_text_nodes(text_nodes):
    groups = {}
    for t in text_nodes:
        role = t.get("role") or "text"
        g = groups.setdefault(
            role,
            {
                "items": [],
                "styleRef": t.get("styleRef"),
                "behavior": t.get("behavior"),
                "overflow": t.get("overflow"),
            },
        )
        g["items"].append(t.get("text"))

        def ensure_list(key, value):
            if key not in g:
                return
            if g[key] == value:
                return
            list_key = f"{key}List"
            if list_key not in g:
                g[list_key] = [g.get(key)] * (len(g["items"]) - 1)
                g.pop(key, None)
            g[list_key].append(value)

        ensure_list("styleRef", t.get("styleRef"))
        ensure_list("behavior", t.get("behavior"))
        ensure_list("overflow", t.get("overflow"))

    return groups


def build_core_manifest(full_manifest, derived_name, compact=False):
    # Preserve extra block fields (layer, description, children) from vision
    core_blocks = []
    for b in full_manifest.get("blocks") or []:
        cb = {"id": b["id"], "role": b.get("role"), "order": b.get("order"), "rect": b.get("rect")}
        for bf in ("layer", "description", "children"):
            if b.get(bf) is not None:
                cb[bf] = b[bf]
        core_blocks.append(cb)
    core = {
        "schemaVersion": full_manifest.get("schemaVersion"),
        "manifestRevision": full_manifest.get("manifestRevision"),
        "meta": {
            **(full_manifest.get("meta") or {}),
            "artifacts": {"derived": derived_name},
        },
        "styles": full_manifest.get("styles"),
        "blocks": core_blocks,
        "components": [],
    }
    if compact:
        core["meta"]["compactTextGroups"] = True
    for c in full_manifest.get("components") or []:
        core_c = {
            "componentId": c.get("componentId"),
            "parentBlockId": c.get("parentBlockId"),
            "componentType": c.get("componentType"),
            "templateKey": c.get("templateKey"),
            "slots": c.get("slots"),
            "state": c.get("state"),
            "role": c.get("role"),
            "variant": c.get("variant"),
            "coordSystem": c.get("coordSystem"),
            "rectPage": c.get("rectPage"),
            "constraints": c.get("constraints"),
            "minWidth": c.get("minWidth"),
            "maxWidth": c.get("maxWidth"),
            "minHeight": c.get("minHeight"),
            "maxHeight": c.get("maxHeight"),
        }
        if c.get("container") is None:
            core_c["container"] = None
        else:
            core_c["container"] = {"styleRef": (c.get("container") or {}).get("styleRef")}
        if c.get("rescue"):
            core_c["rescue"] = c.get("rescue")
        # Vision semantic fields
        for vf in ("visionId", "description", "pattern", "children", "columns"):
            if c.get(vf) is not None:
                core_c[vf] = c[vf]
        if compact:
            core_c["textGroups"] = group_text_nodes(c.get("textNodes") or [])
            core_c["textNodesCount"] = len(c.get("textNodes") or [])
        else:
            core_c["textNodes"] = []
            for t in c.get("textNodes") or []:
                core_c["textNodes"].append(
                    {
                        "text": t.get("text"),
                        "role": t.get("role"),
                        "behavior": t.get("behavior"),
                        "overflow": t.get("overflow"),
                        "styleRef": t.get("styleRef"),
                    }
                )
        core["components"].append(core_c)
    return core


def build_derived_manifest(full_manifest, core_name):
    derived = {
        "schemaVersion": full_manifest.get("schemaVersion"),
        "manifestRevision": full_manifest.get("manifestRevision"),
        "meta": {
            **(full_manifest.get("meta") or {}),
            "derivedFrom": core_name,
        },
        "spacingTokens": full_manifest.get("spacingTokens"),
        "components": [],
    }
    for c in full_manifest.get("components") or []:
        derived_c = {
            "componentId": c.get("componentId"),
            "parentBlockId": c.get("parentBlockId"),
            "name": c.get("name"),
            "quality": c.get("quality"),
            "sizeBasis": c.get("sizeBasis"),
            "sizing": c.get("sizing"),
            "titleNodeId": c.get("titleNodeId"),
            "titleStyleRef": c.get("titleStyleRef"),
        }
        if c.get("container") is None:
            derived_c["container"] = None
        else:
            derived_c["container"] = {
                "name": (c.get("container") or {}).get("name"),
                "nodeId": (c.get("container") or {}).get("nodeId"),
            }
        if c.get("componentType") != "panel":
            derived_text_nodes = []
            for t in c.get("textNodes") or []:
                derived_text_nodes.append(
                    {
                        "textId": t.get("textId"),
                        "nodeId": t.get("nodeId"),
                        "rectPage": t.get("rectPage"),
                        "rectLocal": t.get("rectLocal"),
                        "rectLocalBasis": t.get("rectLocalBasis"),
                        "constraints": t.get("constraints"),
                    }
                )
            derived_c["textNodes"] = derived_text_nodes
        derived["components"].append(derived_c)
    return derived
