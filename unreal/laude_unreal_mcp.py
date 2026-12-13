# -*- coding: utf-8 -*-
"""Claude <-> Unreal Engine - MCP server (bonus).

- ue_* tools: run Python inside the open Unreal Editor through Remote Execution
  (Python Editor Script Plugin, nothing extra to install).
- pc_run_python: run a Python script directly on this machine (file work,
  conversions, launching mayapy, etc.) without going through Maya or Unreal.

Set CLAUDE_UE_ROOT to your engine folder, e.g. C:/Program Files/Epic Games/UE_5.4
"""
import json
import os
import subprocess
import sys
import tempfile
import time

from mcp.server.fastmcp import FastMCP, Image

UE_ROOT = os.environ.get("CLAUDE_UE_ROOT", r"C:\Program Files\Epic Games\UE_5.4")
RE_DIR = os.path.join(UE_ROOT, "Engine", "Plugins", "Experimental",
                      "PythonScriptPlugin", "Content", "Python")
if RE_DIR not in sys.path:
    sys.path.append(RE_DIR)

NOWIN = 0x08000000 if os.name == "nt" else 0

mcp = FastMCP("unreal")
_rem = None


def _connect():
    global _rem
    import remote_execution as rex
    if _rem is not None:
        return _rem
    cfg = rex.RemoteExecutionConfig()
    cfg.multicast_bind_address = os.environ.get("CLAUDE_UE_BIND", "127.0.0.1")
    rem = rex.RemoteExecution(cfg)
    rem.start()
    t0 = time.time()
    while not rem.remote_nodes and time.time() - t0 < 6:
        time.sleep(0.2)
    if not rem.remote_nodes:
        rem.stop()
        raise RuntimeError("No Unreal Editor found: check that Unreal is open and that "
                           "'Enable Remote Execution' is ticked (Project Settings > Python).")
    rem.open_command_connection(rem.remote_nodes[0]["node_id"])
    _rem = rem
    return rem


def _run(code, retry=True):
    global _rem
    import remote_execution as rex
    try:
        rem = _connect()
        return rem.run_command(code, unattended=True, exec_mode=rex.MODE_EXEC_FILE)
    except Exception:
        if _rem is not None:
            try:
                _rem.stop()
            except Exception:
                pass
            _rem = None
        if retry:
            return _run(code, retry=False)
        raise


WRAP = r'''
import unreal, json, traceback
__g = globals().setdefault("__claude_ns", {"unreal": unreal})
__g["result"] = None
try:
    exec(compile(%r, "<claude>", "exec"), __g)
    print("@@RESULT@@" + json.dumps(__g.get("result"), default=str))
except Exception:
    print("@@ERROR@@" + traceback.format_exc())
'''


@mcp.tool()
def ue_ping() -> str:
    """Check the connection to the Unreal Editor and return engine version + project."""
    r = _run("import unreal\nprint(unreal.SystemLibrary.get_engine_version(), "
             "unreal.Paths.get_project_file_path())")
    return "\n".join(o.get("output", "") for o in r.get("output", []))


@mcp.tool()
def ue_execute_python(code: str) -> str:
    """Run Python inside the Unreal Editor (`unreal` module imported). Variables persist
    between calls. Assign a JSON-serializable value to `result` to return it; print()
    output and logs are returned."""
    r = _run(WRAP % code)
    out, res, err = [], None, None
    for o in r.get("output", []):
        txt = o.get("output", "")
        for line in txt.splitlines():
            if line.startswith("@@RESULT@@"):
                res = line[len("@@RESULT@@"):]
            elif line.startswith("@@ERROR@@"):
                err = txt[txt.index("@@ERROR@@") + 9:]
                break
        if err:
            break
        if "@@RESULT@@" not in txt:
            out.append(("[%s] " % o.get("type", "")) + txt)
    parts = []
    if out:
        parts.append("--- output ---\n" + "\n".join(out)[-20000:])
    if res not in (None, "null"):
        parts.append("--- result ---\n" + json.dumps(json.loads(res), indent=2)[:60000])
    if err:
        parts.append("--- ERROR ---\n" + err)
    if not r.get("success", True) and not err:
        parts.append("--- ERROR ---\n" + str(r.get("result")))
    return "\n".join(parts) or "OK"


@mcp.tool()
def ue_viewport_screenshot(width: int = 1280, height: int = 720) -> Image:
    """Capture the Unreal Editor viewport."""
    path = os.path.join(tempfile.gettempdir(), "claude_ue_shot.png").replace("\\", "/")
    if os.path.exists(path):
        os.remove(path)
    _run("import unreal\nunreal.AutomationLibrary.take_high_res_screenshot(%d, %d, %r)"
         % (width, height, path))
    t0 = time.time()
    while not os.path.exists(path) and time.time() - t0 < 15:
        time.sleep(0.3)
    time.sleep(0.5)
    with open(path, "rb") as f:
        return Image(data=f.read(), format="png")


@mcp.tool()
def pc_run_python(code: str, timeout: int = 600) -> str:
    """Run a Python script on this machine (outside Maya/Unreal) and return stdout/stderr.
    Useful for file work, or to drive mayapy through subprocess."""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(code)
        p = f.name
    try:
        r = subprocess.run([sys.executable, p], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL,
                           timeout=timeout, creationflags=NOWIN)
        return ("--- stdout ---\n" + r.stdout[-30000:] +
                ("\n--- stderr ---\n" + r.stderr[-10000:] if r.stderr else "") +
                "\n[code %d]" % r.returncode)
    finally:
        os.remove(p)


if __name__ == "__main__":
    mcp.run()
