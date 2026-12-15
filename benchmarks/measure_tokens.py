#!/usr/bin/env python3
"""
Godot 4 项目 token 浪费结构测量脚本。

用途：估算 AI 编程代理直接读取 Godot 项目文本文件（.tscn/.tres/.gd/project.godot）
时的 token 消耗结构，并粗测「瘦身版」上下文（只保留节点层级/类型/脚本路径/
信号连接/脚本签名）能省多少。

分词：tiktoken cl100k_base（GPT-4 系近似分词）。不同模型的分词器略有差异，
数字为近似值，适合做结构对比，不适合当作某一模型的精确账单。

用法：
    python measure_tokens.py <project_dir> [<project_dir> ...] [--json out.json]

输出：stdout 打印 markdown 表格；--json 时另存结构化结果。
"""
import argparse
import json
import os
import re
import sys

import tiktoken

ENC = tiktoken.get_encoding("cl100k_base")

TEXT_EXTS = {".tscn", ".tres", ".gd"}
SPECIAL_FILES = {"project.godot"}


def count_tokens(text: str) -> int:
    return len(ENC.encode(text))


def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def collect_files(project_dir: str):
    """收集项目内 .tscn/.tres/.gd 与 project.godot，跳过 .git/.godot。"""
    out = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in (".git", ".godot")]
        for fn in files:
            if fn in SPECIAL_FILES or os.path.splitext(fn)[1] in TEXT_EXTS:
                out.append(os.path.join(root, fn))
    return sorted(out)


def file_type(path: str) -> str:
    if os.path.basename(path) == "project.godot":
        return "project.godot"
    return os.path.splitext(path)[1].lstrip(".")


# ---------------- .tscn 噪音粗测 ----------------

SECTION_RE = re.compile(r"^\[(\w+)([^\]]*)\]")


def tscn_noise(text: str) -> dict:
    """
    把 .tscn 按行切块，粗分三类可剥离噪音，分别计 token：
    - sub_resource 段：[sub_resource ...] 头到下一段头之间的全部行
      （几何/网格/动画关键帧/材质参数等，代理理解场景结构通常不需要）
    - uid 行：含 uid= 或 uid:// 的行（资源标识噪音）
    - transform 行：以 transform = 开头的行（Transform2D/3D 坐标矩阵）
    注意：三类可能重叠（如 sub_resource 段内也有 transform 行），
    故分别报告各自占比，不做简单相加；另算「并集」占比（任一命中即算噪音）。
    """
    lines = text.splitlines(keepends=True)
    in_sub = False
    sub_chunks, uid_chunks, tr_chunks, union_chunks = [], [], [], []
    for ln in lines:
        m = SECTION_RE.match(ln)
        if m:
            in_sub = m.group(1) == "sub_resource"
        is_uid = ("uid=" in ln) or ("uid://" in ln)
        is_tr = ln.lstrip().startswith("transform =")
        if in_sub:
            sub_chunks.append(ln)
        if is_uid:
            uid_chunks.append(ln)
        if is_tr:
            tr_chunks.append(ln)
        if in_sub or is_uid or is_tr:
            union_chunks.append(ln)
    total = count_tokens(text)
    return {
        "tscn_total_tokens": total,
        "sub_resource_tokens": count_tokens("".join(sub_chunks)),
        "uid_tokens": count_tokens("".join(uid_chunks)),
        "transform_tokens": count_tokens("".join(tr_chunks)),
        "noise_union_tokens": count_tokens("".join(union_chunks)),
    }


# ---------------- 瘦身版生成（粗糙但可复现） ----------------

def slim_tscn(text: str) -> str:
    """
    只保留：场景头（去 uid）、脚本 ext_resource、节点头（名/类型/父级/实例引用）、
    节点内的 script 挂载行、全部 [connection] 信号连接段。
    丢弃：sub_resource、其余所有属性行。
    """
    out = []
    section = None
    for ln in text.splitlines():
        m = SECTION_RE.match(ln)
        if m:
            section = m.group(1)
            if section == "gd_scene":
                out.append("[gd_scene]")
            elif section == "ext_resource" and 'type="Script"' in ln:
                out.append(re.sub(r'\s*uid="[^"]*"', "", ln))
            elif section == "node":
                out.append(re.sub(r'\s*uid="[^"]*"', "", ln))
            elif section == "connection":
                out.append(ln)
            continue
        if section == "node" and ln.startswith("script ="):
            out.append(ln)
    return "\n".join(out)


def slim_tres(text: str) -> str:
    """只保留资源头（去 uid）、脚本 ext_resource 与 script 挂载行。"""
    out = []
    for ln in text.splitlines():
        m = SECTION_RE.match(ln)
        if m:
            if m.group(1) == "gd_resource":
                out.append("[gd_resource]")
            elif m.group(1) == "ext_resource" and 'type="Script"' in ln:
                out.append(re.sub(r'\s*uid="[^"]*"', "", ln))
            continue
        if ln.startswith("script ="):
            out.append(ln)
    return "\n".join(out)


GD_KEEP_PREFIXES = ("class_name ", "extends ", "signal ", "@export", "func ")


def slim_gd(text: str) -> str:
    """
    只保留脚本签名层：class_name / extends / signal / @export 行 /
    func 签名（取到冒号为止，跨行签名只取首行——粗糙之处）。
    """
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith(GD_KEEP_PREFIXES):
            out.append(s)
    return "\n".join(out)


