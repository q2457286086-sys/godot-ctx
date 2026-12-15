#!/usr/bin/env python3
"""
godot-ctx v0.1 — token profiler for Godot 4 projects used with AI agents.

Implements SPEC v1 profile/brief/ignore:
- value-level property parsing (bracket balance, multi-line values)
- mutually exclusive noise categories: tile_data / sub_resource / transform /
  uid / other_props (priority order in that sequence; see SPEC)
- node header parsing: groups, unique_name_in_owner, instance references
- export-variable overrides cross-checked against script @export lists
- graded .tres summaries (TileSet / material / animation / generic fallback)
- .gd structure: class_name/extends/signal/@export/func/static func/const/enum
- MCP definition overhead estimate (labeled range from public reports,
  pre-cache context occupancy, never a precise bill)
- malformed files: partial output + located warning + nonzero exit code
- exit codes: 0 ok (expected exclusions are info), 1 malformed/partial,
  2 no project.godot anchor / usage error

Tokenizer: tiktoken cl100k_base (approximation, labeled as such).
Offline, no API key, no telemetry. Read-only: never writes into the project.
"""
import argparse
import json
import os
import re
import sys

import tiktoken
from tiktoken.load import load_tiktoken_bpe

# Vendored BPE ranks ship inside the package so first run works offline.
# No network fallback: a missing vocabulary is a packaging error and must
# fail loudly instead of silently downloading (SPEC offline guarantee).
_BPE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cl100k_base.tiktoken")
if not os.path.exists(_BPE_PATH):
    raise RuntimeError(
        f"godot-ctx: vendored tokenizer vocabulary missing at {_BPE_PATH}; "
        "reinstall the package (offline first run requires it)")
ENC = tiktoken.Encoding(
    name="cl100k_base",
    pat_str=(
        r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}{1,3}"
        r"| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
    ),
    mergeable_ranks=load_tiktoken_bpe(_BPE_PATH),
    special_tokens={"<|endoftext|>": 100257, "<|fim_prefix|>": 100258,
                    "<|fim_middle|>": 100259, "<|fim_suffix|>": 100260,
                    "<|endofprompt|>": 100276},
)
SCHEMA_VERSION = 1

TEXT_EXTS = {".tscn", ".tres", ".gd"}
SKIP_DIRS = {".git", ".godot"}
# Tier0 properties always kept in brief (SPEC v1 adjudication). Export-variable
# overrides and resource references are kept dynamically on top of this set.
PROP_WHITELIST = {
    "script", "collision_layer", "collision_mask", "process_mode",
    "visible", "groups", "unique_name_in_owner",
    "current", "enabled",  # Camera2D/3D
    "wait_time", "one_shot", "autostart",  # Timer
    "text",  # Label/Button content
    "anchors_preset", "layout_mode",  # Control layout
    "bus", "light_energy",
}
# Tile-data property keys (Godot 4 TileMapLayer + legacy TileMap layer_*/tile_data).
TILE_KEYS = {"tile_map_data"}
TILE_KEY_RE = re.compile(r"^layer_\d+/tile_data$")
TILESET_TILE_KEY_RE = re.compile(r"^\d+:\d+/\d+$")  # TileSet atlas coords like 0:0/0
TRANSFORM_KEYS = {"transform"}
UID_RE = re.compile(r"uid://[a-z0-9]+")
# MCP per-tool definition cost range (tokens/tool), from public reports:
# lean 25-tool server ≈ 6.5k total (~260/tool); 50+ tool servers >40k (~800/tool).
MCP_TOK_PER_TOOL = (260, 800)
IGNORE_DEFAULT_THRESHOLD = 2000


def count_tokens(text: str) -> int:
    # disallowed_special=(): literal <|endoftext|> in user files must not crash
    return len(ENC.encode(text, disallowed_special=()))


def is_tile_key(key: str) -> bool:
    return key in TILE_KEYS or bool(TILE_KEY_RE.match(key))


# ---------------- section / value parsing ----------------

SECTION_RE = re.compile(r"^\[(\w+)(.*)\]\s*$")  # greedy: groups=["x"] contains ]
# Whitelist: only real Godot section names start a section; a flush-left array
# continuation like [3, 4] must not become a fake section.
SECTION_NAMES = {"gd_scene", "gd_resource", "ext_resource", "sub_resource",
                 "node", "connection", "editable", "resource"}
ATTR_RE = re.compile(r'(\w+)\s*=\s*("[^"]*"|\[[^\]]*\]|\S+)')  # bracket values (groups) whole
PROP_RE = re.compile(r"^([A-Za-z0-9_/\.\-:]+)\s*=\s*(.*)$")


def parse_attrs(header_rest: str) -> dict:
    attrs = {}
    for m in ATTR_RE.finditer(header_rest):
        v = m.group(2)
        attrs[m.group(1)] = v[1:-1] if v.startswith('"') else v
    return attrs


