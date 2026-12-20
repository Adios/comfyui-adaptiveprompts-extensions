# Adaptive Prompts Extensions

This is a companion extension node for [comfyui-adaptiveprompts](https://github.com/Alectriciti/comfyui-adaptiveprompts) that adds advanced, experimental, or specific workflow-related features to the core engine.

## 📦 Installation
If you are not using ComfyUI Manager (or if the node is not yet available in the Manager's registry), you can install this extension manually:

1. Open your terminal or command prompt.
2. Navigate to your ComfyUI `custom_nodes` directory:
   ```bash
   cd ComfyUI/custom_nodes/
   ```
3. Clone this repository:
   ```bash
   git clone https://github.com/your-username/comfyui-adaptiveprompts-extensions.git
   ```
4. Restart ComfyUI.

### Dependencies
This extension strictly depends on the core **Adaptive Prompts** engine. You **MUST** have the official [comfyui-adaptiveprompts](https://github.com/Alectriciti/comfyui-adaptiveprompts) node installed in your `custom_nodes` folder for this extension to function.

> **Recommended Configuration (Latest `comfyui-adaptiveprompts`):** Newer versions of `comfyui-adaptiveprompts` introduce a **Missing Wildcard Behavior** setting in the ComfyUI Settings menu that defaults to `"Inject Warning"` (which injects `!!!VARIABLE "..." NOT FOUND!!!` into the prompt when an optional variable is unset). If your modular stacks rely on optional variables that are not defined in every run, set **Missing Wildcard Behavior** to **`Silently Fail`** in the ComfyUI Settings menu.

---

## 🧩 Nodes Included

### 🥞 Prompt Stack Loader
<img src="images/prompt_stack_loader.png"/>

The **Prompt Stack Loader** is a powerful node designed to sequentially load, parse, and evaluate a stack of text files. Instead of constructing unwieldy monolithic prompt strings, it serves as an orchestrator for **modular prompt configurations** where your logic is distributed across multiple files.

#### Why Use a Stack Loader?
By leveraging this node, you can transition your workflow into a highly adaptable **profile-based system**:
*   **Rapid Context Switching:** Easily switch between different subjects by changing a single line in your stack, automatically pulling in their associated LoRAs and custom styling.
*   **Dynamic Adaptation:** Your main Prompt Generator template dynamically adapts to the current subject, making the process seamless.
*   **Scalability:** The system is designed around a production-ready **Subject Hook Architecture**, allowing you to build complex, highly-detailed prompts cleanly and modularly. 

#### Key Features
*   **Sequential File Processing:** Load and evaluate a list of text files (a "stack") in order. File paths can be relative or specifically pull a random file from a directory.
*   **Modular Stack Composition (`import:`, `set:`, `export:`):** Break monolithic stacks into reusable prototypes and building blocks, parameterize them with local `set:name=value` or cross-node `export:name=value` variables and `${name}` placeholders, and import them on demand—eliminating copy-paste drift across characters and scenes.
*   **Dynamic Stack Modifiers (`replace:`, `remove:`):** Surgically swap or exclude specific lines in-place across your stack (including lines pulled in via `import:`) without editing the underlying files.
*   **Hidden Files & Local Overrides:** Any file or directory starting with `_` or `.` is completely hidden from the randomizer. This allows you to safely store specialized states or drafts (e.g., `_explicit_override.txt`) alongside your main prompts, loading them only when you explicitly ask for them!
*   **Automatic LoRA Tag Extraction:** Any `<lora:name:weight>` tags found within your stacked files are automatically extracted and compiled into a clean `lora_string` output to be sent directly to a LoRA Tag Loader.
*   **Context Accumulation & Overrides:** As files are processed, variables are collected into a `context` dictionary. You can pass context between multiple Stack Loaders, using the **Override** toggle to cleanly re-roll specific elements (like a character's expression) while keeping the rest of the generation state identical.

For a deeper dive into the **Architecture Philosophy** and ready-to-use template examples, please refer to the **[Real-World Example Stacks Documentation](prompt_examples/README.md)**.

A ready-to-use example workflow is also available: **[Prompt Stack Loader Three Scenes Pipeline](workflow/PromptStackLoaderThreeScenesPipeline.json)**.

#### Node Parameters

- **`base_dir`**: The foundational directory for resolving file paths.
  - **Empty:** Resolves to the `prompts` directory within this extension's folder.
  - **Security Restrictions:** Absolute paths and escaping the base directory via `../` are explicitly disabled. Examples:
    - **Allowed:** `subfolder/file.txt`, `subfolder/../file.txt` (stays inside `base_dir`)
    - **Blocked:** `C:\file.txt`, `/etc/passwd`, `../../outside_file.txt` (escapes `base_dir`)
    Symlinks pointing outside the base directory are blocked, and files exceeding 5MB are skipped.
- **`stack_file`**: The path to a `.txt` file containing your execution stack (e.g., `stacks/illustrious.txt`). *(Note: Unlike the paths inside the stack, this top-level parameter is allowed to use `../` to escape your `base_dir`, as long as it remains inside the extension folder).*
- **`inline_stack`**: A multiline text field used to define paths, import snippets, or apply on-the-fly overrides directly within the node.
- **`override_context`**: Determines how incoming context is handled: **Merge** (appends new variables) or **Override** (replaces existing variables).

> **Note on Paths & Security:** All file paths specified within a `stack_file` or the `inline_stack` must be relative paths (absolute paths like `/etc/passwd` or `C:\...` are blocked). Path resolution is **cross-platform safe** (works across Windows/macOS/Linux) and strictly sandboxed:
> - **Base-Directory Relative (default):** Paths without a leading `./` or `../` (e.g., `modules/lighting/sunny.txt` or `import:stacks/presets/day.txt`) always resolve from your defined `base_dir`.
> - **Current-File Relative (`./` and `../`):** Paths starting with `./` or `../` inside a stack file (e.g., `import:./_base.stack.txt`, `import:../_common.stack.txt`, or `./local_override.txt`) resolve relative to **that stack file's own directory**, so you don't need to re-type long project paths for sibling files.
> - **Strict Sandbox:** Both base-relative and current-file-relative paths are strictly constrained to `base_dir`—any `../` traversal or symlink that resolves outside `base_dir` is strictly forbidden, and files exceeding 5MB are automatically skipped.

---

#### 📜 Stack Commands Reference

Each line in a `stack_file` or `inline_stack` acts as an instruction. Commands are processed in a two-stage pipeline: **Stage 1** evaluates `set:` / `export:` variables and recursively expands `import:` directives in-place, and **Stage 2** applies `remove:` and `replace:` modifiers before resolving `random:` paths.

| Command | Scope | Purpose |
| :--- | :--- | :--- |
| `set:<name>=<value>` | Local (file & nested imports below) | Defines a local stack template variable (`${name}`, `$name`, `${name:-default}`) |
| `export:<name>=<value>` / `export:<name>` | Local + downstream nodes via `context` | Exports a stack template variable (or promotes an existing `set:` variable) to `inline_stack` and chained `PromptStackLoader` nodes |
| `import:<stack_path>` | In-place | Recursively includes another stack file (sandboxed to `base_dir`) |
| `random:<dir>` / `random:<prefix>{a, b}<suffix>` | Per line | Deterministically picks a `.txt` file from a directory or explicit selection list |
| `replace:<old>\|<new>` | Current scope subtree | Swaps a matching path, `random:`, or `import:` block in-place |
| `remove:<target>` | Current scope subtree | Excludes a matching path, `random:`, or `import:` block (and cancels exports inside removed imports) |
| `# <comment>` | Line | Ignored comment |

##### 1. Template Variables (`set:` & `export:`)

- **`set:<name>=<value>`, `${name}`, & `${name:-default}`** — Defines a **local** stack template variable with Bash-style default fallback (`${name}` / `$name` for required slots, `${name:-default}` when unset or empty, and `$$` for a literal `$`).
  - **Shell-Style Local Scoping:** A `set:` applies to all lines and `import:` calls **below it** in the same file. Nested imports inherit active variables and may override them for their own subtree, but child `set:` directives **never leak upward** to the parent, sideways into sibling imports, into `inline_stack`, or into downstream nodes.
  - **Values Can Be Paths or Commands:** A variable can hold a path segment (e.g., `set:subject=frieren`) or a path-producing command (e.g., `set:action=random:actions/leisure`), and optional slots can use an empty default (`${optional_extra:-}`) to cleanly omit the line when unset.
- **`export:<name>=<value>` & `export:<name>`** — Defines (or promotes an existing `set:`) stack template variable that persists into the node's output `context` so downstream chained `PromptStackLoader` nodes (and `inline_stack` within the same node) inherit it automatically.
  - **Forms:** `export:name=value` assigns `name` locally and exports it; `export:name` (without `=`) promotes an already-defined local `set:` variable; `export:name=` exports an empty string so downstream `${name:-default}` falls back to its default.
  - **Scoping & Shadowing:**
    - Within the same node, `export:` obeys the same lexical isolation as `set:` between siblings (an `export:` in `child_a` does not leak sideways into sibling `child_b`'s local scope), while surviving `export:` directives from imported presets accumulate in written execution order for `inline_stack` and downstream nodes.
    - A downstream node can temporarily shadow an inherited export with local `set:` without mutating the exported value passed on to later nodes, or override it for downstream nodes with a new `export:`.
    - Fanning one upstream `context` into multiple parallel downstream nodes is side-effect-free (upstream `context` is never mutated in place).
    - Removing or replacing an `import:` block (`remove:import:a.stack.txt` / `replace:import:a.stack.txt|import:b.stack.txt`) automatically cancels or swaps any `export:` directives inside that block.
  - **Caching (`IS_CHANGED`):** Both upstream and outgoing exported variables (and the mtimes of files resolved through them) are hashed by `IS_CHANGED`, so ComfyUI automatically invalidates downstream caches whenever an exported variable or its target file changes.
- **Security & Isolation Guarantees (`set:` & `export:`):**
  - **Single-Pass, Non-Recursive & Loud:** Substitution runs via a linear-time dictionary lookup (no `str.format`, no `eval`, no recursion, and defaults are literal strings) on stack lines only—prompt `.txt` file bodies are untouched. Command structures (`set:`, `export:`, `remove:`, `replace:<old>|<new>`) are parsed before substitution so values cannot inject `|` delimiters or hijack plain lines into commands. Undefined required placeholders log a clear warning naming the variable and source file and skip the line.
  - **Strict Sandbox & Cross-Platform Safety:** All paths produced from `set:` or `export:` values still pass through the exact same cross-platform sandbox gate (blocking `../` escapes, symlinks escaping `base_dir`, absolute paths, UNC shares, Windows device namespaces, drive-relative paths, NTFS Alternate Data Streams, reserved Windows device names, and control characters `\n`, `\r`, `\x00`). Exported paths should be written `base_dir`-relative (forward slashes or backslashes are normalized cross-platform).
  - **Untrusted Context & Prompt-File Isolation:** Exported variables are stored under a reserved internal context key that is stripped before prompt evaluation and re-attached afterward—prompt `.txt` files can neither read nor forge exported variables, and any externally supplied `context` payload is strictly validated for type, identifier syntax, string values, control characters, value length (`<= 1024`), and variable count (`<= 128`).

##### 2. Composition & Selection Commands (`import:` & `random:`)

- **`import:<stack_path>`** — Recursively includes another stack file in-place at the exact position of the `import:` line.
  - **Strict `base_dir` Sandbox:** Unlike the node's top-level `stack_file` input, `import:` is strictly constrained to the node's resolved `base_dir`. For example, if `base_dir` is set to `prompt_examples/arch/illustrious`, `import:` can only load files inside `prompt_examples/arch/illustrious` (escaping via `../`, absolute paths, or symlinks pointing outside `base_dir` are blocked, and files >5MB are skipped).
  - **Cycle & Depth Protection:** The loader tracks the active import chain (`A -> B -> A`) and enforces a maximum nesting depth of 32. Circular imports (direct self-imports, mutual cycles, or symlink loops) are automatically skipped with a console warning, while importing the same snippet twice sequentially in the same stack is allowed and evaluated in order.
  - **Subtree-Scoped Modifiers:** Any `remove:` or `replace:` written *inside* an imported stack file only modifies that file's own subtree—it will never leak out to affect sibling imports or lines added later in the parent stack.
- **`random:<folder_path>` & `random:<prefix>{item1, item2, ...}<suffix>`** — Deterministically selects a random `.txt` file using the node's `seed`.
  - **Directory Mode (`random:<folder_path>`):** Recursively picks a random `.txt` file from the directory (files and directories starting with `_` or `.` are automatically ignored).
  - **Selected Values Mode (`random:some_folder/{a.txt, b.txt, sub_folder/c.txt}`):** Restricts random selection to an explicit comma-separated list of files or subdirectories (also supports prefix/suffix shorthand like `random:lighting/{sunny, cloudy}.txt`, `random:chars/{frieren, fern}/outfit.txt`, root-level `random:{a.txt, b.txt}`, `./` relative prefixes, `${var}` placeholders, and `${slot:-random:lighting/{sunny.txt, rainy.txt}}` defaults).
  - **Security & Scoping:** Only a single `{...}` group is allowed per line (no nested or multi-group Cartesian expansion, capped at 256 choices), and every candidate is strictly sandboxed to both `base_dir` and the prefix folder—candidates cannot traverse outside the prefix folder via `../`, absolute paths, or symlinks. Explicitly listing a hidden file (e.g., `_override.txt`) is permitted, while directory items still ignore hidden `_`/`.` entries inside them.

##### 3. Stack Modifier Commands (`replace:` & `remove:`)

Because `import:` directives are resolved bottom-up, `replace:` and `remove:` can target local lines, lines originating inside any imported stack file, or even an entire `import:` block itself:

- **`replace:<old_path>|<new_path>`** — Swaps a matching line (or entire `import:` block) in-place while preserving its exact position in the execution order.
  - Works on standard file paths, `random:` lines, and `import:` directives (e.g., `replace:lighting/sunny.txt|lighting/rainy.txt`, `replace:random:anime|anime/frieren/frieren.txt`, `replace:lighting/sunny.txt|import:stacks/presets/complex_lighting.txt`, or `replace:import:stacks/presets/day.txt|import:stacks/presets/night.txt`).
  - **Failed Replacement Targets:** If a replacement payload is invalid, missing, or blocked (including a failed, circular, or out-of-bounds `replace:...|import:<stack>`), the original target line is still removed rather than preserved.
- **`remove:<file_path>`** — Excludes a matching line or entire `import:` block from being loaded (e.g., `remove:styles/cyberpunk.txt` or `remove:import:stacks/presets/extra.txt`).
  - Because `<lora:...>` tags are always accumulated across the stack and ignore the **Override** toggle, `remove:` is the primary way to exclude a file containing an unwanted LoRA.
- **Scoping, Execution Order & Limits:**
  - **Subtree & `stack_file` Scoping:** Modifiers inside an imported stack or inside `stack_file` apply only within their own scope—they do not leak out to sibling imports or to `inline_stack` (while `inline_stack` modifiers can still target lines and `import:` blocks loaded by `stack_file`).
  - **Sequential Execution:** Within a scope, modifiers apply one after another in written order against the evolving stack (not simultaneously against the original lines). Chaining works (`replace:a.txt|b.txt` then `replace:b.txt|c.txt` yields `c.txt`), the first matching `replace:` wins (`replace:a.txt|b.txt` then `replace:a.txt|c.txt` yields `b.txt`), and two-way swaps (`replace:a.txt|b.txt` then `replace:b.txt|a.txt`) produce `a.txt, a.txt` rather than exchanging positions.
  - **Modifier Budget:** At most 256 modifiers are applied per run across all scopes; any beyond that are skipped with a console warning.

##### 4. Comments & Hidden Overrides

- **`# <comment>`** — Lines starting with `#` are ignored (including commented-out commands like `#import:stacks/draft.txt`).
- **Hidden Files (`_file.txt`, `_folder/`)** — Prefixing files or directories with `_` or `.` hides them from `random:<folder_path>` while still allowing you to load them *explicitly* by path (e.g., `anime/evangelion/_asuka_override.txt`).

#### Node Outputs

- **`prompt` (STRING):** The fully evaluated, comma-separated string containing all the text and resolved wildcards from the processed files, with LoRA tags stripped out.
- **`context` (DICT):** The accumulated dictionary of variables created during the evaluation of the stack. This can be passed to a Prompt Generator or another Stack Loader.
- **`lora_string` (STRING):** A clean string containing all `<lora:name:weight>` tags found across all files in the stack, ready to be passed to a LoRA Tag Loader.

---

## 🔀 Advanced Macros: `ps_switch`

The Prompt Stack Loader includes a built-in pre-processor macro for conditional branching across files. This is extremely useful when an action or clothing choice needs to adapt perfectly to a background scene you loaded earlier in the stack.

For example, imagine a global stack that first loads a specific background scene:
`backgrounds/scenes/urban/cafe_interior.txt`
This file sets the background details, and defines a scene variable:
`{cafe}^scene`

Later in the same stack (or in a separate downstream Stack Loader), you load an action file, for example, `actions/leisure/drinking.txt`. Because the scene variable was established upstream, you can use the `ps_switch(var)` macro to contextually adapt the pose:

```text
{
  dynamic pose,
  {ps_switch(scene)
    | cafe: sitting at table, holding a coffee cup
    | swimming pool | beach: splashing water, looking at the horizon
    | default: standing casually
  }
}^action
```

**How it works:**
*   **Contextual Matching:** The `PromptStackLoader` checks its accumulated context for the variable `scene`. If it finds `cafe`, it swaps the entire `ps_switch` block with `sitting at table, holding a coffee cup`.
*   **Shared Results (Fallthrough):** You can share a single result across multiple cases by separating them with pipes (e.g., `| swimming pool | beach: splashing water`).
*   **Default Fallback:** If the variable does not match any listed case — including when it is empty or undefined and no `| :` case is provided — it outputs the `default:` branch.
*   **Empty / Unset Matching (`| :`):** You can explicitly match an unset, empty, or whitespace-only variable using an empty case label before `:` (e.g., `{ps_switch(accessory) | :scarf| default:__^accessory__}`). When `| :` is present, it matches unset/empty variables before `default:` (and falls through to other cases / `default:` when the variable is non-empty). Existing `ps_switch` blocks without `| :` remain unchanged: unset/empty variables still fall back to `default:` (or an empty string if no `default:` is defined).

> **Note:** Because `ps_switch` runs as a stack-level macro *before* core prompt evaluation, it relies entirely on variables defined in *previous* files in the stack. If you assign a variable and attempt to switch on it within the **exact same file**, it will use the old upstream value instead.

---

## 💡 Pro Tips & Advanced Workflows

### 🧩 Parameterized Prototype Stacks (`set:` + `${var}` + `import:`)

When dozens of scene stacks share the exact same structure and only swap a few slots (subject, lighting, action, or spatial layout), you can define a reusable prototype stack with `${var}` placeholders instead of repeating `PLACEHOLDER` + `replace:` boilerplate:

**Example: Prototype Stack (`stacks/presets/_portrait_proto.stack.txt`)**
```text
anime/${character}/identity.txt
anime/${character}/outfits/${outfit:-casual}.txt
${action}
lighting/${lighting:-sunny}.txt
${optional_finish:-}
finishes/cinematic.txt
```

**Example: Scene Instance (`scenes/frieren_cafe.stack.txt`)**
```text
set:character=frieren
set:outfit=winter_coat
set:action=random:actions/leisure
set:lighting=rainy
import:stacks/presets/_portrait_proto.stack.txt
```

*(If `lighting` or `outfit` is omitted by the caller, `${lighting:-sunny}` and `${outfit:-casual}` automatically fall back to `sunny` and `casual`, while `${optional_finish:-}` cleanly omits the line.)*

### 🚀 Cross-Node Shared Storyboards (`export:` + Chained Loaders)

When multiple characters share the exact same multi-cut storyboard (e.g., 10 downstream Node 2 loaders for different camera angles or acts), use `export:` in Node 1 (`base.stack.txt`) to pass character- or scene-specific overrides directly to generic downstream storyboard stacks—eliminating per-character cut wrapper files:

```text
# Node 1: projects/frieren_winter/base.stack.txt
anime/frieren/identity.txt
outfits/indoor_sweater.txt
export:outdoor_outfit=random:outfits/winter_coats/{01, 02}.txt
export:lighting_override=lighting/snowy_night.txt
```

```text
# Node 2 (shared directly by ALL characters): stacks/storyboards/outdoor_walk.stack.txt
${outdoor_outfit:-outfits/default_coat.txt}
${lighting_override:-lighting/daylight.txt}
actions/walking_together.txt
```

Because Node 1 exports `outdoor_outfit` and `lighting_override` through `context`, every Node 2 in your workflow can point directly to the shared `stacks/storyboards/*.stack.txt` files—switching characters only requires swapping Node 1's `base.stack.txt`.

If you need to inspect the exact final file order produced by nested `import:`, `set:`, `export:`, and `replace:` directives, enable **Settings → Adaptive Prompts Extensions → Debugging → Log Resolved Stack** in ComfyUI to print the numbered resolved stack to the console on the next node execution (toggling this setting does not change the node UI or invalidate downstream caches).

### 🧱 Modular Stack Composition: Combining `import:` with `replace:` & `remove:`

Instead of chaining multiple `PromptStackLoader` nodes in your ComfyUI graph (e.g., Root Loader → Intermediate Loader → Leaf Loader) or copy-pasting boilerplate headers and footers across dozens of scene stacks, you can compose scenes declaratively using `import:`.

Because `import:` directives are recursively expanded **before** `replace:` and `remove:` are evaluated, you can store common style presets, environment setups, or rendering footers in a shared `stacks/` folder and surgically tweak individual lines per scene.

**Example: Shared Preset Snippet (`stacks/presets/watercolor_daylight.txt`)**
```text
negatives/default.txt
aesthetics/base/noobai/default.txt
aesthetics/background/watercolor.txt
lighting/sunny.txt
finishes/cinematic.txt
finishes/film_grain.txt
```

**Example: Scene Stack (`scenes/rainy_cafe.txt`)**
Suppose this specific scene wants the same base preset, except it takes place in the rain (`lighting/rainy.txt` instead of `lighting/sunny.txt`) and wants a clean render without `finishes/film_grain.txt`:

```text
# 1. Load subject and pull in the shared style preset
anime/frieren/frieren.txt
import:stacks/presets/watercolor_daylight.txt

# 2. Surgically customize the imported preset in-place
replace:lighting/sunny.txt|lighting/rainy.txt
remove:finishes/film_grain.txt

# 3. Add scene-specific outfit, expression, and background
outfits/winter_coat.txt
expressions/melancholic.txt
backgrounds/urban/cafe_window.txt
```

**Why this works so well:**
* **In-Place Ordering Preserved:** `replace:` swaps `lighting/sunny.txt` for `lighting/rainy.txt` at its exact original position inside the imported preset, ensuring downstream files that depend on earlier variables see the updated state in the right order.
* **Zero Copy-Paste Drift:** Shared boilerplate lives in one place (`stacks/presets/`), while individual scene files stay compact and self-contained.
* **Security & Cycle Safety:** Every `import:` path is strictly sandboxed to the node's `base_dir` (it cannot escape `base_dir` via `../` or symlinks) and protected against circular imports (`A -> B -> A`).

### 🔗 Chained Loaders & Global States

The true power of the `PromptStackLoader` shines when chaining multiple nodes together via the `context` ports. This gracefully bypasses `base_dir` path restrictions and allows you to establish global states (like SFW/explicit modes, weather, or time of day) that dynamically control downstream subjects—even when those subjects are selected randomly!

By pairing chained loaders with the `ps_switch` macro, you can encapsulate all character variations directly inside their own files, allowing upstream loaders to dictate their state.

**Example: Global Modifiers with Random Subjects**

```text
[ Node 1: Global State ]
base_dir: prompts/vars
inline_stack: mode_explicit.txt (contains: {explicit}^mode)
         |
    (context out)
         |
[ Node 2: Subject Generator ]
base_dir: prompts/anime
inline_stack: random:characters
```

Because Node 1 passes the `mode` variable downstream, any random character picked by Node 2 (e.g., `characters/frieren.txt`) instantly reacts to the global state:

```text
# frieren.txt

{{ps_switch(mode)
  | explicit: revealing white dress, collarbone
  | default: classic white dress, winter coat
}}^outfit
```

This architecture keeps your prompt files highly modular, ensures `random:` selection remains powerful without breaking, and completely eliminates the need for messy override scripts or folder structures.

### 🔄 Self-Referential Overrides (Infinite Stacking)

A powerful way to keep your master templates clean is to use **self-referential variables** to modify existing states without needing dedicated placeholder variables (like `__^outfit_state__`) in your base template.

Because variables defined later in the stack seamlessly overwrite earlier ones, an override file can recall its own previous value, append a new modifier, and save it back!

**Example: Stacking Outfit Modifiers**
Imagine you have a base template that simply calls `__^outfit__`.
1. Your stack first loads `outfits/school_uniform.txt`, which contains:
   `{white shirt, blue pleated skirt}^outfit`
2. Your stack then loads an override state file like `outfit_states/_wet.txt`. Instead of setting a brand new variable, it references the existing one:
   `{__^outfit__, wet seethrough fabric}^outfit`
3. Finally, your stack loads `outfit_states/_torn.txt`:
   `{__^outfit__, torn edges}^outfit`

**The Result:** The engine elegantly accumulates the values: `white shirt, blue pleated skirt, wet seethrough fabric, torn edges`—all stored perfectly under the single `^outfit` variable. 

This guarantees your main templates stay completely free of bloat, while giving you the flexibility to infinitely stack states (wet, dirty, torn) just by chaining text files!

> **CRITICAL:** For this pattern to work correctly, your `PromptStackLoader` node **must have `override_context` set to `Override`**. If set to `Merge`, the engine will keep both the old and new outfit strings in memory, which may cause the randomizer to sometimes select the old, unmodified outfit.

> **Rule of Thumb:** Order matters. Always load the base definition file before any self-referential override files in your stack.
---

## 🙏 Acknowledgments

A special thank you to **[Alectriciti](https://github.com/Alectriciti/comfyui-adaptiveprompts)** for bringing us so many nice building blocks!
