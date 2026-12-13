# -*- coding: utf-8 -*-
"""Claude <-> Maya bridge - MCP server.

Started by Claude Desktop or Claude Code. Exposes tools that talk to the
claude_maya_bridge.py plugin loaded in Maya (127.0.0.1, shared token).

Requirements: Python 3.10+  ->  pip install -r requirements.txt
"""
import base64
import json
import os
import socket
import struct

from mcp.server.fastmcp import FastMCP, Image

HOST = "127.0.0.1"
PORT = int(os.environ.get("CLAUDE_MAYA_PORT", "7789"))
TOKEN_FILE = os.path.join(os.path.expanduser("~"), ".claude_maya_bridge", "token")
TIMEOUT = float(os.environ.get("CLAUDE_MAYA_TIMEOUT", "300"))

mcp = FastMCP("maya")


def _recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("connection closed by Maya")
        data += chunk
    return data


def _call(cmd, **args):
    if not os.path.isfile(TOKEN_FILE):
        raise RuntimeError("Token not found: load the claude_maya_bridge plugin in Maya first.")
    with open(TOKEN_FILE) as f:
        token = f.read().strip()
    payload = json.dumps({"token": token, "cmd": cmd, "args": args}).encode("utf-8")
    try:
        with socket.create_connection((HOST, PORT), timeout=TIMEOUT) as s:
            s.sendall(struct.pack(">I", len(payload)) + payload)
            size = struct.unpack(">I", _recv_exact(s, 4))[0]
            return json.loads(_recv_exact(s, size).decode("utf-8"))
    except ConnectionRefusedError:
        raise RuntimeError("Maya is not answering on port %d: check that the plugin is loaded." % PORT)


def _format(reply):
    parts = []
    if reply.get("stdout"):
        parts.append("--- output ---\n" + reply["stdout"])
    if reply.get("result") is not None:
        parts.append("--- result ---\n" + json.dumps(reply["result"], indent=2, default=str))
    if not reply.get("ok"):
        parts.append("--- ERROR ---\n" + str(reply.get("error")))
    return "\n".join(parts) or ("OK" if reply.get("ok") else "Failed with no message")


@mcp.tool()
def maya_ping() -> str:
    """Check that Maya is connected and return its version."""
    return _format(_call("ping"))


@mcp.tool()
def maya_execute_python(code: str) -> str:
    """Run Python code inside Maya (main thread, single undo chunk).

    `cmds`, `mel` and `om2` (maya.api.OpenMaya) are already imported. Variables persist
    between calls. To return a structured value, assign it to the variable `result`
    (it must be JSON-serializable). print() output is returned.
    """
    return _format(_call("exec", code=code))


@mcp.tool()
def maya_scene_info() -> str:
    """Summary of the open Maya scene: file, version, units, selection, counts, references, plugins."""
    return _format(_call("scene_info"))


@mcp.tool()
def maya_get_selection() -> str:
    """Return the current selection (long names) with each node's type."""
    code = ("sel = cmds.ls(sl=True, long=True) or []\n"
            "result = [{'node': n, 'type': cmds.nodeType(n)} for n in sel]")
    return _format(_call("exec", code=code))


@mcp.tool()
def maya_inspect_node(node: str) -> str:
    """Detailed info on a node: type, parent, children, world matrix, custom attributes,
    incoming and outgoing connections."""
    code = (
        "n = %r\n"
        "res = {'exists': cmds.objExists(n)}\n"
        "if res['exists']:\n"
        "    res['type'] = cmds.nodeType(n)\n"
        "    if cmds.objectType(n, isAType='dagNode'):\n"
        "        res['parent'] = (cmds.listRelatives(n, p=True, f=True) or [None])[0]\n"
        "        res['children'] = cmds.listRelatives(n, c=True, f=True) or []\n"
        "        if cmds.objectType(n, isAType='transform'):\n"
        "            res['world_matrix'] = cmds.xform(n, q=True, ws=True, m=True)\n"
        "            res['translate'] = cmds.getAttr(n + '.t')[0]\n"
        "            res['rotate'] = cmds.getAttr(n + '.r')[0]\n"
        "            res['scale'] = cmds.getAttr(n + '.s')[0]\n"
        "    vals = {}\n"
        "    for a in cmds.listAttr(n, ud=True) or []:\n"
        "        try:\n"
        "            vals[a] = cmds.getAttr(n + '.' + a)\n"
        "        except Exception:\n"
        "            vals[a] = '?'\n"
        "    res['user_attributes'] = vals\n"
        "    inc = cmds.listConnections(n, c=True, p=True, s=True, d=False) or []\n"
        "    out = cmds.listConnections(n, c=True, p=True, s=False, d=True) or []\n"
        "    res['incoming'] = list(zip(inc[1::2], inc[0::2]))[:200]\n"
        "    res['outgoing'] = list(zip(out[0::2], out[1::2]))[:200]\n"
        "result = res\n" % node)
    return _format(_call("exec", code=code))


@mcp.tool()
def maya_list_nodes(pattern: str = "*", node_type: str = "", limit: int = 500) -> str:
    """List nodes matching a pattern (e.g. 'arm_L0_*') and optionally a type
    (e.g. 'joint', 'transform', 'skinCluster')."""
    code = ("kw = {'long': True}\n"
            "if %r: kw['type'] = %r\n"
            "nodes = cmds.ls(%r, **kw) or []\n"
            "result = {'count': len(nodes), 'nodes': nodes[:%d]}\n"
            % (node_type, node_type, pattern, int(limit)))
    return _format(_call("exec", code=code))


@mcp.tool()
def maya_viewport_screenshot(width: int = 1280, height: int = 720) -> Image:
    """Capture Maya's active viewport (single-frame playblast) to see the scene."""
    reply = _call("screenshot", width=width, height=height)
    if not reply.get("ok"):
        raise RuntimeError(str(reply.get("error")))
    return Image(data=base64.b64decode(reply["result"]["png_base64"]), format="png")


if __name__ == "__main__":
    mcp.run()