def split_sections(text: str):
    """Yield (section_name, attrs, body_lines, start_lineno). Headerless preamble
    (rare) is yielded as ('__preamble__', {}, lines, 1). A line that starts a
    known section but lacks the closing bracket yields a '__bad_header__'
    section so callers can warn with a line number."""
    sections = []
    name, attrs, body, start = "__preamble__", {}, [], 1
    for i, ln in enumerate(text.splitlines(), 1):
        m = SECTION_RE.match(ln)
        if m and m.group(1) in SECTION_NAMES:
            if name != "__preamble__" or body:
                sections.append((name, attrs, body, start))
            name, attrs, body, start = m.group(1), parse_attrs(m.group(2)), [], i
        elif re.match(r"^\[(gd_scene|gd_resource|ext_resource|sub_resource|node|connection|editable|resource)\b", ln):
            if name != "__preamble__" or body:
                sections.append((name, attrs, body, start))
            name, attrs, body, start = "__bad_header__", {"raw": ln[:80]}, [], i
        else:
            body.append(ln)
    sections.append((name, attrs, body, start))
    return sections


def _scan_value_state(text: str):
    """Return (depth, in_str) after scanning text with string awareness."""
    depth, in_str, esc = 0, False, False
    for ch in text:
        if esc:
            esc = False
            continue
        if ch == "\\" and in_str:
            esc = True
        elif ch == '"':
            in_str = not in_str
        elif not in_str:
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
    return depth, in_str


def iter_properties_checked(body_lines, start_lineno=0):
    """Yield (key, full_value_text) with bracket-balance multi-line joining.

    Returns (properties, problems): properties are (key, value, lineno)
    triples; problems are located strings for unterminated strings /
    unbalanced values at section end."""
    props, problems = [], []
    buf, key, key_line = None, None, 0
    for j, ln in enumerate(body_lines):
        if buf is None:
            m = PROP_RE.match(ln)
            if not m:
                continue
            key, buf, key_line = m.group(1), m.group(2), start_lineno + j + 1
        else:
            buf += "\n" + ln
        depth, in_str = _scan_value_state(buf)
        if depth <= 0 and not in_str:
            props.append((key, buf, key_line))
            buf, key = None, None
    if buf is not None:
        depth, in_str = _scan_value_state(buf)
        if in_str:
            problems.append(f"line {key_line}: unterminated string in property '{key}'")
        elif depth > 0:
            problems.append(f"line {key_line}: truncated value for property '{key}' "
                            f"(unbalanced brackets, depth {depth})")
        props.append((key, buf, key_line))
    return props, problems


def iter_properties(body_lines):
    """Backward-compatible generator over iter_properties_checked."""
    props, _ = iter_properties_checked(body_lines)
    for key, val, _line in props:
        yield key, val


# ---------------- per-file analysis ----------------

EXTREF_RE = re.compile(r'ExtResource\("([^"]+)"\)')
SUBREF_RE = re.compile(r'SubResource\("([^"]+)"\)')
EXPORT_RE = re.compile(
    r"^@export(?:_range|_enum|_flags|_file|_dir|_multiline|_color_no_alpha|"
    r"_node_path|_exp_easing|_storage|_group|_subgroup|_category)?\b.*?var\s+(\w+)")


def analyze_gd(text: str) -> dict:
    sigs, exports, lines = [], [], text.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        m = EXPORT_RE.match(s)
        if m:
            exports.append(m.group(1))
            sigs.append(s)
        elif s.startswith(("class_name ", "extends ", "signal ", "@export", "@rpc",
                           "@onready", "const ")):
            sigs.append(s)
        elif s.startswith("enum "):
            body, depth = s, s.count("{") - s.count("}")
            while depth > 0 and i + 1 < len(lines):
                i += 1
                body += " " + lines[i].strip()
                depth += lines[i].count("{") - lines[i].count("}")
            sigs.append(body)
        elif s.startswith(("func ", "static func ")):
            sig, depth = s, s.count("(") - s.count(")")
            while depth > 0 and i + 1 < len(lines):  # multi-line signature
                i += 1
                sig += " " + lines[i].strip()
                depth += lines[i].count("(") - lines[i].count(")")
            sigs.append(sig.rstrip().removesuffix(":") + ":")  # keep type colons
        i += 1
    return {"signatures": sigs, "exports": exports}


def _origin_summary(props: dict) -> str:
    """Rounded position summary from position/transform props, or ''."""
    pos = props.get("position", "")
    m = re.search(r"Vector[23]\(([^)]*)\)", pos)
    if m:
        nums = [n.strip() for n in m.group(1).split(",")]
        try:
            return "pos=(" + ",".join(f"{float(n):.1f}" for n in nums) + ")"
        except ValueError:
            return ""
    tr = props.get("transform", "")
    m = re.search(r"Transform3D\(([^)]*)\)", tr)
    if m:
        nums = [n.strip() for n in m.group(1).split(",")]
        if len(nums) >= 12:
            try:
                return "pos=(" + ",".join(f"{float(n):.1f}" for n in nums[9:12]) + ")"
            except ValueError:
                return ""
    m = re.search(r"Transform2D\(([^)]*)\)", tr)
    if m:
        nums = [n.strip() for n in m.group(1).split(",")]
        if len(nums) >= 6:
            try:
                return "pos=(" + ",".join(f"{float(n):.1f}" for n in nums[4:6]) + ")"
            except ValueError:
                return ""
    return ""


