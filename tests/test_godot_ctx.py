import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import godot_ctx as g

ROOT = os.path.join(os.path.dirname(__file__), "..")
VALIDATION = os.path.join(ROOT, "validation")
PROJECTS = {
    "tps-demo": os.path.join(VALIDATION, "projects", "tps-demo"),
    "3d/platformer": os.path.join(VALIDATION, "projects", "godot-demo-projects", "3d", "platformer"),
    "2d/platformer": os.path.join(VALIDATION, "projects", "godot-demo-projects", "2d", "platformer"),
    "squash_the_creeps": os.path.join(VALIDATION, "projects", "godot-demo-projects", "3d", "squash_the_creeps"),
}
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "mini_project")


def test_totals_match_results_json():
    """SPEC acceptance layer 1: totals must match benchmarks/results.json exactly.

    The four public demo projects are not vendored into this repo; this test
    runs when they are present locally (validation/projects/) and skips in CI.
    """
    results = os.path.join(ROOT, "benchmarks", "results.json")
    if not os.path.exists(results):
        results = os.path.join(VALIDATION, "results.json")
    with open(results) as f:
        bench = json.load(f)
    checked = 0
    for name, path in PROJECTS.items():
        if not os.path.isdir(path):
            continue
        match = [r for r in bench if os.path.normpath(r["project_dir"]).endswith(
            os.path.normpath(name)) or os.path.normpath(r["project_dir"]).endswith(
            os.path.normpath(path.split("projects/")[-1]))]
        assert match, f"no benchmark entry for {name}"
        r = g.profile(path)
        assert r["total_tokens"] == match[0]["total_tokens"], name
        checked += 1
    if checked == 0:
        pytest.skip("validation projects not present (not vendored into repo)")


def test_per_file_matches_baseline():
    """Full per-file exactness vs benchmarks/per-file.json (independent script)."""
    baseline = os.path.join(ROOT, "benchmarks", "per-file.json")
    if not os.path.exists(baseline):
        pytest.skip("per-file baseline not present")
    with open(baseline) as f:
        entries = json.load(f)
    checked = 0
    for entry in entries:
        path = os.path.join(VALIDATION, entry["project_dir"])
        if not os.path.isdir(path):
            continue
        r = g.profile(path)
        prof = {x["path"]: x["tokens"] for x in r["per_file"]}
        base = {x["path"]: x["tokens"] for x in entry["per_file"]}
        assert prof == base, entry["project_dir"]
        checked += 1
    if checked == 0:
        pytest.skip("validation projects not present (not vendored into repo)")


def test_fixture_totals():
    """Fixture totals cross-validated against benchmarks/measure_tokens.py (482)."""
    r = g.profile(FIXTURE)
    assert r["total_tokens"] == 482
    assert r["exit_code"] == 0
    top = {f["path"]: f["tokens"] for f in r["top10"]}
    assert top["main.tscn"] == 242


def test_multiline_value_parsing():
    body = ['keys = PackedFloat32Array(0, 1,', '2, 3)', 'transform = Transform3D(1, 0, 0)']
    props = dict(g.iter_properties(body))
    assert props["keys"].count("\n") == 1 and "2, 3)" in props["keys"]
    assert "transform" in props


def test_string_brackets_ignored():
    body = ['code = "func f(): pass # )"', 'x = 1']
    props = dict(g.iter_properties(body))
    assert props["x"] == "1"


def test_node_header_attrs():
    text = '[gd_scene format=3]\n\n[node name="Player" type="CharacterBody2D" groups=["player"] unique_name_in_owner=true]\n'
    a = g.analyze_tscn(text)
    assert a["nodes"][0]["unique_name"] is True
    assert "player" in a["nodes"][0]["groups"]


def test_gd_multiline_signature():
    text = "func move(a: int,\n        b: int) -> void:\n    pass\n"
    sigs = g.analyze_gd(text)["signatures"]
    assert any("b: int" in s for s in sigs)


def test_missing_anchor_exit_code():
    r = g.profile("/tmp")
    assert r["exit_code"] == 2


def test_malformed_tscn_no_crash():
    a = g.analyze_tscn('[node name="X" type="Node"]\nprop = Array[1, 2,\n')
    assert a["nodes"][0]["name"] == "X"


def test_brief_budget():
    out = g.brief(FIXTURE, budget=200)
    assert g.count_tokens(out) <= 200  # strict: header+footer counted in budget
    assert "project.godot" in out  # L0 core never dropped
    assert "main.tscn" in out  # main scene is L0 core


