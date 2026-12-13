# -*- coding: utf-8 -*-
r"""Claude <-> Maya bridge installer (Windows).

Run it ONCE from Maya's Script Editor (Python tab):

    exec(open(r"<path-to-repo>\install_maya.py", encoding="utf-8").read())

What it does:
  1. copies the plugin into Documents/maya/<version>/plug-ins, loads it and turns on Auto load
  2. finds a system Python 3.10+ (not Maya's)
  3. creates an isolated virtual environment (venv) in the repo and installs requirements.txt
  4. registers the "maya" MCP server in Claude Desktop's config (the old config is backed up)
  5. checks that Maya is listening
"""
import glob
import json
import os
import shutil
import socket
import subprocess
import time

from maya import cmds


def _repo_dir():
    env = os.environ.get("CLAUDE_MAYA_BRIDGE_DIR")
    if env and os.path.isdir(env):
        return env
    f = globals().get("__file__")
    if f and os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(f)), "requirements.txt")):
        return os.path.dirname(os.path.abspath(f))
    picked = cmds.fileDialog2(fileMode=3, caption="Select the claude-maya-bridge folder")
    if not picked:
        raise RuntimeError("Installation cancelled: no folder selected.")
    return picked[0]


REPO = _repo_dir()
PLUGIN = "claude_maya_bridge.py"
PLUGIN_SRC = os.path.join(REPO, "maya_plugin", PLUGIN)
SERVER = os.path.join(REPO, "server", "claude_maya_mcp.py").replace("\\", "/")
REQUIREMENTS = os.path.join(REPO, "requirements.txt")
VENV = os.path.join(REPO, "venv")
VENV_PY = os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")
PORT = int(os.environ.get("CLAUDE_MAYA_PORT", "7789"))
NOWIN = 0x08000000 if os.name == "nt" else 0

REPORT = []


def step(ok, msg):
    REPORT.append(("OK  " if ok else "!!  ") + msg)
    print("[Claude bridge install] " + ("OK  " if ok else "ERROR  ") + msg)


def run(args, timeout=60):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)


def tail(r, n=15):
    lines = [l for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip()]
    return "\n".join(lines[-n:])


# ----------------------------------------------------------------------------- 1) Maya plugin
plug_dir = os.path.join(cmds.internalVar(userAppDir=True), cmds.about(version=True), "plug-ins")
plugin_dst = os.path.join(plug_dir, PLUGIN)
try:
    os.makedirs(plug_dir, exist_ok=True)
    if cmds.pluginInfo(PLUGIN, q=True, loaded=True):
        cmds.unloadPlugin(PLUGIN, force=True)
    shutil.copy2(PLUGIN_SRC, plugin_dst)
    cmds.loadPlugin(plugin_dst)
    cmds.pluginInfo(plugin_dst, e=True, autoload=True)
    step(True, "plugin copied and loaded (Auto load on): " + plugin_dst)
except Exception as e:
    step(False, "plugin: %s" % e)


# ----------------------------------------------------------------------------- 2) system Python
def probe(cmd):
    try:
        r = run(cmd + ["-c", "import sys;print('%d.%d|%s' % (sys.version_info[0], sys.version_info[1], sys.executable))"], 20)
        if r.returncode != 0 or "|" not in r.stdout:
            return None
        ver, exe = r.stdout.strip().splitlines()[-1].split("|", 1)
        major, minor = (int(x) for x in ver.split("."))
        return (major, minor), exe
    except Exception:
        return None


candidates = []
if shutil.which("py"):
    candidates.append([shutil.which("py"), "-3"])
for name in ("python", "python3"):
    p = shutil.which(name)
    if p:
        candidates.append([p])
for pattern in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python", "Python3*", "python.exe"),
                r"C:\Program Files\Python3*\python.exe",
                r"C:\Python3*\python.exe"):
    candidates += [[p] for p in glob.glob(pattern)]

found = {}
for c in candidates:
    if any(bad in c[0] for bad in ("Autodesk", "mayapy", "WindowsApps")):
        continue
    res = probe(c)
    if res and res[0] >= (3, 10) and "Autodesk" not in res[1]:
        found[res[1]] = res[0]

python_exe = None
if found:
    python_exe = max(found, key=lambda k: found[k])
    step(True, "Python %d.%d found: %s" % (found[python_exe] + (python_exe,)))
else:
    step(False, "no Python 3.10+ found. Install Python 3.12 from python.org "
                "(tick 'Add python.exe to PATH'), then run this installer again.")

# ----------------------------------------------------------------------------- 3) venv + requirements
venv_ok = False
if python_exe:
    try:
        if not os.path.isfile(VENV_PY):
            print("[Claude bridge install] creating the virtual environment...")
            r = run([python_exe, "-m", "venv", VENV], 300)
            if not os.path.isfile(VENV_PY):
                raise RuntimeError(tail(r))
        print("[Claude bridge install] installing requirements (may take a minute)...")
        r = run([VENV_PY, "-m", "pip", "install", "--upgrade", "-r", REQUIREMENTS], 900)
        r2 = run([VENV_PY, "-c", "import mcp.server.fastmcp"], 60)
        venv_ok = r2.returncode == 0
        step(venv_ok, "requirements installed in " + VENV if venv_ok
             else "pip install failed:\n" + tail(r) + "\n" + tail(r2))
    except Exception as e:
        step(False, "virtual environment: %s" % e)

# ----------------------------------------------------------------------------- 4) Claude Desktop config
if venv_ok:
    config_paths = [os.path.join(os.environ.get("APPDATA", ""), "Claude", "claude_desktop_config.json")]
    for pkg in glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages", "*Claude*")):
        config_paths.append(os.path.join(pkg, "LocalCache", "Roaming", "Claude", "claude_desktop_config.json"))
    for cfg in config_paths:
        try:
            os.makedirs(os.path.dirname(cfg), exist_ok=True)
            data = {}
            if os.path.isfile(cfg):
                shutil.copy2(cfg, cfg + ".bak_%s" % time.strftime("%Y%m%d_%H%M%S"))
                with open(cfg, encoding="utf-8") as f:
                    txt = f.read().strip()
                data = json.loads(txt) if txt else {}
            data.setdefault("mcpServers", {})["maya"] = {
                "command": VENV_PY.replace("\\", "/"),
                "args": [SERVER],
            }
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            step(True, "Claude Desktop config updated: " + cfg)
        except Exception as e:
            step(False, "Claude Desktop config (%s): %s" % (cfg, e))

# ----------------------------------------------------------------------------- 5) check
try:
    with socket.create_connection(("127.0.0.1", PORT), timeout=3):
        pass
    step(True, "Maya is listening on port %d" % PORT)
except Exception as e:
    step(False, "Maya is not listening on port %d: %s" % (PORT, e))

token = os.path.join(os.path.expanduser("~"), ".claude_maya_bridge", "token")
step(os.path.isfile(token), "security token present" if os.path.isfile(token) else "security token missing")

print("\n" + "=" * 70)
print("INSTALL SUMMARY")
for line in REPORT:
    print("  " + line)
if all(l.startswith("OK") for l in REPORT):
    print("\nAll set. Last step: fully QUIT Claude Desktop (right-click its tray icon > Quit),")
    print("start it again, then ask it: 'ping Maya'.")
else:
    print("\nSome steps failed: see the messages above.")
print("=" * 70)