def slim_project_godot(text: str) -> str:
    """只保留 [autoload]、[input]、[layer_names] 段与 application 的主场景行。"""
    out = []
    section = None
    for ln in text.splitlines():
        m = re.match(r"^\[([^\]]+)\]", ln)
        if m:
            section = m.group(1)
            if section in ("autoload", "input", "layer_names"):
                out.append(ln)
            continue
        if section in ("autoload", "input", "layer_names"):
            if ln.strip():
                out.append(ln)
        elif section == "application" and ln.startswith("run/main_scene"):
            out.append(ln)
    return "\n".join(out)


SLIMMERS = {
    "tscn": slim_tscn,
    "tres": slim_tres,
    "gd": slim_gd,
    "project.godot": slim_project_godot,
}


# ---------------- 主测量 ----------------

def measure_project(project_dir: str, full: bool = False) -> dict:
    files = collect_files(project_dir)
    per_file = []
    by_type = {}
    noise_tot = {"tscn_total_tokens": 0, "sub_resource_tokens": 0,
                 "uid_tokens": 0, "transform_tokens": 0, "noise_union_tokens": 0}
    slim_total = 0
    slim_by_type = {}

    for path in files:
        text = read_text(path)
        tok = count_tokens(text)
        t = file_type(path)
        rel = os.path.relpath(path, project_dir)
        per_file.append({"path": rel, "type": t, "tokens": tok,
                         "bytes": os.path.getsize(path)})
        by_type[t] = by_type.get(t, 0) + tok

        slim_tok = count_tokens(SLIMMERS[t](text))
        slim_total += slim_tok
        slim_by_type[t] = slim_by_type.get(t, 0) + slim_tok

        if t == "tscn":
            n = tscn_noise(text)
            for k in noise_tot:
                noise_tot[k] += n[k]

    total = sum(f["tokens"] for f in per_file)
    top10 = sorted(per_file, key=lambda f: -f["tokens"])[:10]
    counts = {}
    for f in per_file:
        counts[f["type"]] = counts.get(f["type"], 0) + 1

    result = {
        "project_dir": project_dir,
        "file_count": len(per_file),
        "counts_by_type": counts,
        "total_tokens": total,
        "tokens_by_type": by_type,
        "top10": top10,
        "tscn_noise": noise_tot,
        "slim_total_tokens": slim_total,
        "slim_by_type": slim_by_type,
        "savings_pct": (1 - slim_total / total) * 100 if total else 0,
    }
    if full:
        result["per_file"] = sorted(per_file, key=lambda f: f["path"])
    return result


def pct(part, whole):
    return f"{part / whole * 100:.1f}%" if whole else "—"


def print_markdown(r: dict):
    name = os.path.basename(os.path.normpath(r["project_dir"]))
    print(f"\n### {name}\n")
    print(f"- 文件数：{r['file_count']}（" +
          "，".join(f"{k} {v}" for k, v in sorted(r["counts_by_type"].items())) + "）")
    print(f"- 原始总 token：{r['total_tokens']:,}")
    print("\n| 类型 | token | 占比 | 瘦身后 token |")
    print("|---|---:|---:|---:|")
    for t in sorted(r["tokens_by_type"], key=lambda t: -r["tokens_by_type"][t]):
        print(f"| {t} | {r['tokens_by_type'][t]:,} | "
              f"{pct(r['tokens_by_type'][t], r['total_tokens'])} | "
              f"{r['slim_by_type'].get(t, 0):,} |")
    print("\nTop 10 耗 token 文件：\n")
    print("| 文件 | 类型 | token | 占总量 |")
    print("|---|---|---:|---:|")
    for f in r["top10"]:
        print(f"| {f['path']} | {f['type']} | {f['tokens']:,} | "
              f"{pct(f['tokens'], r['total_tokens'])} |")
    n = r["tscn_noise"]
    if n["tscn_total_tokens"]:
        print("\n.tscn 噪音粗测（占 .tscn 总量）：\n")
        print("| 类别 | token | 占比 |")
        print("|---|---:|---:|")
        print(f"| sub_resource 段 | {n['sub_resource_tokens']:,} | {pct(n['sub_resource_tokens'], n['tscn_total_tokens'])} |")
        print(f"| uid 行 | {n['uid_tokens']:,} | {pct(n['uid_tokens'], n['tscn_total_tokens'])} |")
        print(f"| transform 行 | {n['transform_tokens']:,} | {pct(n['transform_tokens'], n['tscn_total_tokens'])} |")
        print(f"| 噪音并集 | {n['noise_union_tokens']:,} | {pct(n['noise_union_tokens'], n['tscn_total_tokens'])} |")
    print(f"\n瘦身对比：{r['total_tokens']:,} → {r['slim_total_tokens']:,}，"
          f"可节省 {r['savings_pct']:.1f}%")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("projects", nargs="+")
    ap.add_argument("--json", default=None)
    ap.add_argument("--full", action="store_true",
                    help="include the full per-file token list in JSON output")
    args = ap.parse_args()

    results = []
    for p in args.projects:
        r = measure_project(p, full=args.full)
        results.append(r)
        print_markdown(r)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"\nJSON 已写入 {args.json}", file=sys.stderr)


if __name__ == "__main__":
    main()