def _mk_project(tmp_path, files):
    (tmp_path / "project.godot").write_text('[application]\nrun/main_scene="res://main.tscn"\n')
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return str(tmp_path)


def test_endoftext_literal_no_crash(tmp_path):  # B1
    d = _mk_project(tmp_path, {"a.gd": 'var s = "<|endoftext|>"\n'})
    r = g.profile(d)
    assert r["total_tokens"] > 0 and r["exit_code"] == 0


def test_addons_in_total_and_reported(tmp_path):  # B2
    d = _mk_project(tmp_path, {"main.gd": "extends Node\n",
                               "addons/x/x.gd": "extends Node\n# pad pad pad pad\n"})
    r = g.profile(d)
    assert r["addons_tokens"] > 0
    assert r["total_tokens"] > r["addons_tokens"]  # total includes addons (benchmark parity)


def test_flush_left_array_not_a_section():  # B4
    text = ('[gd_scene format=3]\n\n[node name="N" type="Node"]\n'
            'arr = [1, 2,\n[3, 4]]\nx = 1\n')
    a = g.analyze_tscn(text)
    assert len(a["nodes"]) == 1


def test_multi_groups_not_truncated():  # B4
    text = '[gd_scene format=3]\n\n[node name="P" type="Node" groups=["player", "enemies"]]\n'
    a = g.analyze_tscn(text)
    assert "enemies" in a["nodes"][0]["groups"]


def test_format2_and_binary_warnings(tmp_path):  # SPEC v1: expected处置 = info, exit 0
    d = _mk_project(tmp_path, {"old.tscn": '[gd_scene format=2]\n\n[node name="N" type="Node"]\n',
                               "bin.scn": "binary"})
    r = g.profile(d)
    assert any("format=2" in w for w in r["infos"])
    assert any("binary" in w for w in r["infos"])
    assert r["exit_code"] == 0
    assert r["total_tokens"] > 0  # format=2 tokens counted (benchmark parity)


def test_truncated_tscn_warns_with_line(tmp_path):  # B7
    d = _mk_project(tmp_path, {"bad.tscn": '[gd_scene format=3]\n\n[node name="N" type="Node"]\nprop = Array[1, 2,\n'})
    r = g.profile(d)
    assert any("truncated" in w and "line" in w for w in r["warnings"])
    assert r["exit_code"] == 1


def test_brief_budget_zero_and_anchor(tmp_path):  # B8
    d = _mk_project(tmp_path, {"main.gd": "extends Node\n"})
    out = g.brief(d, budget=0)
    assert "extends Node" not in out
    try:
        g.brief("/tmp", None)
        assert False, "brief without anchor must fail"
    except SystemExit:
        pass


def test_brief_resolves_script_and_instance(tmp_path):  # B5
    tscn = ('[gd_scene format=3]\n\n'
            '[ext_resource type="Script" path="res://player.gd" id="1_ab"]\n'
            '[ext_resource type="PackedScene" path="res://enemy.tscn" id="2_cd"]\n\n'
            '[node name="Player" type="CharacterBody2D"]\nscript = ExtResource("1_ab")\n\n'
            '[node name="Enemy" parent="." instance=ExtResource("2_cd")]\n')
    d = _mk_project(tmp_path, {"main.tscn": tscn})
    out = g.brief(d, budget=None)
    assert "script=res://player.gd" in out
    assert "instance=res://enemy.tscn" in out
    assert "raw project" in out  # B9 before/after counts


def test_mcp_dedup(tmp_path):  # S7
    d = _mk_project(tmp_path, {".mcp.json": '{"mcpServers": {"godot": {}}}',
                               ".codex/config.toml": "[mcp_servers.godot]\n"})
    m = g.mcp_overhead(d)
    assert m["servers"] == ["godot"]


# ---- regression tests for the 2026-12-15 dual-review blocker fixes ----

def test_empty_project_no_crash(tmp_path):
    (tmp_path / "project.godot").write_text("")
    r = g.profile(str(tmp_path))
    assert r["total_tokens"] == 0 and r["exit_code"] == 0
    assert g.brief(str(tmp_path), None)  # header still produced


