import os
import sys
import time
import types
import pytest

# Pytest installs a shim 'py.py' which breaks implicit namespace packages named 'py'.
# Mock the 'py' package to include both our extension's py/ and the mother project's py/.
node_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
adaptive_prompts_dir = os.path.abspath(os.path.join(node_root, "..", "comfyui-adaptiveprompts"))

sys.modules["py"] = types.ModuleType("py")
sys.modules["py"].__path__ = [
    os.path.join(node_root, "py"),
    os.path.join(adaptive_prompts_dir, "py"),
]

from py.prompt_stack_loader import PromptStackLoader, SeededRandom


def _setup_mock_root(tmp_path, monkeypatch):
    monkeypatch.setattr(
        sys.modules["py.prompt_stack_loader"],
        "__file__",
        str(tmp_path / "py" / "loader.py"),
    )
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    return prompts_dir


def test_random_selected_values_basic_and_deterministic(tmp_path, monkeypatch):
    """
    Verifies `random:some_folder/{a.txt, b.txt, sub_folder/c.txt}` picks strictly
    from the selected candidates, never touches unlisted files, is deterministic
    for a given seed, and works end-to-end through `process()` (prompt + LoRA + context).
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    folder = prompts_dir / "some_folder"
    sub = folder / "sub_folder"
    sub.mkdir(parents=True)

    (folder / "a.txt").write_text("{val_a}^picked <lora:lora_a:0.8>", encoding="utf-8")
    (folder / "b.txt").write_text("{val_b}^picked <lora:lora_b:0.7>", encoding="utf-8")
    (sub / "c.txt").write_text("{val_c}^picked <lora:lora_c:0.6>", encoding="utf-8")
    # Unlisted files in the same folder and subfolder must NEVER be selected
    (folder / "unlisted.txt").write_text("{unlisted}^picked", encoding="utf-8")
    (sub / "unlisted_sub.txt").write_text("{unlisted_sub}^picked", encoding="utf-8")

    loader = PromptStackLoader()
    inline = "random:some_folder/{a.txt, b.txt, sub_folder/c.txt}"

    seen_files = set()
    seen_prompts = set()
    for seed in range(60):
        raw = loader._resolve_paths(str(prompts_dir), "", inline)
        files = loader._build_final_file_list(raw, str(prompts_dir), SeededRandom(seed))
        assert len(files) == 1
        rel = os.path.relpath(files[0], str(prompts_dir)).replace("\\", "/")
        seen_files.add(rel)

        prompt, ctx, lora = loader.process(
            seed=seed,
            base_dir=str(prompts_dir),
            stack_file="",
            inline_stack=inline,
        )
        seen_prompts.add((prompt, lora))
        assert "picked" in ctx

    assert seen_files == {
        "some_folder/a.txt",
        "some_folder/b.txt",
        "some_folder/sub_folder/c.txt",
    }
    assert seen_prompts == {
        ("val_a", "<lora:lora_a:0.8>"),
        ("val_b", "<lora:lora_b:0.7>"),
        ("val_c", "<lora:lora_c:0.6>"),
    }

    # Determinism check: same seed -> exact same choice
    res1 = loader.process(seed=12345, base_dir=str(prompts_dir), stack_file="", inline_stack=inline)
    res2 = loader.process(seed=12345, base_dir=str(prompts_dir), stack_file="", inline_stack=inline)
    assert res1 == res2


def test_random_selected_values_variants_suffix_root_hidden_dirs_and_missing(tmp_path, monkeypatch, capsys):
    """
    Verifies extended forms of brace selection:
    1. Root-level `random:{a.txt, b.txt, sub/c.txt}` (no prefix folder).
    2. Prefix/suffix shorthand (`pose_{1, 2}.txt`, `{a, b}.txt`, `chars/{hero, mage}/outfit.txt`).
    3. Single-item list (`random:dir/{a.txt}`).
    4. Trailing commas / extra spaces do NOT accidentally add the parent directory.
    5. Explicitly listed hidden `_override.txt` is allowed.
    6. Directory candidates inside `{...}` pick non-hidden `.txt` files and skip empty dirs.
    7. Missing candidates warn and skip while valid candidates still succeed.
    8. Windows backslashes normalize cleanly.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)

    (prompts_dir / "root_a.txt").write_text("root_a", encoding="utf-8")
    (prompts_dir / "root_b.txt").write_text("root_b", encoding="utf-8")

    folder = prompts_dir / "some_folder"
    sub = folder / "sub_folder"
    empty_dir = folder / "empty_dir"
    dir_choice = folder / "dir_choice"
    sub.mkdir(parents=True)
    empty_dir.mkdir()
    dir_choice.mkdir()

    (folder / "pose_1.txt").write_text("pose_1", encoding="utf-8")
    (folder / "pose_2.txt").write_text("pose_2", encoding="utf-8")
    (folder / "other.txt").write_text("other", encoding="utf-8")
    (folder / "_override.txt").write_text("override", encoding="utf-8")
    (sub / "c.txt").write_text("c", encoding="utf-8")
    (dir_choice / "d1.txt").write_text("d1", encoding="utf-8")
    (dir_choice / "_hidden_in_dir.txt").write_text("hidden", encoding="utf-8")
    (empty_dir / "_only_hidden.txt").write_text("only_hidden", encoding="utf-8")

    for ch in ("hero", "mage"):
        cdir = prompts_dir / "chars" / ch
        cdir.mkdir(parents=True)
        (cdir / "outfit.txt").write_text(f"{ch}_outfit", encoding="utf-8")

    loader = PromptStackLoader()

    # 1. Root-level without folder prefix
    root_seen = {
        os.path.basename(loader._build_final_file_list(["random:{root_a.txt, root_b.txt}"], str(prompts_dir), SeededRandom(s))[0])
        for s in range(30)
    }
    assert root_seen == {"root_a.txt", "root_b.txt"}

    # 2. Prefix + suffix shorthand & mid-path braces
    pose_seen = {
        os.path.basename(loader._build_final_file_list(["random:some_folder/pose_{1, 2}.txt"], str(prompts_dir), SeededRandom(s))[0])
        for s in range(30)
    }
    assert pose_seen == {"pose_1.txt", "pose_2.txt"}

    char_seen = {
        os.path.relpath(
            loader._build_final_file_list(["random:chars/{hero, mage}/outfit.txt"], str(prompts_dir), SeededRandom(s))[0],
            str(prompts_dir),
        ).replace("\\", "/")
        for s in range(30)
    }
    assert char_seen == {"chars/hero/outfit.txt", "chars/mage/outfit.txt"}

    # 3. Single-item brace selection
    single = loader._build_final_file_list(["random:some_folder/{pose_1.txt}"], str(prompts_dir), SeededRandom(0))
    assert [os.path.basename(f) for f in single] == ["pose_1.txt"]

    # 4. Trailing comma must NOT expand to parent directory `some_folder/` (would pick `other.txt`)
    trailing_seen = {
        os.path.basename(loader._build_final_file_list(["random:some_folder/{ pose_1.txt , }"], str(prompts_dir), SeededRandom(s))[0])
        for s in range(20)
    }
    assert trailing_seen == {"pose_1.txt"}

    # 5. Explicitly listed hidden file `_override.txt` is allowed
    hidden_seen = {
        os.path.basename(loader._build_final_file_list(["random:some_folder/{pose_1.txt, _override.txt}"], str(prompts_dir), SeededRandom(s))[0])
        for s in range(30)
    }
    assert hidden_seen == {"pose_1.txt", "_override.txt"}

    # 6. Directory candidate inside `{...}` (picks non-hidden .txt inside dir, skips empty_dir)
    dir_seen = {
        os.path.basename(
            loader._build_final_file_list(
                ["random:some_folder/{pose_1.txt, dir_choice, empty_dir}"],
                str(prompts_dir),
                SeededRandom(s),
            )[0]
        )
        for s in range(40)
    }
    assert dir_seen == {"pose_1.txt", "d1.txt"}
    assert "contains no valid .txt files" in capsys.readouterr().out

    # 7. Missing candidate warns and skips; all-missing yields empty list
    partial = loader._build_final_file_list(
        ["random:some_folder/{pose_1.txt, does_not_exist.txt}"],
        str(prompts_dir),
        SeededRandom(0),
    )
    assert [os.path.basename(f) for f in partial] == ["pose_1.txt"]
    assert "not a valid file or directory" in capsys.readouterr().out

    all_missing = loader._build_final_file_list(
        ["random:some_folder/{missing1.txt, missing2.txt}"],
        str(prompts_dir),
        SeededRandom(0),
    )
    assert all_missing == []

    # 8. Windows backslash paths normalize cleanly
    win_seen = {
        os.path.relpath(
            loader._build_final_file_list([r"random:some_folder\{pose_1.txt, sub_folder\c.txt}"], str(prompts_dir), SeededRandom(s))[0],
            str(prompts_dir),
        ).replace("\\", "/")
        for s in range(30)
    }
    assert win_seen == {"some_folder/pose_1.txt", "some_folder/sub_folder/c.txt"}


