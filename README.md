# Claude Maya Bridge

Let Claude drive **Autodesk Maya** (and optionally **Unreal Engine**) through the Model Context Protocol (MCP): inspect scenes, run Python, build and debug rigs, take viewport screenshots, all from a conversation.

Built by a freelance rigger for real production work on games and VR.

## How it works

```
Claude Desktop / Claude Code
        │  MCP (stdio)
        ▼
server/claude_maya_mcp.py      ← MCP server (system Python)
        │  local TCP 127.0.0.1:7789 + secret token
        ▼
maya_plugin/claude_maya_bridge.py   ← Maya plugin, runs code on Maya's main thread
        │
        ▼
     Maya scene
```

## Tools exposed to Claude

| Tool | What it does |
|---|---|
| `maya_ping` | Checks the connection, returns Maya's version |
| `maya_scene_info` | Scene file, units, up axis, frame range, selection, joint/mesh/skinCluster counts, references, plugins |
| `maya_execute_python` | Runs Python in Maya (`cmds`, `mel`, `om2` preloaded); variables persist; set `result` to return JSON |
| `maya_get_selection` | Current selection with node types |
| `maya_inspect_node` | Type, hierarchy, world matrix, TRS, custom attributes, incoming/outgoing connections |
| `maya_list_nodes` | Nodes matching a pattern (e.g. `arm_L0_*`), optionally filtered by type |
| `maya_viewport_screenshot` | Single-frame playblast of the active viewport, returned as an image |

## Safety by design

- The plugin listens on **127.0.0.1 only**, never on the network.
- Every request must carry a **random secret token** generated on first launch (`~/.claude_maya_bridge/token`).
- Each call is **one undo chunk**: a single Ctrl+Z undoes everything Claude did in that call.
- Claude can still run arbitrary code in Maya: save your scene before big operations.

## Requirements

- Autodesk Maya 2023+ (tested on 2023, Windows)
- Python 3.10+ installed on the system (separate from Maya's)
- Claude Desktop or Claude Code

## Install (Windows, automatic)

1. Clone or download this repo.
2. In Maya, open the **Script Editor** (Python tab) and run:
   ```python
   exec(open(r"C:\path\to\claude-maya-bridge\install_maya.py", encoding="utf-8").read())
   ```
   If it can't find the repo, it asks you to pick the folder.
3. Fully quit Claude Desktop (tray icon > Quit), start it again, and ask: *"ping Maya"*.

The installer copies and auto-loads the plugin, creates a `venv` with the requirements, and adds the `maya` server to Claude Desktop's config (backing up the old one).

## Install (manual)

1. Copy `maya_plugin/claude_maya_bridge.py` into `Documents/maya/<version>/plug-ins/` and load it in the Plug-in Manager.
2. Install the server's dependencies:
   ```
   python -m venv venv
   venv\Scripts\pip install -r requirements.txt
   ```
3. Add the server to `claude_desktop_config.json`:
   ```json
   {
     "mcpServers": {
       "maya": {
         "command": "C:/path/to/claude-maya-bridge/venv/Scripts/python.exe",
         "args": ["C:/path/to/claude-maya-bridge/server/claude_maya_mcp.py"]
       }
     }
   }
   ```
   Or with Claude Code:
   ```
   claude mcp add maya -- C:/path/to/venv/Scripts/python.exe C:/path/to/server/claude_maya_mcp.py
   ```

## Bonus: Unreal Engine

`unreal/claude_unreal_mcp.py` is a second MCP server that runs Python inside the open Unreal Editor using Unreal's built-in Remote Execution (no plugin to install), plus a `pc_run_python` tool for local scripts.

1. In Unreal: enable the **Python Editor Script Plugin**, then tick **Enable Remote Execution** in *Project Settings > Python*.
2. Set the `CLAUDE_UE_ROOT` environment variable to your engine folder.
3. Register it like the Maya server (`"unreal"` instead of `"maya"`).

## Settings

| Variable | Default | Purpose |
|---|---|---|
| `CLAUDE_MAYA_PORT` | `7789` | Port used between the plugin and the server |
| `CLAUDE_MAYA_TIMEOUT` | `300` | Seconds to wait for Maya to answer |
| `CLAUDE_UE_ROOT` | `C:\Program Files\Epic Games\UE_5.4` | Unreal Engine install folder |
| `CLAUDE_UE_BIND` | `127.0.0.1` | Address for Unreal Remote Execution |

## Example prompts

- *"List every joint under the root and check that none has non-zero rotations."*
- *"Show me the viewport."*
- *"Find all controllers named `*_ctl` with no keyable translate and fix them."*
- Works well with [mGear](https://github.com/mgear-dev/mgear): *"List the mGear components in the scene and their settings."*

## Roadmap

- [ ] Test and document macOS / Linux
- [ ] Dedicated tools for skinning, mGear components and export checks
- [ ] Streaming long outputs

## Contributing

Issues and pull requests are welcome.

## License

MIT, see [LICENSE](LICENSE).

## Author

Yanis Faida Norville, 3D rigger / technical artist
[LinkedIn](https://www.linkedin.com/in/yanis-faida-norville) · [Demo reel](https://vimeo.com/1147456048)