def analyze_tscn(text: str, script_exports: dict | None = None,
                 keep_props: set | None = None) -> dict:
    """Analyze a .tscn/.tres text.

    Noise categories are mutually exclusive by priority: tile_data first,
    then uid, transform, sub_resource (remainder of sub-resource bodies),
    other_props. script_exports maps res:// script paths to @export names
    for override cross-checking."""
    script_exports = script_exports or {}
    keep = set(PROP_WHITELIST) | set(keep_props or ())
    noise = {"sub_resource": 0, "tile_data": 0, "transform": 0, "uid": 0, "other_props": 0}
    nodes, connections, scripts = [], [], []
    warnings, infos = [], []
    if "\x00" in text or (text.count("�") > max(4, len(text) // 100)):
        bad_line = next((i + 1 for i, ln in enumerate(text.splitlines())
                         if "\x00" in ln or "�" in ln), 1)
        warnings.append(f"line {bad_line}: binary content detected in text scene/resource file")
    ext_paths, sub_ids, sub_info = {}, set(), {}  # id -> (type, props dict)
    sections = split_sections(text)
    is_tres = any(n == "gd_resource" for n, _, _, _ in sections)
    for name, attrs, body, lineno in sections:
        if name == "__bad_header__":
            warnings.append(f"line {lineno}: malformed section header: {attrs.get('raw', '')}")
        if name in ("gd_scene", "gd_resource"):
            if "uid" in attrs:
                noise["uid"] += count_tokens(attrs["uid"])
            if attrs.get("format") == "2":
                infos.append(f"line {lineno}: format=2 (Godot 3) — tokens counted, "
                             "excluded from noise/brief")
        if name == "ext_resource" and "id" in attrs:
            ext_paths[attrs["id"]] = attrs.get("path", "")
        if name == "sub_resource" and "id" in attrs:
            sub_ids.add(attrs["id"])

    def resolve(val: str) -> str:
        m = EXTREF_RE.search(val or "")
        return ext_paths.get(m.group(1), val) if m else val

    def annotate(val: str) -> str:
        """Resolve refs and annotate sub-resources with their type; embedded
        ShaderMaterial reports its shader code token count."""
        out = resolve(val)
        m = SUBREF_RE.search(val or "")
        if m and m.group(1) in sub_info:
            stype, sprops = sub_info[m.group(1)]
            extra = stype or "sub_resource"
            if stype == "ShaderMaterial":
                sm = SUBREF_RE.search(sprops.get("shader", ""))
                if sm and sm.group(1) in sub_info:
                    code_tok = count_tokens(sub_info[sm.group(1)][1].get("code", ""))
                    extra += f"(embedded shader ~{code_tok} tokens)"
                elif sprops.get("shader"):
                    extra += f"(shader={resolve(sprops['shader'])})"
            out += f" [{extra}]"
        return out

    format2 = any(n in ("gd_scene", "gd_resource") and a.get("format") == "2"
                  for n, a, _, _ in sections)
    resource_type = next((a.get("type", "") for n, a, _, _ in sections
                          if n == "gd_resource"), "")
    referenced_ext, referenced_sub = {}, {}  # id -> first referencing line
    instance_paths = set()  # node paths that are scene instances (for overrides)
    tres_summary = []
    for name, attrs, body, lineno in sections:
        props, problems = iter_properties_checked(body, lineno)
        warnings += problems
        for _k, val, pline in props:
            for rid in EXTREF_RE.findall(val):
                referenced_ext.setdefault(rid, pline)
            for rid in SUBREF_RE.findall(val):
                referenced_sub.setdefault(rid, pline)
        if format2:
            continue  # counted in totals by caller; no noise/brief analysis
        if name == "sub_resource":
            if "id" in attrs:
                sub_info[attrs["id"]] = (attrs.get("type", ""),
                                         {k: v for k, v, _l in props})
            if is_tres and attrs.get("type") == "Animation":
                pd = {k: v for k, v, _l in props}
                nm = pd.get("resource_name", attrs.get("id", "?"))
                tres_summary.append(f"animation {nm} length={pd.get('length', '?')}")
            if is_tres and attrs.get("type") == "Shader":
                pd = {k: v for k, v, _l in props}
                code_tok = count_tokens(pd.get("code", ""))
                tres_summary.append(f"embedded shader code: ~{code_tok} tokens")
            body_text = "\n".join(body)
            body_tok = count_tokens(body_text)
            tile_tok = sum(count_tokens(v) for k, v, _l in props if is_tile_key(k))
            uid_tok = sum(count_tokens(u) for u in UID_RE.findall(body_text))
            noise["tile_data"] += tile_tok
            noise["uid"] += uid_tok
            noise["sub_resource"] += max(0, body_tok - tile_tok - uid_tok)
        elif name == "resource":  # .tres main body: content, not sub-resource noise
            tres_summary = _summarize_tres({"type": resource_type}, props, resolve, ext_paths) + tres_summary
            for k, v, _l in props:
                if is_tile_key(k) or TILESET_TILE_KEY_RE.match(k):
                    noise["tile_data"] += count_tokens(v)
                elif count_tokens(v) > 50:
                    noise["other_props"] += count_tokens(v)
        elif name == "ext_resource":
            if "uid" in attrs:
                noise["uid"] += count_tokens(attrs["uid"])
            if attrs.get("type") == "Script":
                scripts.append(attrs.get("path", ""))
        elif name == "node":
            node = {"name": attrs.get("name", "?"), "type": attrs.get("type", ""),
                    "parent": attrs.get("parent", ""), "line": lineno}
            path = f"{node['parent']}/{node['name']}" if node["parent"] else node["name"]
            is_instance = "instance" in attrs
            if is_instance:
                node["instance"] = resolve(attrs["instance"])
                instance_paths.add(path)
            under_instance = any(path == p or path.startswith(p + "/")
                                 for p in instance_paths)
            if "groups" in attrs:
                node["groups"] = attrs["groups"]
            if attrs.get("unique_name_in_owner") == "true":
                node["unique_name"] = True
            if "index" in attrs:
                node["index"] = attrs["index"]
            raw_props = {}
            for key, val, _l in props:
                raw_props[key] = val
                uid_tok = sum(count_tokens(u) for u in UID_RE.findall(val))
                noise["uid"] += uid_tok
                if key == "script":
                    node["script"] = resolve(val)
                elif is_tile_key(key):
                    noise["tile_data"] += count_tokens(val) - uid_tok
                elif key in TRANSFORM_KEYS:
                    noise["transform"] += count_tokens(val) - uid_tok
            exports = set(script_exports.get(node.get("script", ""), []))
            for key, val, _l in props:
                if key in ("script",) or is_tile_key(key) or key in TRANSFORM_KEYS:
                    continue
                if key in exports or is_instance or under_instance:
                    node.setdefault("overrides", {})[key] = val
                elif key in keep or EXTREF_RE.search(val) or SUBREF_RE.search(val):
                    node.setdefault("props", {})[key] = annotate(val)
                elif key.startswith("metadata/"):
                    node.setdefault("metadata_keys", []).append(key)
                    noise["other_props"] += count_tokens(val) - sum(
                        count_tokens(u) for u in UID_RE.findall(val))
                else:
                    noise["other_props"] += count_tokens(val) - sum(
                        count_tokens(u) for u in UID_RE.findall(val))
            origin = _origin_summary(raw_props)
            if origin:
                node["origin"] = origin
            nodes.append(node)
        elif name == "connection":
            conn = {"signal": attrs.get("signal", ""), "from": attrs.get("from", ""),
                    "to": attrs.get("to", ""), "method": attrs.get("method", "")}
            for extra in ("binds", "flags"):
                if extra in attrs:
                    conn[extra] = attrs[extra]
            connections.append(conn)
        elif name == "editable":
            nodes.append({"name": f"[editable] {attrs.get('path', '')}", "type": "editable",
                          "parent": "", "line": lineno})
    for rid in sorted(set(referenced_ext) - set(ext_paths)):
        warnings.append(f"line {referenced_ext[rid]}: dangling ExtResource reference: {rid}")
    for rid in sorted(set(referenced_sub) - sub_ids):
        warnings.append(f"line {referenced_sub[rid]}: dangling SubResource reference: {rid}")
    return {"noise": noise, "nodes": nodes, "connections": connections,
            "scripts": scripts, "warnings": warnings, "infos": infos,
            "tres_summary": tres_summary, "is_tres": is_tres, "format2": format2}


def _summarize_tres(attrs, props, resolve, ext_paths) -> list:
    """Graded .tres summary lines; never blank (generic fallback)."""
    rtype = attrs.get("type", "") if attrs else ""
    lines = [f"resource type={rtype or 'unknown'}"]
    pdict = {k: v for k, v, _l in props}
    if rtype == "TileSet" or any(TILESET_TILE_KEY_RE.match(k) for k in pdict):
        if "tile_size" in pdict:
            lines.append(f"tile_size={pdict['tile_size']}")
        sources = sorted({k.split("/")[0] for k in pdict if k.startswith("sources/")})
        tile_rows = sum(1 for k in pdict if TILESET_TILE_KEY_RE.match(k))
        lines.append(f"sources={len(sources)} tile_entries={tile_rows}")
        for k, v, _l in props:
            if k.endswith("/texture"):
                lines.append(f"{k}={resolve(v)}")
        phys = sorted({k.split("/")[1] for k in pdict
                       if k.startswith("physics_layer_")})
        if phys:
            lines.append(f"physics_layers={phys}")
    elif "albedo_color" in pdict or "albedo_texture" in pdict or rtype.endswith("Material"):
        for k in ("albedo_color", "albedo_texture", "metallic", "roughness",
                  "transparency"):
            if k in pdict:
                lines.append(f"{k}={resolve(pdict[k])}")
        if "shader" in pdict:
            sv = pdict["shader"]
            sm = SUBREF_RE.search(sv)
            if sm:
                lines.append(f"shader=embedded SubResource({sm.group(1)})")
            else:
                lines.append(f"shader={resolve(sv)}")
        params = [k for k in pdict if k.startswith("shader_parameter/")]
        if params:
            lines.append(f"shader_parameters={params}")
    elif rtype in ("AnimationLibrary", "Animation"):
        for k, v, _l in props:
            if k == "length":
                lines.append(f"length={v}")
            elif k == "_data":
                names = re.findall(r'"([^"]+)"\s*:', v)
                lines.append(f"animations={names}")
            elif k.startswith("_data/"):
                lines.append(f"animation {k.split('/', 1)[1]}")
            elif k == "resource_name":
                lines.append(f"name={v}")
    else:
        for k, v, _l in props:
            tok = count_tokens(v)
            if tok <= 20 and "\n" not in v:
                lines.append(f"{k}={v}")
            else:
                lines.append(f"{k}: <~{tok} tokens of data>")
    if len(lines) == 1:
        lines.append(f"properties={len(props)}")
    return lines


def analyze_project_godot(text: str, uid_map: dict | None = None) -> dict:
    uid_map = uid_map or {}
    out = {"autoloads": {}, "main_scene": "", "input_actions": [],
           "layer_names": {}, "global_groups": []}
    section = ""
    for ln in text.splitlines():
        m = re.match(r"^\[([^\]]+)\]", ln)
        if m:
            section = m.group(1)
            continue
        if "=" not in ln or ln.startswith((" ", "\t", ";")):
            continue
        key, _, val = ln.partition("=")
        key, val = key.strip(), val.strip().strip('"')
        if section == "autoload":
            out["autoloads"][key] = uid_map.get(val, val)
        elif section == "input":
            out["input_actions"].append(key)
        elif section == "application" and key == "run/main_scene":
            out["main_scene"] = uid_map.get(val, val)
        elif section == "layer_names":
            out["layer_names"][key] = val  # keys look like 2d_physics/layer_1
        elif section == "global_group":
            out["global_groups"].append(key)
    return out


# ---------------- project scan ----------------

def collect_files(project_dir: str):
    """Returns (all_files, addon_files, binary_scene_files, uid_map).
    Addons stay in the total (benchmark parity) and are also reported as
    their own line. uid_map resolves uid:// refs via .uid sidecar files."""
    out, addons, binaries, uid_map = [], [], [], {}
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, project_dir)
            if fn.endswith(".uid"):
                try:
                    uid = read_text(p).strip()
                    target = "res://" + rel[:-len(".uid")].replace(os.sep, "/")
                    if uid.startswith("uid://"):
                        uid_map[uid] = target
                except OSError:
                    pass
            elif os.path.splitext(fn)[1] in (".scn", ".res"):
                binaries.append(p)
            elif fn == "project.godot" or os.path.splitext(fn)[1] in TEXT_EXTS:
                out.append(p)
                if rel.split(os.sep)[0] == "addons":
                    addons.append(p)
    return sorted(out), sorted(addons), sorted(binaries), uid_map


def file_type(path: str) -> str:
    if os.path.basename(path) == "project.godot":
        return "project.godot"
    return os.path.splitext(path)[1].lstrip(".")


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def mcp_overhead(project_dir: str) -> dict:
    """Estimate MCP tool-definition context cost from local config files.
    Counts configured servers; per-server tool counts are unknown offline, so the
    estimate is a range per server assuming a typical 25–50 tool server."""
    servers = []
    mcp_json = os.path.join(project_dir, ".mcp.json")
    if os.path.exists(mcp_json):
        try:
            cfg = json.loads(read_text(mcp_json))
            servers += list(cfg.get("mcpServers", {}).keys())
        except (json.JSONDecodeError, OSError):
            pass
    codex_toml = os.path.join(project_dir, ".codex", "config.toml")
    if os.path.exists(codex_toml):
        servers += re.findall(r"\[mcp_servers\.([\w\-]+)\]", read_text(codex_toml))
    servers = sorted(set(servers))  # same server in both configs counts once
    # Range anchors are the two public data points: ~25 tools ≈ 6.5k (260/tool),
    # 50+ tools > 40k (~800/tool). Tool counts per server are unknown offline,
    # so this is a context-occupancy estimate (before prompt caching), not a bill.
    lo = len(servers) * 25 * MCP_TOK_PER_TOOL[0]
    hi = len(servers) * 50 * MCP_TOK_PER_TOOL[1]
    return {"servers": servers, "est_context_tokens_range": [lo, hi],
            "note": "context tokens before caching; assumes 25–50 tools/server at "
                    "260–800 tok/tool (public reports); scans .mcp.json and .codex/config.toml only"}


def _scan(project_dir: str):
    """Single pass over project files; returns per-file records + analyses."""
    files, addons, binaries, uid_map = collect_files(project_dir)
    texts = {}
    for p in files:
        try:
            texts[p] = read_text(p)
        except OSError:
            texts[p] = ""
    script_exports = {}
    for p in files:
        if file_type(p) == "gd":
            rel = "res://" + os.path.relpath(p, project_dir).replace(os.sep, "/")
            script_exports[rel] = analyze_gd(texts[p])["exports"]
    return files, addons, binaries, uid_map, texts, script_exports


def profile(project_dir: str) -> dict:
    if not os.path.exists(os.path.join(project_dir, "project.godot")):
        return {"error": f"no project.godot anchor in {project_dir}", "exit_code": 2}
    files, addons, binaries, uid_map, texts, script_exports = _scan(project_dir)
    per_file, by_type, warnings, infos = [], {}, [], []
    for b in binaries:  # binary scenes excluded loudly, as info (expected处置)
        infos.append(f"{os.path.relpath(b, project_dir)}: binary scene/resource excluded from counts")
    noise_tot = {"sub_resource": 0, "tile_data": 0, "transform": 0, "uid": 0, "other_props": 0}
    for path in files:
        rel = os.path.relpath(path, project_dir).replace(os.sep, "/")
        t = file_type(path)
        text = texts[path]
        tok = count_tokens(text)
        entry = {"path": rel, "type": t, "tokens": tok}
        try:
            if t in ("tscn", "tres"):
                a = analyze_tscn(text, script_exports)
                for k in noise_tot:
                    noise_tot[k] += a["noise"][k]
                entry["nodes"] = len(a["nodes"])
                entry["connections"] = len(a["connections"])
                warnings += [f"{rel}: {w}" for w in a["warnings"]]
                infos += [f"{rel}: {w}" for w in a["infos"]]
            elif t == "gd":
                entry["signatures"] = len(analyze_gd(text)["signatures"])
        except Exception as e:  # malformed file: warn, keep partial output + token count
            warnings.append(f"{rel}: parse failed ({e}); tokens still counted")
        per_file.append(entry)
        by_type[t] = by_type.get(t, 0) + tok
    total = sum(f["tokens"] for f in per_file)
    addon_set = {os.path.relpath(p, project_dir).replace(os.sep, "/") for p in addons}
    return {
        "schema_version": SCHEMA_VERSION, "project_dir": project_dir,
        "tokenizer": "cl100k_base (approximate)",
        "total_tokens": total, "tokens_by_type": by_type,
        "top10": sorted(per_file, key=lambda f: (-f["tokens"], f["path"]))[:10],
        "per_file": per_file,
        "noise": noise_tot,
        "addons_tokens": sum(f["tokens"] for f in per_file if f["path"] in addon_set),
        "mcp_overhead": mcp_overhead(project_dir),
        "warnings": warnings, "infos": infos,
        "exit_code": 1 if warnings else 0,
    }


def _require_anchor(project_dir: str):
    if not os.path.exists(os.path.join(project_dir, "project.godot")):
        print(f"error: no project.godot anchor in {project_dir}", file=sys.stderr)
        raise SystemExit(2)


def _decode_layers(value: str, layer_names: dict, kind: str) -> str:
    """Decode a collision layer/mask bitmask using layer_names when known."""
    try:
        mask = int(value)
    except (TypeError, ValueError):
        return value
    names = []
    for bit in range(32):
        if mask & (1 << bit):
            nm = layer_names.get(f"{kind}/layer_{bit + 1}", "")
            names.append(f"{bit + 1}:{nm}" if nm else str(bit + 1))
    return f"{value} (layers {','.join(names)})" if names else value


def _with_header(raw_total: int, body_out: str) -> str:
    """Header whose brief token count equals the FULL output count."""
    tpl = (f"<!-- godot-ctx brief: raw project {raw_total:,} tokens -> "
           f"brief {{n:,}} tokens (cl100k_base, approximate) -->")
    n = count_tokens(body_out)
    for _ in range(4):
        out = tpl.format(n=n) + "\n\n" + body_out
        m = count_tokens(out)
        if m == n:
            return out
        n = m
    return tpl.format(n=n) + "\n\n" + body_out


def brief(project_dir: str, budget: int | None, keep_props: set | None = None) -> str:
    text, _ = brief_report(project_dir, budget, keep_props)
    return text


def brief_report(project_dir: str, budget: int | None,
                 keep_props: set | None = None) -> tuple:
    """brief() plus located parse warnings (for exit-code semantics)."""
    _require_anchor(project_dir)
    files, _, _, uid_map, texts, script_exports = _scan(project_dir)
    pg = analyze_project_godot(texts[os.path.join(project_dir, "project.godot")], uid_map)
    main_scene = pg["main_scene"].replace("res://", "")
    autoload_files = {v.replace("res://", "").lstrip("*") for v in pg["autoloads"].values()}
    # Reference counts: ext_resource/instance/script refs + gd preload/load refs.
    refs = {}
    for p in files:
        for target in re.findall(r'(?:preload|load)\("(res://[^"]+)"\)', texts[p]):
            refs[target.replace("res://", "")] = refs.get(target.replace("res://", ""), 0) + 1
        for target in re.findall(r'path="(res://[^"]+)"', texts[p]):
            refs[target.replace("res://", "")] = refs.get(target.replace("res://", ""), 0) + 1
    chunks, raw_total, warnings = [], 0, []
    for path in files:
        text, t = texts[path], file_type(path)
        raw_total += count_tokens(text)
        rel = os.path.relpath(path, project_dir).replace(os.sep, "/")
        if t == "project.godot":
            lines = [f"main_scene={pg['main_scene']}",
                     "autoloads=" + ", ".join(f"{k}={v}" for k, v in pg["autoloads"].items()),
                     f"input={pg['input_actions']}"]
            if pg["layer_names"]:
                lines.append("layer_names=" + ", ".join(
                    f"{k}={v}" for k, v in sorted(pg["layer_names"].items())))
            if pg["global_groups"]:
                lines.append(f"global_groups={pg['global_groups']}")
            chunks.append((rel, "\n".join(lines)))
        elif t in ("tscn", "tres"):
            a = analyze_tscn(text, script_exports, keep_props)
            warnings += [f"{rel}: {w}" for w in a["warnings"]]
            if a["format2"]:
                continue
            lines = list(a["tres_summary"])
            for n in a["nodes"]:
                s = f"{n['parent'] + '/' if n['parent'] else ''}{n['name']}({n['type']})"
                if "index" in n:
                    s += f"[{n['index']}]"
                if "instance" in n:
                    s += f" instance={n['instance']}"
                if "script" in n:
                    s += f" script={n['script']}"
                if n.get("unique_name"):
                    s += " %unique"
                if "groups" in n:
                    s += f" groups={n['groups']}"
                if "origin" in n:
                    s += f" {n['origin']}"
                for k, v in n.get("props", {}).items():
                    if k in ("collision_layer", "collision_mask"):
                        kind = "2d_physics" if "2D" in n["type"] or n["type"].endswith("2D") \
                            else "3d_physics"
                        v = _decode_layers(v, pg["layer_names"], kind)
                    s += f" {k}={v}"
                for k, v in n.get("overrides", {}).items():
                    s += f" override:{k}={v}"
                if n.get("metadata_keys"):
                    s += f" metadata={n['metadata_keys']}"
                lines.append(s)
            for c in a["connections"]:
                dest = c["method"] if c["to"] in ("", ".") else f"{c['to']}.{c['method']}"
                line = f"signal {c['signal']}: {c['from']} -> {dest}"
                if "binds" in c:
                    line += f" binds={c['binds']}"
                lines.append(line)
            if lines:
                chunks.append((rel, "\n".join(lines)))
        elif t == "gd":
            sigs = analyze_gd(text)["signatures"]
            if sigs:
                chunks.append((rel, "\n".join(sigs)))

    def priority(item):
        rel, body = item
        core = 0 if (rel == "project.godot" or rel == main_scene
                     or rel in autoload_files) else 1
        density = (1 + refs.get(rel, 0)) / max(1, count_tokens(body))
        return (core, -refs.get(rel, 0), -density, rel)

    chunks.sort(key=priority)
    if budget is None:
        body_out = "\n\n".join(f"## {rel}\n{body}" for rel, body in chunks)
        return _with_header(raw_total, body_out), warnings
    if budget <= 0:
        return "", warnings
    # Strict budget with exact accounting: L0 block headers are reserved
    # before any body filling, so core files are truncated, never dropped,
    # whenever the header itself fits.
    def is_core(rel):
        return rel == "project.godot" or rel == main_scene or rel in autoload_files

    core_order = {"project.godot": 0, main_scene: 1}
    ordered = sorted(chunks, key=lambda c: (0 if is_core(c[0]) else 1,
                                            core_order.get(c[0], 2), priority(c)))
    pieces = {}  # rel -> piece text

    def total_now():
        body = "\n\n".join(pieces[r] for r, _ in ordered if r in pieces)
        return count_tokens(_with_header(raw_total, body))

    for rel, body in ordered:
        if not is_core(rel):
            continue
        nlines = len(body.splitlines())
        pieces[rel] = f"## {rel}\n… (+{nlines} lines omitted)"
        if total_now() > budget:
            del pieces[rel]
    for rel, body in ordered:
        lines = body.splitlines()
        full = f"## {rel}\n{body}"
        prev = pieces.get(rel)
        pieces[rel] = full
        if total_now() <= budget:
            continue
        # Truncate lines from the end until it fits (note reserved first).
        kept = list(lines)
        while kept:
            kept.pop()
            note = f"… (+{len(lines) - len(kept)} lines omitted)"
            pieces[rel] = f"## {rel}\n" + "\n".join(kept + [note])
            if total_now() <= budget:
                break
        else:
            if prev is not None:
                pieces[rel] = prev
            elif is_core(rel):
                pieces[rel] = f"## {rel}\n… (+{len(lines)} lines omitted)"
                if total_now() > budget:
                    del pieces[rel]
            else:
                del pieces[rel]
    omitted = [rel for rel, _ in ordered if rel not in pieces]
    body_out = "\n\n".join(pieces[r] for r, _ in ordered if r in pieces)
    if omitted:
        cand = "<!-- omitted for budget: " + ", ".join(omitted) + " -->"
        while omitted and count_tokens(_with_header(raw_total, body_out + "\n\n" + cand)) > budget:
            omitted.pop()
            cand = "<!-- omitted for budget: " + ", ".join(omitted) + ", … -->"
        if omitted and count_tokens(_with_header(raw_total, body_out + "\n\n" + cand)) <= budget:
            body_out = body_out + "\n\n" + cand
    out = _with_header(raw_total, body_out)
    return (out if count_tokens(out) <= budget else ""), warnings


def ignore_list(project_dir: str, threshold: int = IGNORE_DEFAULT_THRESHOLD,
                fmt: str = "all") -> str:
    text, _ = ignore_report(project_dir, threshold, fmt)
    return text


def ignore_report(project_dir: str, threshold: int = IGNORE_DEFAULT_THRESHOLD,
                  fmt: str = "all") -> tuple:
    _require_anchor(project_dir)
    r = profile(project_dir)
    heavy, heavy_gd = [], []
    for f in r["per_file"]:
        if f["type"] in ("tscn", "tres") and f["tokens"] > threshold:
            heavy.append(f["path"])
        elif f["type"] == "gd" and f["tokens"] > threshold * 4:
            heavy_gd.append(f["path"])
    sections = {}
    plain = ["# godot-ctx ignore suggestions (file-level; in-file noise is brief's job)",
             f"# threshold: tscn/tres > {threshold} tokens; project.godot and .gd are never hard-ignored"]
    if r["addons_tokens"]:
        plain.append("addons/**")
    plain += heavy
    if heavy_gd:
        plain += ["# large scripts — prefer `godot-ctx brief` over ignoring:"]
        plain += [f"# {p} (script: use brief, do not hard-ignore)" for p in heavy_gd]
    sections["plain"] = plain
    agents = ["## AGENTS.md snippet",
              "Do not read these files in full; run `godot-ctx brief` instead:"]
    agents += [f"- {p}" for p in heavy]
    sections["agents"] = agents
    claude = ["## CLAUDE.md snippet",
              "Do not read these files in full; run `godot-ctx brief` instead:"]
    claude += [f"- {p}" for p in heavy]
    sections["claude"] = claude
    cursor = ["## .cursorignore / .codexignore-style rules",
              "# WARNING: hard exclusion — the tool will not see these files at all.",
              "# Prefer the AGENTS.md/CLAUDE.md soft instruction unless you mean it."]
    if r["addons_tokens"]:
        cursor.append("addons/**")
    cursor += heavy
    sections["cursor"] = cursor
    order = ["plain", "agents", "claude", "cursor"] if fmt == "all" else [fmt]
    return "\n\n".join("\n".join(sections[k]) for k in order), r["warnings"]


def main():
    ap = argparse.ArgumentParser(prog="godot-ctx")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("profile", "brief", "ignore"):
        p = sub.add_parser(name)
        p.add_argument("project")
        if name == "profile":
            p.add_argument("--json", action="store_true")
        if name == "brief":
            p.add_argument("--budget", type=int, default=None)
            p.add_argument("--keep-prop", action="append", default=[],
                           help="extra property to keep in brief (repeatable)")
        if name == "ignore":
            p.add_argument("--threshold", type=int, default=IGNORE_DEFAULT_THRESHOLD)
            p.add_argument("--format", choices=["all", "plain", "agents", "claude", "cursor"],
                           default="all")
    args = ap.parse_args()
    if args.cmd == "profile":
        r = profile(args.project)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
            if "error" in r:
                print(r["error"], file=sys.stderr)
        elif "error" in r:
            print(r["error"], file=sys.stderr)
        else:
            total = r["total_tokens"]
            print(f"total: {total:,} tokens ({r['tokenizer']})")
            for t, v in sorted(r["tokens_by_type"].items(), key=lambda kv: -kv[1]):
                pct = v / total * 100 if total else 0.0
                print(f"  {t}: {v:,} ({pct:.1f}%)")
            print("top files:")
            for f in r["top10"]:
                print(f"  {f['path']}: {f['tokens']:,}")
            print("noise:", {k: f"{v:,}" for k, v in r["noise"].items()})
            if r["addons_tokens"]:
                print(f"  of which addons/: {r['addons_tokens']:,} tokens (agents usually should not read these)")
            m = r["mcp_overhead"]
            if m["servers"]:
                lo, hi = m["est_context_tokens_range"]
                print(f"mcp: {m['servers']} est {lo:,}–{hi:,} context tokens ({m['note']})")
            for w in r["infos"]:
                print(f"info: {w}", file=sys.stderr)
            for w in r["warnings"]:
                print(f"warning: {w}", file=sys.stderr)
        sys.exit(r.get("exit_code", 0))
    elif args.cmd == "brief":
        text, warns = brief_report(args.project, args.budget, set(args.keep_prop))
        print(text)
        for w in warns:
            print(f"warning: {w}", file=sys.stderr)
        sys.exit(1 if warns else 0)
    else:
        text, warns = ignore_report(args.project, args.threshold, args.format)
        print(text)
        for w in warns:
            print(f"warning: {w}", file=sys.stderr)
        sys.exit(1 if warns else 0)


if __name__ == "__main__":
    main()