def test_random_selected_values_variable_substitution_no_conflict(tmp_path, monkeypatch, capsys):
    """
    Verifies zero conflict and seamless composition with `set:`, `$var`, `${var}`,
    `${var:-default}` (including defaults containing `random:.../{...}`), and `$$`.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    folder = prompts_dir / "some_folder"
    sub = folder / "sub_folder"
    sub.mkdir(parents=True)

    (folder / "a.txt").write_text("{x|y} literal $folder text", encoding="utf-8")
    (folder / "b.txt").write_text("from_b", encoding="utf-8")
    (sub / "c.txt").write_text("from_c", encoding="utf-8")
    (folder / "override.txt").write_text("from_override", encoding="utf-8")
    (folder / "cost_$5.txt").write_text("from_dollar", encoding="utf-8")

    # Prototype using variables in prefix, inside braces, in defaults, and as default with braces!
    (prompts_dir / "proto.stack.txt").write_text(
        "random:${folder}/{${first}, ${second:-b.txt}, sub_folder/${third}.txt}\n"
        "${slot:-random:some_folder/{a.txt, b.txt}}\n"
        "random:some_folder/{${pool}}\n"
        "random:some_folder/{cost_$$5.txt}\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()

    # Case 1: `slot` is UNSET -> `${slot:-random:some_folder/{a.txt, b.txt}}` uses default cleanly
    inline_unset = "\n".join([
        "set:folder=some_folder",
        "set:first=a.txt",
        "set:third=c",
        "set:pool=a.txt, b.txt",
        "import:proto.stack.txt",
    ])
    raw1 = loader._resolve_paths(str(prompts_dir), "", inline_unset)
    assert "random:some_folder/{a.txt, b.txt, sub_folder/c.txt}" in raw1
    assert "random:some_folder/{a.txt, b.txt}" in raw1
    assert "random:some_folder/{cost_$5.txt}" in raw1

    files1 = loader._build_final_file_list(raw1, str(prompts_dir), SeededRandom(7))
    assert len(files1) == 4
    assert os.path.basename(files1[0]) in {"a.txt", "b.txt", "c.txt"}
    assert os.path.basename(files1[1]) in {"a.txt", "b.txt"}
    assert os.path.basename(files1[2]) in {"a.txt", "b.txt"}
    assert os.path.basename(files1[3]) == "cost_$5.txt"

    # Case 2: `slot` is EMPTY (`set:slot=`) -> still falls back to default `random:some_folder/{a.txt, b.txt}`
    inline_empty = "\n".join([
        "set:folder=some_folder",
        "set:first=a.txt",
        "set:third=c",
        "set:slot=",
        "set:pool=b.txt",
        "import:proto.stack.txt",
    ])
    raw2 = loader._resolve_paths(str(prompts_dir), "", inline_empty)
    files2 = loader._build_final_file_list(raw2, str(prompts_dir), SeededRandom(0))
    assert len(files2) == 4
    assert os.path.basename(files2[1]) in {"a.txt", "b.txt"}
    assert os.path.basename(files2[2]) == "b.txt"

    # Case 3: `slot` IS SET -> must consume entire `${slot:-random:some_folder/{a.txt, b.txt}}` with NO stray `}`!
    inline_set = "\n".join([
        "set:folder=some_folder",
        "set:first=a.txt",
        "set:third=c",
        "set:slot=some_folder/override.txt",
        "set:pool=a.txt",
        "import:proto.stack.txt",
    ])
    raw3 = loader._resolve_paths(str(prompts_dir), "", inline_set)
    assert "some_folder/override.txt" in raw3
    assert "some_folder/override.txt}" not in raw3
    files3 = loader._build_final_file_list(raw3, str(prompts_dir), SeededRandom(0))
    assert len(files3) == 4
    assert os.path.basename(files3[1]) == "override.txt"

    # Case 4: `set:` holds a `random:.../{...}` command directly and expands via `${action}`
    inline_var_cmd = "\n".join([
        "set:action=random:some_folder/{a.txt, b.txt}",
        "${action}",
    ])
    raw4 = loader._resolve_paths(str(prompts_dir), "", inline_var_cmd)
    files4 = loader._build_final_file_list(raw4, str(prompts_dir), SeededRandom(0))
    assert len(files4) == 1
    assert os.path.basename(files4[0]) in {"a.txt", "b.txt"}

    # Case 5: Unclosed brace inside `${slot:-...}` is rejected cleanly as invalid template syntax
    raw_bad = loader._resolve_paths(
        str(prompts_dir),
        "",
        "${slot:-random:some_folder/{a.txt}\nsome_folder/a.txt",
    )
    files_bad = loader._build_final_file_list(raw_bad, str(prompts_dir), SeededRandom(0))
    assert [os.path.basename(f) for f in files_bad] == ["a.txt"]
    assert "Invalid template syntax" in capsys.readouterr().out

    # Case 6: Prompt body wildcards `{x|y}` and literal `$folder` remain untouched by stack vars
    prompt, _, _ = loader.process(
        seed=0,
        base_dir=str(prompts_dir),
        stack_file="",
        inline_stack="set:folder=some_folder\nrandom:${folder}/{a.txt}",
    )
    assert prompt in {"x literal $folder text", "y literal $folder text"}


def test_random_selected_values_relative_paths_and_modifiers(tmp_path, monkeypatch):
    """
    Verifies `./` and `../` current-file relative paths with `random:.../{...}`
    as well as `remove:` and `replace:` matching (whitespace/slash insensitive).
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)

    stacks_sub = prompts_dir / "stacks" / "sub"
    sibling_dir = prompts_dir / "stacks" / "sibling"
    nested_sub = stacks_sub / "nested"
    nested_sub.mkdir(parents=True)
    sibling_dir.mkdir(parents=True)

    (stacks_sub / "a.txt").write_text("a", encoding="utf-8")
    (stacks_sub / "b.txt").write_text("b", encoding="utf-8")
    (nested_sub / "c.txt").write_text("c", encoding="utf-8")
    (sibling_dir / "s1.txt").write_text("s1", encoding="utf-8")
    (sibling_dir / "s2.txt").write_text("s2", encoding="utf-8")
    (prompts_dir / "replacement.txt").write_text("rep", encoding="utf-8")

    (stacks_sub / "local.stack.txt").write_text(
        "random:./{a.txt, b.txt, nested/c.txt}\n"
        "random:../sibling/{s1.txt, s2.txt}\n",
        encoding="utf-8",
    )

    loader = PromptStackLoader()

    # 1. Direct import resolves `./` and `../` relative to `stacks/sub`
    raw1 = loader._resolve_paths(str(prompts_dir), "", "import:stacks/sub/local.stack.txt")
    files1 = loader._build_final_file_list(raw1, str(prompts_dir), SeededRandom(3))
    assert len(files1) == 2
    assert os.path.basename(files1[0]) in {"a.txt", "b.txt", "c.txt"}
    assert os.path.basename(files1[1]) in {"s1.txt", "s2.txt"}

    # 2. `remove:` and `replace:` match regardless of comma spacing, `./`, or backslashes
    inline_mod = "\n".join([
        "import:stacks/sub/local.stack.txt",
        r"remove:random:stacks/sub/{a.txt,b.txt,nested\c.txt}",
        "replace:random:stacks/sibling/{s1.txt,s2.txt}|replacement.txt",
    ])
    raw2 = loader._resolve_paths(str(prompts_dir), "", inline_mod)
    files2 = loader._build_final_file_list(raw2, str(prompts_dir), SeededRandom(0))
    assert [os.path.basename(f) for f in files2] == ["replacement.txt"]

    # 3. Replacing a plain file with a `random:.../{...}` selection preserves position
    inline_swap_in = "\n".join([
        "replacement.txt",
        "stacks/sibling/s1.txt",
        "replace:replacement.txt|random:stacks/sub/{a.txt, b.txt}",
    ])
    raw3 = loader._resolve_paths(str(prompts_dir), "", inline_swap_in)
    files3 = loader._build_final_file_list(raw3, str(prompts_dir), SeededRandom(0))
    assert len(files3) == 2
    assert os.path.basename(files3[0]) in {"a.txt", "b.txt"}
    assert os.path.basename(files3[1]) == "s1.txt"

    # 4. Windows-style `random:.\{...}` inside nested stack file
    (stacks_sub / "win.stack.txt").write_text(r"random:.\{a.txt, b.txt}" + "\n", encoding="utf-8")
    raw4 = loader._resolve_paths(str(prompts_dir), "", "import:stacks/sub/win.stack.txt")
    files4 = loader._build_final_file_list(raw4, str(prompts_dir), SeededRandom(0))
    assert len(files4) == 1
    assert os.path.basename(files4[0]) in {"a.txt", "b.txt"}