def test_unterminated_string_warns(tmp_path):
    d = _mk_project(tmp_path, {"bad.tscn": '[gd_scene format=3]\n\n[node name="N" type="Node"]\nprop = "unterminated\n'})
    r = g.profile(d)
    assert any("unterminated string" in w and "line" in w for w in r["warnings"])
    assert r["exit_code"] == 1


def test_unclosed_section_header_warns(tmp_path):
    d = _mk_project(tmp_path, {"bad.tscn": '[gd_scene format=3]\n\n[node name="N"\n'})
    r = g.profile(d)
    assert any("malformed section header" in w for w in r["warnings"])
    assert r["exit_code"] == 1


def test_dangling_extref_warns(tmp_path):
    d = _mk_project(tmp_path, {"bad.tscn": '[gd_scene format=3]\n\n[node name="N" type="Node"]\nscript = ExtResource("9_zz")\n'})
    r = g.profile(d)
    assert any("dangling ExtResource" in w for w in r["warnings"])


def test_binary_garbage_tscn_warns(tmp_path):
    d = _mk_project(tmp_path, {"bad.tscn": "\x00\x01\x02 binary junk"})
    r = g.profile(d)
    assert any("binary content" in w for w in r["warnings"])
    assert r["exit_code"] == 1


def test_export_override_kept_in_brief(tmp_path):
    gd = "extends Node\n\n@export var speed: float = 14.0\n"
    tscn = ('[gd_scene format=3]\n\n[ext_resource type="Script" path="res://p.gd" id="1_a"]\n\n'
            '[node name="P" type="Node"]\nscript = ExtResource("1_a")\nspeed = 99\n')
    d = _mk_project(tmp_path, {"p.gd": gd, "main.tscn": tscn})
    out = g.brief(d, None)
    assert "override:speed=99" in out


def test_noise_categories_exclusive():
    r = g.profile(FIXTURE)
    scene_tokens = r["tokens_by_type"].get("tscn", 0) + r["tokens_by_type"].get("tres", 0)
    assert sum(r["noise"].values()) <= scene_tokens  # no double counting


def test_tres_brief_not_blank(tmp_path):
    tres = ('[gd_resource type="TileSet" format=3]\n\n'
            '[ext_resource type="Texture2D" path="res://tiles.png" id="1_a"]\n\n'
            '[resource]\ntile_size = Vector2i(16, 16)\n'
            'sources/0 = SubResource("TileSetAtlasSource_x")\n0:0/0 = 0\n')
    d = _mk_project(tmp_path, {"tileset.tres": tres})
    out = g.brief(d, None)
    assert "TileSet" in out and "tile_size" in out


def test_ignore_never_project_godot_or_gd(tmp_path):
    big = "extends Node\n" + "# pad\n" * 3000
    d = _mk_project(tmp_path, {"big.gd": big, "big.tscn": '[gd_scene format=3]\n\n[node name="N" type="Node"]\n' + "x = 1\n" * 3000})
    out = g.ignore_list(d)
    hard = out.split("## .cursorignore")[1]
    assert "project.godot" not in hard
    assert "big.gd" not in hard
    assert "big.tscn" in hard


def test_project_godot_fields_and_uid_resolution(tmp_path):
    (tmp_path / "project.godot").write_text(
        '[application]\nrun/main_scene="uid://abc123"\n\n[autoload]\n'
        'Game="*res://game.gd"\n\n[layer_names]\n2d_physics/layer_1="world"\n'
        '2d_physics/layer_2="player"\n\n[global_group]\nenemies=""\n')
    (tmp_path / "main.tscn.uid").write_text("uid://abc123\n")
    (tmp_path / "main.tscn").write_text('[gd_scene format=3]\n\n[node name="M" type="Node2D"]\ncollision_mask = 3\n')
    out = g.brief(str(tmp_path), None)
    assert "main_scene=res://main.tscn" in out
    assert "Game=*res://game.gd" in out
    assert "world" in out and "enemies" in out
    assert "layers 1:world,2:player" in out


def test_budget_strict_and_core_kept(tmp_path):
    files = {"main.tscn": '[gd_scene format=3]\n\n[node name="M" type="Node"]\n'}
    for i in range(8):
        files[f"f{i}.gd"] = "extends Node\n" + "".join(
            f"func f{j}() -> void:\n\tpass\n" for j in range(20))
    d = _mk_project(tmp_path, files)
    out = g.brief(d, budget=300)
    assert g.count_tokens(out) <= 300
    assert "main.tscn" in out


