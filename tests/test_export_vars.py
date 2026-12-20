import os
import sys
import time
import types
import pytest

node_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
adaptive_prompts_dir = os.path.abspath(os.path.join(node_root, "..", "comfyui-adaptiveprompts"))

sys.modules["py"] = types.ModuleType("py")
sys.modules["py"].__path__ = [
    os.path.join(node_root, "py"),
    os.path.join(adaptive_prompts_dir, "py"),
]

from py.prompt_stack_loader import PromptStackLoader


def _setup_mock_root(tmp_path, monkeypatch):
    monkeypatch.setattr(
        sys.modules["py.prompt_stack_loader"],
        "__file__",
        str(tmp_path / "py" / "loader.py"),
    )
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    return prompts_dir


# =============================================================================
# 1. Core Semantics & Multi-Node Chaining
# =============================================================================


def test_export_basic_chaining_across_three_nodes(tmp_path, monkeypatch):
    """
    Verifies `export:name=value` flows from Node 1 -> Node 2 -> Node 3 via `context`,
    works with `${var}`, `$var`, `${var:-default}`, `random:`, and `import:`,
    and behaves identically under both `override_context=False` and `override_context=True`.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "base.txt").write_text("base_text", encoding="utf-8")
    (prompts_dir / "outfit_a.txt").write_text("outfit_a_text", encoding="utf-8")
    (prompts_dir / "outfit_b.txt").write_text("outfit_b_text", encoding="utf-8")
    (prompts_dir / "pose.txt").write_text("pose_text", encoding="utf-8")

    (prompts_dir / "node1.stack.txt").write_text(
        "export:outfit=outfit_a.txt\n"
        "export:outfit_pool=random:{outfit_a, outfit_b}.txt\n"
        "base.txt\n",
        encoding="utf-8",
    )
    (prompts_dir / "node2.stack.txt").write_text(
        "${outfit}\n"
        "export:extra=pose.txt\n",
        encoding="utf-8",
    )
    (prompts_dir / "node3.stack.txt").write_text(
        "$outfit\n"
        "${outfit_pool}\n"
        "${extra}\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()
    for override in (False, True):
        p1, ctx1, _ = loader.process(42, str(prompts_dir), "node1.stack.txt", "", override_context=override)
        assert p1 == "base_text"
        assert ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {
            "outfit": "outfit_a.txt",
            "outfit_pool": "random:{outfit_a, outfit_b}.txt",
        }

        p2, ctx2, _ = loader.process(42, str(prompts_dir), "node2.stack.txt", "", override_context=override, context=ctx1)
        assert p2 == "outfit_a_text"
        assert ctx2[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]["outfit"] == "outfit_a.txt"
        assert ctx2[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]["extra"] == "pose.txt"

        p3, ctx3, _ = loader.process(42, str(prompts_dir), "node3.stack.txt", "", override_context=override, context=ctx2)
        parts = [s.strip() for s in p3.split(",")]
        assert parts[0] == "outfit_a_text"
        assert parts[1] in ("outfit_a_text", "outfit_b_text")
        assert parts[2] == "pose_text"
        assert ctx3[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]["extra"] == "pose.txt"


def test_export_promotion_form_and_rhs_expansion(tmp_path, monkeypatch, capsys):
    """
    Verifies both `export:name` (promoting an existing `set:` variable) and
    `export:name=value` expanding prior `set:`/`export:` variables and literal `$$`.
    Promoting an undefined variable warns and skips cleanly.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "hero_coat.txt").write_text("coat_prompt", encoding="utf-8")
    (prompts_dir / "cost_$5.txt").write_text("five_bucks", encoding="utf-8")

    (prompts_dir / "n1.stack.txt").write_text(
        "set:prefix=hero\n"
        "export:prefix\n"
        "export:garment=${prefix}_coat.txt\n"
        "export:price=cost_$$5.txt\n"
        "export:nonexistent_var\n",
        encoding="utf-8",
    )
    (prompts_dir / "n2.stack.txt").write_text(
        "${garment}\n"
        "${price}\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "n1.stack.txt", "", override_context=True)
    out = capsys.readouterr().out
    assert "Cannot export undefined stack variable 'nonexistent_var'" in out
    assert ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {
        "prefix": "hero",
        "garment": "hero_coat.txt",
        "price": "cost_$5.txt",
    }

    p2, _, _ = loader.process(0, str(prompts_dir), "n2.stack.txt", "", override_context=True, context=ctx1)
    assert p2 == "coat_prompt, five_bucks"


def test_export_empty_value_clears_inherited_default(tmp_path, monkeypatch):
    """
    Verifies `export:var=` clears an inherited export so `${var:-fallback}` falls
    back to `fallback` and `${var:-}` omits the line cleanly in downstream nodes.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "custom.txt").write_text("custom_val", encoding="utf-8")
    (prompts_dir / "fallback.txt").write_text("fallback_val", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "", "export:slot=custom.txt\n", override_context=True)
    p2a, _, _ = loader.process(0, str(prompts_dir), "", "${slot:-fallback.txt}\n", override_context=True, context=ctx1)
    assert p2a == "custom_val"

    _, ctx2, _ = loader.process(0, str(prompts_dir), "", "export:slot=\n", override_context=True, context=ctx1)
    assert ctx2[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]["slot"] == ""

    p3, _, _ = loader.process(
        0, str(prompts_dir), "", "${slot:-fallback.txt}\n${slot:-}\n", override_context=True, context=ctx2
    )
    assert p3 == "fallback_val"


def test_no_exports_keeps_context_clean_and_backwards_compatible(tmp_path, monkeypatch):
    """
    Stacks that only use `set:` (no `export:`) must not add the reserved
    `__ps_exported_vars__` key to `context`.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "a.txt").write_text("{ hello }^greeting", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx, _ = loader.process(0, str(prompts_dir), "", "set:x=a.txt\n${x}\n", override_context=True)
    assert PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY not in ctx
    assert "greeting" in ctx


# =============================================================================
# 2. Formal Scoping Rules (`set:` vs `export:`, Imports, Siblings, Fan-out)
# =============================================================================


def test_scoping_set_never_leaks_and_shadows_without_mutating_exports(tmp_path, monkeypatch):
    """
    Formal scoping invariants:
    1. `set:` in Node 1 never appears in Node 2.
    2. Local `set:` in Node 2 shadows an inherited `export:` inside Node 2,
       without mutating the exported value passed on to Node 3.
    3. Local `set:` after `export:` in the same file shadows locally below it
       without overwriting the exported snapshot.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    for name in ("from_n1", "local_n1", "shadow_n2"):
        (prompts_dir / f"{name}.txt").write_text(name, encoding="utf-8")

    (prompts_dir / "n1.stack.txt").write_text(
        "set:secret=local_n1.txt\n"
        "export:shared=from_n1.txt\n"
        "set:shared=local_n1.txt\n"
        "${shared}\n",
        encoding="utf-8",
    )
    (prompts_dir / "n2.stack.txt").write_text(
        "${secret:-}\n"
        "set:shared=shadow_n2.txt\n"
        "${shared}\n",
        encoding="utf-8",
    )
    (prompts_dir / "n3.stack.txt").write_text("${shared}\n", encoding="utf-8")

    loader = PromptStackLoader()
    p1, ctx1, _ = loader.process(0, str(prompts_dir), "n1.stack.txt", "", override_context=True)
    assert p1 == "local_n1"
    assert ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"shared": "from_n1.txt"}

    p2, ctx2, _ = loader.process(0, str(prompts_dir), "n2.stack.txt", "", override_context=True, context=ctx1)
    assert p2 == "shadow_n2"
    # Node 2 only used `set:`, so Node 3 still sees `from_n1.txt`!
    assert ctx2[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"shared": "from_n1.txt"}

    p3, _, _ = loader.process(0, str(prompts_dir), "n3.stack.txt", "", override_context=True, context=ctx2)
    assert p3 == "from_n1"


def test_export_inside_imported_preset_and_parent_override(tmp_path, monkeypatch):
    """
    Real-world preset pattern:
    - An imported preset sets `export:outfit=${outfit:-default_coat.txt}`.
    - When the base stack leaves `outfit` unset, the preset exports `default_coat.txt` to Node 2.
    - When the base stack overrides `set:outfit=custom_coat.txt` (or `export:`) above the import,
      the preset respects it and exports `custom_coat.txt` to Node 2.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "default_coat.txt").write_text("default_coat", encoding="utf-8")
    (prompts_dir / "custom_coat.txt").write_text("custom_coat", encoding="utf-8")

    (prompts_dir / "preset.stack.txt").write_text(
        "export:outfit=${outfit:-default_coat.txt}\n",
        encoding="utf-8",
    )
    (prompts_dir / "base_default.stack.txt").write_text("import:preset.stack.txt\n", encoding="utf-8")
    (prompts_dir / "base_custom.stack.txt").write_text(
        "set:outfit=custom_coat.txt\n"
        "import:preset.stack.txt\n",
        encoding="utf-8",
    )
    (prompts_dir / "storyboard.stack.txt").write_text("${outfit}\n", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx_def, _ = loader.process(0, str(prompts_dir), "base_default.stack.txt", "", override_context=True)
    p_def, _, _ = loader.process(0, str(prompts_dir), "storyboard.stack.txt", "", override_context=True, context=ctx_def)
    assert p_def == "default_coat"

    _, ctx_cus, _ = loader.process(0, str(prompts_dir), "base_custom.stack.txt", "", override_context=True)
    p_cus, _, _ = loader.process(0, str(prompts_dir), "storyboard.stack.txt", "", override_context=True, context=ctx_cus)
    assert p_cus == "custom_coat"


def test_export_sibling_isolation_and_execution_order(tmp_path, monkeypatch):
    """
    Intra-node lexical scoping:
    - `export:` inside `child_a` does NOT leak sideways into sibling `child_b`'s local scope.
    - Sequential exports across `child_a` and `child_b` resolve in written order for Node 2
      (later `export:` wins).
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    for name in ("from_a", "from_b", "fallback"):
        (prompts_dir / f"{name}.txt").write_text(name, encoding="utf-8")

    (prompts_dir / "child_a.stack.txt").write_text(
        "export:only_a=from_a.txt\n"
        "export:shared=from_a.txt\n",
        encoding="utf-8",
    )
    (prompts_dir / "child_b.stack.txt").write_text(
        "${only_a:-fallback.txt}\n"
        "export:shared=from_b.txt\n",
        encoding="utf-8",
    )
    (prompts_dir / "root.stack.txt").write_text(
        "import:child_a.stack.txt\n"
        "import:child_b.stack.txt\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()
    p1, ctx1, _ = loader.process(0, str(prompts_dir), "root.stack.txt", "", override_context=True)
    # child_b must NOT have seen child_a's `only_a` locally
    assert p1 == "fallback"
    # Node 2 sees both `only_a` and the later `shared=from_b.txt`
    assert ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {
        "only_a": "from_a.txt",
        "shared": "from_b.txt",
    }


def test_export_stack_file_to_inline_stack_and_set_isolation(tmp_path, monkeypatch):
    """
    Within a single node:
    - `set:` in `stack_file` does NOT leak into `inline_stack`.
    - `export:` in `stack_file` IS visible to `inline_stack`, and `inline_stack` can override it.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    for name in ("from_set", "from_exp", "from_inline", "missing"):
        (prompts_dir / f"{name}.txt").write_text(name, encoding="utf-8")

    (prompts_dir / "base.stack.txt").write_text(
        "set:local_only=from_set.txt\n"
        "export:exported_var=from_exp.txt\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()
    p, ctx, _ = loader.process(
        0,
        str(prompts_dir),
        "base.stack.txt",
        "${local_only:-missing.txt}\n"
        "${exported_var}\n"
        "export:exported_var=from_inline.txt\n",
        override_context=True,
    )
    assert p == "missing, from_exp"
    assert ctx[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"exported_var": "from_inline.txt"}


def test_export_parallel_fanout_does_not_mutate_upstream_context(tmp_path, monkeypatch):
    """
    Fanning one Node 1 `context` into multiple sibling Node 2 runs must be pure:
    Node 2A re-exporting or adding variables must never mutate Node 1's `context`.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    for name in ("v1", "v2a", "v2b"):
        (prompts_dir / f"{name}.txt").write_text(name, encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "", "export:k=v1.txt\n", override_context=True)
    ctx1_snapshot = dict(ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY])

    _, ctx2a, _ = loader.process(
        0, str(prompts_dir), "", "export:k=v2a.txt\nexport:extra=v2a.txt\n", override_context=True, context=ctx1
    )
    assert ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == ctx1_snapshot
    assert ctx2a[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"k": "v2a.txt", "extra": "v2a.txt"}

    p2b, ctx2b, _ = loader.process(
        0, str(prompts_dir), "", "${k}\n${extra:-v2b.txt}\n", override_context=True, context=ctx1
    )
    assert p2b == "v1, v2b"
    assert ctx2b[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"k": "v1.txt"}


# =============================================================================
# 3. Interaction with `remove:` and `replace:` Modifiers
# =============================================================================


def test_export_cancelled_by_remove_import_and_swapped_by_replace_import(tmp_path, monkeypatch):
    """
    If an imported stack block is removed (`remove:import:`) or replaced
    (`replace:import:a|import:b`), its `export:` side-effects must be cancelled
    or replaced accordingly (both inside a stack file and from `inline_stack`).
    Lazy non-matching `replace:missing.txt|import:alt.stack.txt` must NOT leak exports.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    for name in ("a", "b", "c", "d"):
        (prompts_dir / f"{name}.txt").write_text(name, encoding="utf-8")

    (prompts_dir / "imp_a.stack.txt").write_text("export:from_a=a.txt\na.txt\n", encoding="utf-8")
    (prompts_dir / "imp_b.stack.txt").write_text("export:from_b=b.txt\nb.txt\n", encoding="utf-8")
    (prompts_dir / "imp_c.stack.txt").write_text("export:from_c=c.txt\nc.txt\n", encoding="utf-8")
    (prompts_dir / "imp_unused.stack.txt").write_text("export:from_unused=d.txt\nd.txt\n", encoding="utf-8")

    # 1. remove:import: inside stack file cancels imp_a's export; replace:import: swaps imp_b -> imp_c
    (prompts_dir / "root.stack.txt").write_text(
        "import:imp_a.stack.txt\n"
        "import:imp_b.stack.txt\n"
        "remove:import:imp_a.stack.txt\n"
        "replace:import:imp_b.stack.txt|import:imp_c.stack.txt\n"
        "replace:does_not_exist.txt|import:imp_unused.stack.txt\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()
    p, ctx, _ = loader.process(0, str(prompts_dir), "root.stack.txt", "", override_context=True)
    assert p == "c"
    assert ctx[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"from_c": "c.txt"}

    # 2. inline_stack removing an import from stack_file also cancels its export
    (prompts_dir / "root2.stack.txt").write_text("import:imp_a.stack.txt\n", encoding="utf-8")
    p2, ctx2, _ = loader.process(
        0, str(prompts_dir), "root2.stack.txt", "remove:import:imp_a.stack.txt\n", override_context=True
    )
    assert p2 == ""
    assert PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY not in ctx2


def test_export_used_inside_node2_modifiers(tmp_path, monkeypatch):
    """Inherited exports work inside `remove:${old}` and `replace:${old}|${new}` in Node 2."""
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    for name in ("keep", "drop", "old", "new"):
        (prompts_dir / f"{name}.txt").write_text(name, encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(
        0, str(prompts_dir), "", "export:rm=drop.txt\nexport:old=old.txt\nexport:new=new.txt\n", override_context=True
    )
    p2, _, _ = loader.process(
        0,
        str(prompts_dir),
        "",
        "keep.txt\ndrop.txt\nold.txt\nremove:${rm}\nreplace:${old}|${new}\n",
        override_context=True,
        context=ctx1,
    )
    assert p2 == "keep, new"


# =============================================================================
# 4. Security & Cross-Platform Safety Tests
# =============================================================================


@pytest.mark.parametrize(
    "evil_path",
    [
        "../../secret.txt",
        "../outside.txt",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "C:/Windows/win.ini",
        "C:relative.txt",
        "\\\\server\\share\\secret.txt",
        "//server/share/secret.txt",
        "\\\\.\\NUL",
        "//?/C:/secret.txt",
        "ok.txt:$DATA",
        "CON.txt",
        "NUL",
        "COM1.txt",
        "LPT1.txt",
        "sub/AUX.txt",
        "import:../../outside.stack.txt",
        "random:../../outside_dir",
        "random:sub/{../secret.txt}",
    ],
)
def test_export_security_blocks_traversal_and_cross_platform_unsafe_paths(tmp_path, monkeypatch, evil_path):
    """
    Exporting any path traversal, absolute, UNC, device namespace, drive-relative,
    NTFS ADS, or Windows reserved device path in Node 1 must be strictly blocked
    when substituted in Node 2 across all platforms.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "sub").mkdir()
    (prompts_dir / "ok.txt").write_text("ok_content", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
    (tmp_path / "outside.stack.txt").write_text("ok.txt\n", encoding="utf-8")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "leak.txt").write_text("LEAKED", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "", f"export:target={evil_path}\n", override_context=True)
    p2, _, _ = loader.process(0, str(prompts_dir), "", "${target}\n", override_context=True, context=ctx1)
    assert p2 == ""
    assert "TOP_SECRET" not in p2
    assert "LEAKED" not in p2


def test_export_security_blocks_symlink_escape(tmp_path, monkeypatch):
    """Symlink escaping `base_dir` referenced through an exported variable is blocked."""
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("SYMLINK_SECRET", encoding="utf-8")
    link = prompts_dir / "escape_link.txt"
    try:
        os.symlink(str(outside), str(link))
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "", "export:p=escape_link.txt\n", override_context=True)
    p2, _, _ = loader.process(0, str(prompts_dir), "", "${p}\n", override_context=True, context=ctx1)
    assert p2 == ""


def test_export_cross_platform_backslash_normalization(tmp_path, monkeypatch):
    """
    Windows-style backslashes in exported paths (`sub\\a.txt`, `random:sub\\{a, b}.txt`)
    normalize cleanly to forward slashes across platforms.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    sub = prompts_dir / "sub"
    sub.mkdir()
    (sub / "a.txt").write_text("alpha", encoding="utf-8")
    (sub / "b.txt").write_text("beta", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(
        0,
        str(prompts_dir),
        "",
        "export:f=sub\\a.txt\n"
        "export:r=random:sub\\{a, b}.txt\n",
        override_context=True,
    )
    p2, _, _ = loader.process(0, str(prompts_dir), "", "${f}\n${r}\n", override_context=True, context=ctx1)
    parts = [s.strip() for s in p2.split(",")]
    assert parts[0] == "alpha"
    assert parts[1] in ("alpha", "beta")


@pytest.mark.parametrize(
    "injected",
    [
        "set:pwn=a.txt",
        "export:pwn=a.txt",
        "remove:a.txt",
        "replace:a.txt|b.txt",
        "__ps_export__:pwn=a.txt",
        "__ps_begin_import__:import:a.txt",
        "__ps_end_import__:import:a.txt",
        "# commented_out",
    ],
)
def test_export_security_blocks_command_and_marker_injection(tmp_path, monkeypatch, injected):
    """
    Exported values must NEVER be able to hijack a plain line in Node 2 into a
    `set:`, `export:`, `remove:`, `replace:`, or internal marker directive.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "a.txt").write_text("alpha", encoding="utf-8")
    (prompts_dir / "b.txt").write_text("beta", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "", f"export:payload={injected}\n", override_context=True)
    p2, ctx2, _ = loader.process(
        0, str(prompts_dir), "", "a.txt\n${payload}\n", override_context=True, context=ctx1
    )
    assert p2 == "alpha"
    assert "pwn" not in ctx2.get(PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY, {})


def test_export_security_blocks_raw_marker_spoofing_and_modifier_injection(tmp_path, monkeypatch):
    """
    Writing `__ps_export__:evil=1` directly in a stack file or trying to target/inject
    `export:` via `remove:`/`replace:` must be rejected.
    Delimiter `|` inside an exported value cannot split a modifier into extra operands.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "a.txt").write_text("alpha", encoding="utf-8")
    (prompts_dir / "b.txt").write_text("beta", encoding="utf-8")

    loader = PromptStackLoader()
    p1, ctx1, _ = loader.process(
        0,
        str(prompts_dir),
        "",
        "__ps_export__:spoofed=a.txt\n"
        "a.txt\n"
        "replace:a.txt|export:evil=b.txt\n"
        "remove:export:evil=b.txt\n",
        override_context=True,
    )
    assert p1 == "alpha"
    assert PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY not in ctx1

    # Delimiter injection: `export:v=a.txt|b.txt` inside `remove:${v}` must not turn into a replace
    _, ctx_pipe, _ = loader.process(0, str(prompts_dir), "", "export:v=a.txt|b.txt\n", override_context=True)
    p2, _, _ = loader.process(
        0, str(prompts_dir), "", "a.txt\nremove:${v}\n", override_context=True, context=ctx_pipe
    )
    assert p2 == "alpha"


def test_export_security_no_second_order_template_expansion(tmp_path, monkeypatch):
    """
    Single-pass non-recursive substitution: if Node 1 exports literal `$secret`
    (via `export:x=$$secret`), Node 2 having `set:secret=secret.txt` must NOT
    recursively expand `${x}` into `secret.txt`.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "secret.txt").write_text("SECRET_DATA", encoding="utf-8")

    loader = PromptStackLoader()
    _, ctx1, _ = loader.process(0, str(prompts_dir), "", "export:x=$$secret\n", override_context=True)
    assert ctx1[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]["x"] == "$secret"

    p2, _, _ = loader.process(
        0, str(prompts_dir), "", "set:secret=secret.txt\n${x}\n", override_context=True, context=ctx1
    )
    assert p2 == ""
    assert "SECRET_DATA" not in p2


def test_export_security_prompt_files_cannot_read_or_forge_exported_vars(tmp_path, monkeypatch):
    """
    Prompt `.txt` files evaluated by `evaluate_prompt_core` must NEVER be able to:
    1. Read `__ps_exported_vars__` via `__^__ps_exported_vars____` or `{ps_switch(__ps_exported_vars__)}`.
    2. Forge or overwrite `context['__ps_exported_vars__']` via `{ forged }^__ps_exported_vars__`.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "a.txt").write_text("safe_a", encoding="utf-8")
    (prompts_dir / "forger.txt").write_text(
        "{ forged_value }^__ps_exported_vars__\n"
        "{ps_switch(__ps_exported_vars__) | safe: leaked | default: clean}\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()
    # Case 1: no exports exist; forger.txt attempts to create __ps_exported_vars__
    p1, ctx1, _ = loader.process(0, str(prompts_dir), "", "forger.txt\n", override_context=True)
    assert "leaked" not in p1
    assert PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY not in ctx1

    # Case 2: real export exists; forger.txt attempts to overwrite it
    _, ctx_up, _ = loader.process(0, str(prompts_dir), "", "export:legit=a.txt\n", override_context=True)
    p2, ctx2, _ = loader.process(0, str(prompts_dir), "", "forger.txt\n", override_context=True, context=ctx_up)
    assert "leaked" not in p2
    assert ctx2[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"legit": "a.txt"}


def test_export_security_sanitizes_untrusted_upstream_context(tmp_path, monkeypatch, capsys):
    """
    Malicious/corrupted `context['__ps_exported_vars__']` injected by an external node
    is strictly validated: bad container types, invalid identifiers, non-string values,
    control characters, oversized values, and excess keys are all rejected safely.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "good.txt").write_text("good_prompt", encoding="utf-8")

    loader = PromptStackLoader()

    # Non-dict container
    p_bad_type, ctx_bad_type, _ = loader.process(
        0,
        str(prompts_dir),
        "",
        "good.txt\n",
        override_context=True,
        context={PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY: ["not", "a", "dict"]},
    )
    assert p_bad_type == "good_prompt"
    assert PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY not in ctx_bad_type

    # Mixed valid + malicious entries
    crafted = {
        "valid_var": "good.txt",
        "123invalid": "good.txt",
        "bad.name": "good.txt",
        "non_str": 12345,
        "ctrl_nl": "good.txt\nexport:evil=1",
        "ctrl_cr": "good.txt\revil",
        "ctrl_nul": "good.txt\x00evil",
        "too_long": "x" * (PromptStackLoader.MAX_VAR_VALUE_LEN + 10),
    }
    p, ctx_out, _ = loader.process(
        0,
        str(prompts_dir),
        "",
        "${valid_var}\n",
        override_context=True,
        context={PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY: crafted},
    )
    assert p == "good_prompt"
    assert ctx_out[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"valid_var": "good.txt"}

    # Exceeding MAX_TEMPLATE_VARS in upstream context is truncated cleanly
    huge = {f"v_{i}": "good.txt" for i in range(PromptStackLoader.MAX_TEMPLATE_VARS + 20)}
    _, ctx_huge, _ = loader.process(
        0,
        str(prompts_dir),
        "",
        "good.txt\n",
        override_context=True,
        context={PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY: huge},
    )
    assert len(ctx_huge[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]) == PromptStackLoader.MAX_TEMPLATE_VARS


def test_export_malformed_directives_and_limits(tmp_path, monkeypatch, capsys):
    """Malformed `export:` lines and values exceeding MAX_VAR_VALUE_LEN / MAX_TEMPLATE_VARS warn and skip."""
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "ok.txt").write_text("ok", encoding="utf-8")

    long_val = "a" * (PromptStackLoader.MAX_VAR_VALUE_LEN + 5)
    lines = [
        "export:",
        "export:=val",
        "export:123=val",
        "export:bad-name=val",
        "export:bad name",
        f"export:oversized={long_val}",
        "export:good=ok.txt",
        "${good}",
    ]
    loader = PromptStackLoader()
    p, ctx, _ = loader.process(0, str(prompts_dir), "", "\n".join(lines), override_context=True)
    assert p == "ok"
    assert ctx[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY] == {"good": "ok.txt"}
    out = capsys.readouterr().out
    assert "Invalid 'export:' directive" in out
    assert "character limit" in out

    # Exceeding MAX_TEMPLATE_VARS during export in a single node
    many_exports = "\n".join(f"export:k_{i}=v" for i in range(PromptStackLoader.MAX_TEMPLATE_VARS + 10))
    _, ctx_many, _ = loader.process(0, str(prompts_dir), "", many_exports, override_context=True)
    assert len(ctx_many[PromptStackLoader._EXPORTED_VARS_CONTEXT_KEY]) == PromptStackLoader.MAX_TEMPLATE_VARS


# =============================================================================
# 5. `IS_CHANGED` Cache Invalidation with `export:`
# =============================================================================


def test_export_is_changed_cache_invalidation(tmp_path, monkeypatch):
    """
    Verifies `IS_CHANGED` properly invalidates ComfyUI's cache when:
    1. An upstream `export:` value changes in `context`.
    2. A file referenced via an inherited `export:` is modified on disk.
    3. A node's own `export:` value changes.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    fa = prompts_dir / "a.txt"
    fb = prompts_dir / "b.txt"
    fa.write_text("alpha", encoding="utf-8")
    fb.write_text("beta", encoding="utf-8")

    loader = PromptStackLoader()

    # 1. Own export value changes -> hash changes
    h_own_a = loader.IS_CHANGED(str(prompts_dir), "", "export:x=a.txt", True, 0, None)
    h_own_b = loader.IS_CHANGED(str(prompts_dir), "", "export:x=b.txt", True, 0, None)
    assert h_own_a != h_own_b

    # 2. Upstream exported value changes -> Node 2 hash changes
    _, ctx_a, _ = loader.process(0, str(prompts_dir), "", "export:x=a.txt", override_context=True)
    _, ctx_b, _ = loader.process(0, str(prompts_dir), "", "export:x=b.txt", override_context=True)
    h2_a = loader.IS_CHANGED(str(prompts_dir), "", "${x}", True, 0, ctx_a)
    h2_b = loader.IS_CHANGED(str(prompts_dir), "", "${x}", True, 0, ctx_b)
    assert h2_a != h2_b

    # 3. File pointed to by upstream export changes mtime -> Node 2 hash changes
    future_mtime = os.path.getmtime(fa) + 10.0
    os.utime(fa, (future_mtime, future_mtime))
    h2_a_updated = loader.IS_CHANGED(str(prompts_dir), "", "${x}", True, 0, ctx_a)
    assert h2_a_updated != h2_a