def test_random_selected_values_security_traversal_and_platform_attacks(tmp_path, monkeypatch, capsys):
    """
    Exhaustive security test matrix ensuring `random:.../{...}` cannot escape
    either `base_dir` OR its own prefix folder (`anchor_dir`), and blocks all
    cross-platform path attacks (absolute, UNC, drive-relative, ADS, reserved names,
    null bytes, sneaky `..` prefixes, suffix traversal, symlinks, and template injections).
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)

    # Create a secret file OUTSIDE base_dir (at tmp_path/outside_secret.txt)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_secret = outside_dir / "secret.txt"
    outside_secret.write_text("OUTSIDE_SECRET", encoding="utf-8")

    # Create base_dir = prompts/project_a and a sibling prompts/project_b
    project_a = prompts_dir / "project_a"
    project_b = prompts_dir / "project_b"
    some_folder = project_a / "some_folder"
    other_folder = project_a / "other_folder"
    sub_folder = some_folder / "sub_folder"
    sub_folder.mkdir(parents=True)
    other_folder.mkdir(parents=True)
    project_b.mkdir(parents=True)

    safe_file = some_folder / "safe.txt"
    safe_file.write_text("SAFE", encoding="utf-8")
    sibling_secret = other_folder / "sibling_secret.txt"
    sibling_secret.write_text("SIBLING_SECRET", encoding="utf-8")
    (project_b / "other_project.txt").write_text("OTHER_PROJECT", encoding="utf-8")

    loader = PromptStackLoader()
    resolved_base = loader._resolve_base_dir("prompts/project_a")

    # 1. Prefix traversal escaping base_dir
    for evil_line in [
        "random:../project_b/{other_project.txt}",
        "random:../../outside/{secret.txt}",
        "random:/etc/{passwd}",
        r"random:\\evil-server\share\{secret.txt}",
        "random://evil-server/share/{secret.txt}",
        "random:C:/Windows/{win.ini}",
        "random:C:some_folder/{safe.txt}",
        "random:some_folder/CON/{safe.txt}",
        "random:..{/project_b/other_project.txt}",
        "random:some_folder/..{/other_folder/sibling_secret.txt}",
        "random:some_folder/{sub_folder}/../../other_folder/sibling_secret.txt",
        "random:{sub_folder}/../../project_b/other_project.txt",
        "random:some_folder/{safe.txt}:$DATA",
        "random:some_folder/{C, P}ON.txt",
    ]:
        raw = loader._resolve_paths(resolved_base, "", evil_line)
        files = loader._build_final_file_list(raw, resolved_base, SeededRandom(0))
        assert files == [], f"Expected attack line to be blocked: {evil_line}"

    out = capsys.readouterr().out
    assert "Security Warning:" in out

    # 2. Item escaping `some_folder` (even to sibling folder inside base_dir!) is blocked,
    #    while legitimate `safe.txt` in the same list still works
    mixed_attack = (
        "random:some_folder/{"
        "../other_folder/sibling_secret.txt, "
        "../../project_b/other_project.txt, "
        "../../../outside/secret.txt, "
        "/etc/passwd, "
        r"\\evil-server\share\x.txt, "
        "//evil-server/share/x.txt, "
        "C:secret.txt, "
        "safe.txt:$DATA, "
        "CON.txt, "
        "NUL, "
        "aux .txt, "
        "LPT\u00b9.txt, "
        "sub_folder/../../other_folder/sibling_secret.txt, "
        "safe.txt"
        "}"
    )
    for seed in range(25):
        files = loader._build_final_file_list([mixed_attack], resolved_base, SeededRandom(seed))
        assert [os.path.basename(f) for f in files] == ["safe.txt"]

    # 3. Direct null-byte injection check (bypassing line split)
    assert loader._resolve_random_brace_candidates("some_folder/{safe.txt\x00.txt}", resolved_base) == []
    assert loader._resolve_random_brace_candidates("some_folder\x00/{safe.txt}", resolved_base) == []
    assert loader._resolve_random_brace_candidates("some_folder/{safe}.txt\x00", resolved_base) == []

    # 4. Template-variable injection attacks into `random:.../{...}`
    var_attacks = "\n".join([
        "set:esc=../other_folder/sibling_secret.txt",
        "set:list_esc=safe.txt, ../other_folder/sibling_secret.txt, ../../project_b/other_project.txt",
        "set:cmd_inj=remove:some_folder/safe.txt",
        "set:brace_inj=safe.txt}/{other.txt",
        "random:some_folder/{${esc}}",
        "random:some_folder/{${list_esc}}",
        "random:some_folder/{${cmd_inj}}",
        "random:some_folder/{${brace_inj}}",
        "${undef_evil:-random:../project_b/{other_project.txt}}",
    ])
    raw_var = loader._resolve_paths(resolved_base, "", var_attacks)
    files_var = loader._build_final_file_list(raw_var, resolved_base, SeededRandom(0))
    # Only `list_esc` has one valid safe candidate (`safe.txt`); all other attacks produce nothing
    assert [os.path.basename(f) for f in files_var] == ["safe.txt"]

    # 5. Symlink escape attacks (skip on platforms without symlink permission)
    try:
        sym_outside_file = some_folder / "sym_outside.txt"
        os.symlink(str(outside_secret), str(sym_outside_file))

        sym_sibling_file = some_folder / "sym_sibling.txt"
        os.symlink(str(sibling_secret), str(sym_sibling_file))

        sym_outside_dir = project_a / "sym_outside_dir"
        os.symlink(str(outside_dir), str(sym_outside_dir))

        sym_sub_escape = some_folder / "sym_sub_escape"
        os.symlink(str(other_folder), str(sym_sub_escape))

        sym_in_sub = sub_folder / "escape_in_sub.txt"
        os.symlink(str(outside_secret), str(sym_in_sub))
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not supported in this environment")

    for sym_line in [
        "random:some_folder/{sym_outside.txt}",
        "random:some_folder/{sym_sibling.txt}",
        "random:sym_outside_dir/{secret.txt}",
        "random:some_folder/{sym_sub_escape/sibling_secret.txt}",
        "random:some_folder/{sub_folder}",  # sub_folder only contains symlink pointing outside
    ]:
        files_sym = loader._build_final_file_list([sym_line], resolved_base, SeededRandom(0))
        assert files_sym == [], f"Expected symlink escape to be blocked: {sym_line}"

    # Symlink pointing to another file INSIDE the same `some_folder` is allowed
    sym_internal = some_folder / "sym_internal.txt"
    os.symlink(str(safe_file), str(sym_internal))
    files_int = loader._build_final_file_list(["random:some_folder/{sym_internal.txt}"], resolved_base, SeededRandom(0))
    assert len(files_int) == 1


def test_random_selected_values_malformed_and_dos_guards(tmp_path, monkeypatch, capsys):
    """
    Verifies malformed brace syntax, nested/multiple brace groups (preventing
    Cartesian product DoS bombs), empty lists, and `MAX_RANDOM_CHOICES` limits.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    folder = prompts_dir / "some_folder"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")

    loader = PromptStackLoader()

    malformed_lines = [
        "random:some_folder/{a.txt",               # unclosed `{`
        "random:some_folder/a.txt}",               # stray `}`
        "random:some_folder/}a.txt{",              # reversed braces
        "random:some_folder/{a.txt, {b.txt}}",     # nested braces
        "random:{some_folder, other}/{a.txt, b.txt}",  # multiple brace groups (Cartesian DoS!)
        "random:some_folder/{}",                   # empty list
        "random:some_folder/{ , , }",              # whitespace/commas only
    ]
    for line in malformed_lines:
        assert loader._build_final_file_list([line], str(prompts_dir), SeededRandom(0)) == []

    out = capsys.readouterr().out
    assert "Invalid 'random:' brace syntax" in out
    assert "Empty 'random:' selection list" in out

    # Exceeding MAX_RANDOM_CHOICES is rejected cleanly in O(N)
    too_many = "some_folder/{" + ",".join(["a.txt"] * (PromptStackLoader.MAX_RANDOM_CHOICES + 1)) + "}"
    start = time.time()
    assert loader._resolve_random_brace_candidates(too_many, str(prompts_dir)) == []
    assert (time.time() - start) < 1.0
    assert f"exceeds {PromptStackLoader.MAX_RANDOM_CHOICES} choices" in capsys.readouterr().out