def test_keep_prop_configurable(tmp_path):
    tscn = '[gd_scene format=3]\n\n[node name="N" type="Node"]\ncustom_thing = 42\n'
    d = _mk_project(tmp_path, {"main.tscn": tscn})
    assert "custom_thing=42" not in g.brief(d, None)
    assert "custom_thing=42" in g.brief(d, None, keep_props={"custom_thing"})


def test_known_string_token_count():
    # Guards pat_str/vocab drift: cl100k_base encodes this deterministically.
    assert g.count_tokens("hello godot") == 3


def test_budget_keeps_big_main_scene(tmp_path):
    nodes = "".join(f'\n[node name="N{i}" type="Node" parent="."]\n' for i in range(200))
    d = _mk_project(tmp_path, {"main.tscn": '[gd_scene format=3]\n\n[node name="M" type="Node"]\n' + nodes})
    out = g.brief(d, budget=200)
    assert g.count_tokens(out) <= 200
    assert "## main.tscn" in out  # L0 core truncated, never dropped
    assert "## project.godot" in out


def test_header_count_equals_full_output():
    out = g.brief(FIXTURE, None)
    import re
    claimed = int(re.search(r"brief ([\d,]+) tokens", out).group(1).replace(",", ""))
    assert claimed == g.count_tokens(out)


def test_dangling_ref_has_line_number(tmp_path):
    d = _mk_project(tmp_path, {"bad.tscn": '[gd_scene format=3]\n\n[node name="N" type="Node"]\nscript = ExtResource("9_zz")\n'})
    r = g.profile(d)
    assert any("dangling" in w and "line" in w for w in r["warnings"])


def test_uid_not_double_counted(tmp_path):
    tscn = '[gd_scene format=3]\n\n[node name="N" type="Node"]\ncustom = "uid://xyz789"\n'
    d = _mk_project(tmp_path, {"main.tscn": tscn})
    r = g.profile(d)
    val_tok = g.count_tokens('"uid://xyz789"')
    assert r["noise"]["uid"] + r["noise"]["other_props"] == val_tok


def test_animation_library_names(tmp_path):
    tres = ('[gd_resource type="AnimationLibrary" format=3]\n\n'
            '[sub_resource type="Animation" id="Animation_a"]\nresource_name = "run"\nlength = 0.8\n\n'
            '[resource]\n_data = {"run": SubResource("Animation_a")}\n')
    d = _mk_project(tmp_path, {"lib.tres": tres})
    out = g.brief(d, None)
    assert "run" in out and "0.8" in out


def test_brief_report_warnings(tmp_path):
    d = _mk_project(tmp_path, {"bad.tscn": '[gd_scene format=3]\n\n[node name="N" type="Node"]\nprop = "unterminated\n'})
    _, warns = g.brief_report(d, None)
    assert warns


def test_budget50_keeps_core_headers():
    out = g.brief(FIXTURE, budget=50)
    assert g.count_tokens(out) <= 50
    assert "## project.godot" in out
    assert "## main.tscn" in out


def test_tscn_embedded_shadermaterial_annotated(tmp_path):
    tscn = ('[gd_scene format=3]\n\n'
            '[sub_resource type="Shader" id="Shader_x"]\ncode = "shader_type canvas_item; void fragment() {}"\n\n'
            '[sub_resource type="ShaderMaterial" id="ShaderMaterial_y"]\nshader = SubResource("Shader_x")\n\n'
            '[node name="N" type="Node2D"]\nmaterial = SubResource("ShaderMaterial_y")\n')
    d = _mk_project(tmp_path, {"main.tscn": tscn})
    out = g.brief(d, None)
    assert "ShaderMaterial" in out and "embedded shader" in out


def test_dangling_ref_line_is_property_line(tmp_path):
    tscn = '[gd_scene format=3]\n\n[node name="N" type="Node"]\nvisible = true\nscript = ExtResource("9_zz")\n'
    d = _mk_project(tmp_path, {"bad.tscn": tscn})
    r = g.profile(d)
    assert any("line 5:" in w and "dangling" in w for w in r["warnings"])


def test_gd_static_func_and_multiline_enum():
    text = ("extends Node\n\nstatic func make() -> void:\n\tpass\n\n"
            "enum State {\n\tIDLE,\n\tRUN,\n}\n")
    sigs = g.analyze_gd(text)["signatures"]
    assert any("static func make" in s for s in sigs)
    assert any("IDLE" in s and "RUN" in s for s in sigs)