def test_random_selected_values_is_changed_cache_invalidation(tmp_path, monkeypatch):
    """
    Verifies `IS_CHANGED` for `random:.../{...}`:
    1. Editing a selected file invalidates cache.
    2. Editing an UNSELECTED file in the same folder does NOT invalidate cache.
    3. Editing a selected hidden `_override.txt` invalidates cache.
    4. Editing a `.txt` inside a selected directory invalidates cache, while editing
       a hidden `_ignored.txt` inside that directory does NOT.
    5. Creating a previously missing candidate invalidates cache.
    6. Changing the selection list or weighting invalidates cache.
    7. Editing an outside file referenced via a blocked traversal attempt does NOT
       affect the hash (zero existence/metadata oracle leak).
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)

    outside_file = tmp_path / "outside_secret.txt"
    outside_file.write_text("secret", encoding="utf-8")

    folder = prompts_dir / "some_folder"
    sub = folder / "sub_folder"
    sub.mkdir(parents=True)

    file_a = folder / "a.txt"
    file_b = folder / "b.txt"
    file_unlisted = folder / "unlisted.txt"
    file_override = folder / "_override.txt"
    file_sub_c = sub / "c.txt"
    file_sub_hidden = sub / "_hidden.txt"

    for f in (file_a, file_b, file_unlisted, file_override, file_sub_c, file_sub_hidden):
        f.write_text(f.name, encoding="utf-8")

    base_dir = str(prompts_dir)
    inline = "random:some_folder/{a.txt, _override.txt, sub_folder, future.txt, ../../outside_secret.txt}"

    def _bump_mtime(path, delta):
        new_t = time.time() + delta
        os.utime(path, (new_t, new_t))

    h0 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)

    # 1. Editing selected file `a.txt` invalidates cache
    _bump_mtime(file_a, 10.0)
    h1 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h1 != h0

    # 2. Editing UNSELECTED `unlisted.txt` in same folder does NOT invalidate cache
    _bump_mtime(file_unlisted, 20.0)
    h2 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h2 == h1

    # 3. Editing explicitly selected `_override.txt` invalidates cache
    _bump_mtime(file_override, 30.0)
    h3 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h3 != h2

    # 4. Editing `sub_folder/c.txt` invalidates cache, while `sub_folder/_hidden.txt` does NOT
    _bump_mtime(file_sub_hidden, 40.0)
    h4 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h4 == h3

    _bump_mtime(file_sub_c, 50.0)
    h5 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h5 != h4

    # 5. Editing blocked outside file does NOT alter hash (no metadata leak)
    _bump_mtime(outside_file, 60.0)
    h6 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h6 == h5

    # 6. Creating previously missing `future.txt` invalidates cache
    (folder / "future.txt").write_text("future", encoding="utf-8")
    h7 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack=inline)
    assert h7 != h6

    # 7. Changing list / duplicate weighting invalidates cache
    h_w1 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack="random:some_folder/{a.txt, b.txt}")
    h_w2 = PromptStackLoader.IS_CHANGED(base_dir=base_dir, stack_file="", inline_stack="random:some_folder/{a.txt, a.txt, b.txt}")
    assert h_w1 != h_w2


def test_random_selected_values_edge_branches_and_stack_file(tmp_path, monkeypatch, capsys):
    """
    Covers remaining edge branches:
    1. Non-existent anchor directory warns cleanly.
    2. Root-level `./` normalization (`random:./{a.txt, b.txt}` matches `random:{a.txt, b.txt}`)
       while `random:/{a.txt}` does NOT collide with `random:{a.txt}`.
    3. Prefix without slash (`random:pose_{1, 2}.txt`) and non-reserved `CON{text, cert}.txt`.
    4. Duplicate entries preserved for deterministic weighting.
    5. Works cleanly inside a `stack_file` (not only `inline_stack`).
    6. Template scanner edge errors: trailing `$`, empty `${}`, digit `$1`, and control chars.
    """
    prompts_dir = _setup_mock_root(tmp_path, monkeypatch)
    (prompts_dir / "a.txt").write_text("a", encoding="utf-8")
    (prompts_dir / "b.txt").write_text("b", encoding="utf-8")
    (prompts_dir / "pose_1.txt").write_text("p1", encoding="utf-8")
    (prompts_dir / "pose_2.txt").write_text("p2", encoding="utf-8")
    (prompts_dir / "CONtext.txt").write_text("ctx", encoding="utf-8")
    (prompts_dir / "CONcert.txt").write_text("crt", encoding="utf-8")

    loader = PromptStackLoader()

    # 1. Non-existent anchor directory
    assert loader._build_final_file_list(["random:no_such_dir/{a.txt, b.txt}"], str(prompts_dir), SeededRandom(0)) == []
    assert "is not a valid directory" in capsys.readouterr().out

    # 2. Root-level `./` canonicalization & normalization parity, without colliding with `/`-prefixed absolute path
    assert PromptStackLoader._normalize_match("random:./{a.txt, b.txt}") == "random:{a.txt,b.txt}"
    assert PromptStackLoader._normalize_match("random:{a.txt, b.txt}") == "random:{a.txt,b.txt}"
    assert PromptStackLoader._normalize_match("random:/{a.txt}") == "random:/{a.txt}"
    assert PromptStackLoader._normalize_match("random:pose_{1, 2}.txt") == "random:pose_{1,2}.txt"
    assert PromptStackLoader._normalize_match("random:./{unclosed") == "random:./{unclosed"

    raw_root_rel = loader._resolve_paths(
        str(prompts_dir),
        "",
        "random:./{a.txt, b.txt}\nremove:random:{a.txt,b.txt}\nrandom:./{unclosed",
    )
    assert loader._build_final_file_list(raw_root_rel, str(prompts_dir), SeededRandom(0)) == []

    # 3. Prefix without slash (`pose_{1, 2}.txt`) and non-reserved `CON{text, cert}.txt`
    pose_files = loader._build_final_file_list(["random:pose_{1, 2}.txt"], str(prompts_dir), SeededRandom(0))
    assert [os.path.basename(f) for f in pose_files][0] in {"pose_1.txt", "pose_2.txt"}

    con_files = loader._build_final_file_list(["random:CON{text, cert}.txt"], str(prompts_dir), SeededRandom(0))
    assert [os.path.basename(f) for f in con_files][0] in {"CONtext.txt", "CONcert.txt"}

    # 4. Duplicate weighting preserves entry count
    weighted_entries = PromptStackLoader._resolve_random_brace_candidates(
        "{a.txt, a.txt, a.txt, b.txt}", str(prompts_dir)
    )
    assert len(weighted_entries) == 4
    assert [os.path.basename(e[1]) for e in weighted_entries] == ["a.txt", "a.txt", "a.txt", "b.txt"]

    # 5. Inside `stack_file`
    stack_file = prompts_dir / "my.stack.txt"
    stack_file.write_text("random:{a.txt, b.txt}\n", encoding="utf-8")
    raw_sf = loader._resolve_paths(str(prompts_dir), "my.stack.txt", "")
    sf_files = loader._build_final_file_list(raw_sf, str(prompts_dir), SeededRandom(0))
    assert len(sf_files) == 1
    assert os.path.basename(sf_files[0]) in {"a.txt", "b.txt"}

    # 6. Template scanner edge errors
    for bad_tpl in ["trailing$", "empty_${}.txt", "digit_$1.txt", "${a:-ok\nfail}"]:
        assert PromptStackLoader._substitute_template_line(bad_tpl, {}, "test") is None
