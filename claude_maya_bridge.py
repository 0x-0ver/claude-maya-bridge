# -*- coding: utf-8 -*-
"""Claude <-> Maya bridge - Maya plugin.

Opens a small local server (127.0.0.1 only) that receives commands from the MCP server
and runs them on Maya's main thread.

- Protocol: JSON messages prefixed with their length (4 bytes, big-endian)
- Security: listens on localhost only + shared secret token (stored in ~/.claude_maya_bridge/token)
- Each execution is a single undo chunk: one Ctrl+Z undoes everything Claude did in that call
"""
import base64
import contextlib
import io
import json
import os
import secrets
import socketserver
import struct
import tempfile
import threading
import traceback

import maya.api.OpenMaya as om2
import maya.cmds as cmds
import maya.mel as mel
import maya.utils

HOST = "127.0.0.1"
PORT = int(os.environ.get("CLAUDE_MAYA_PORT", "7789"))
TOKEN_DIR = os.path.join(os.path.expanduser("~"), ".claude_maya_bridge")
TOKEN_FILE = os.path.join(TOKEN_DIR, "token")
MAX_OUTPUT = 60000

_server = None
_thread = None
_namespace = {}


def maya_useNewAPI():
    pass


def _log(msg):
    print("[Claude bridge] " + msg)


def _get_token():
    if not os.path.isdir(TOKEN_DIR):
        os.makedirs(TOKEN_DIR)
    if not os.path.isfile(TOKEN_FILE):
        with open(TOKEN_FILE, "w") as f:
            f.write(secrets.token_hex(24))
    with open(TOKEN_FILE) as f:
        return f.read().strip()


def _recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("connection closed")
        data += chunk
    return data


def _recv_msg(sock):
    size = struct.unpack(">I", _recv_exact(sock, 4))[0]
    return json.loads(_recv_exact(sock, size).decode("utf-8"))


def _send_msg(sock, obj):
    data = json.dumps(obj, default=str).encode("utf-8")
    sock.sendall(struct.pack(">I", len(data)) + data)


def _truncate(text):
    if len(text) > MAX_OUTPUT:
        return text[:MAX_OUTPUT] + "\n... (output truncated, %d characters total)" % len(text)
    return text


def _cmd_exec(code):
    if not _namespace:
        _namespace.update({"cmds": cmds, "mel": mel, "om2": om2, "__name__": "__claude__"})
    _namespace.pop("result", None)
    out = io.StringIO()
    cmds.undoInfo(openChunk=True, chunkName="Claude")
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(code, "<claude>", "exec"), _namespace)
        return {"ok": True, "stdout": _truncate(out.getvalue()), "result": _namespace.get("result")}
    except Exception:
        return {"ok": False, "stdout": _truncate(out.getvalue()), "error": traceback.format_exc()}
    finally:
        cmds.undoInfo(closeChunk=True)


def _cmd_scene_info():
    return {"ok": True, "result": {
        "scene": cmds.file(q=True, sn=True) or "(unsaved)",
        "maya_version": cmds.about(version=True),
        "up_axis": cmds.upAxis(q=True, axis=True),
        "units": cmds.currentUnit(q=True, linear=True),
        "time": cmds.currentTime(q=True),
        "range": [cmds.playbackOptions(q=True, min=True), cmds.playbackOptions(q=True, max=True)],
        "selection": cmds.ls(sl=True, long=True) or [],
        "transforms": len(cmds.ls(type="transform") or []),
        "joints": len(cmds.ls(type="joint") or []),
        "meshes": len(cmds.ls(type="mesh", ni=True) or []),
        "skinClusters": len(cmds.ls(type="skinCluster") or []),
        "references": cmds.file(q=True, reference=True) or [],
        "plugins": sorted(cmds.pluginInfo(q=True, listPlugins=True) or []),
    }}


def _cmd_screenshot(width=1280, height=720):
    path = os.path.join(tempfile.gettempdir(), "claude_maya_view.png")
    frame = cmds.currentTime(q=True)
    cmds.playblast(frame=[frame], format="image", compression="png", viewer=False,
                   showOrnaments=True, completeFilename=path, widthHeight=(width, height),
                   percent=100, forceOverwrite=True, offScreen=True)
    with open(path, "rb") as f:
        data = base64.b64encode(f.read()).decode("ascii")
    return {"ok": True, "result": {"png_base64": data, "width": width, "height": height}}


COMMANDS = {
    "ping": lambda **kw: {"ok": True, "result": "pong (Maya %s)" % cmds.about(version=True)},
    "exec": lambda code="", **kw: _cmd_exec(code),
    "scene_info": lambda **kw: _cmd_scene_info(),
    "screenshot": lambda width=1280, height=720, **kw: _cmd_screenshot(width, height),
}


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            msg = _recv_msg(self.request)
            if not secrets.compare_digest(str(msg.get("token", "")), _server.token):
                _send_msg(self.request, {"ok": False, "error": "invalid token"})
                return
            func = COMMANDS.get(msg.get("cmd"))
            if not func:
                _send_msg(self.request, {"ok": False, "error": "unknown command: %s" % msg.get("cmd")})
                return
            args = msg.get("args") or {}
            reply = maya.utils.executeInMainThreadWithResult(lambda: func(**args))
            _send_msg(self.request, reply)
        except Exception:
            try:
                _send_msg(self.request, {"ok": False, "error": traceback.format_exc()})
            except Exception:
                pass


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start():
    global _server, _thread
    if _server:
        _log("already running on port %d" % PORT)
        return
    _server = _Server((HOST, PORT), _Handler)
    _server.token = _get_token()
    _thread = threading.Thread(target=_server.serve_forever, daemon=True)
    _thread.start()
    _log("listening on %s:%d (local only)" % (HOST, PORT))


def stop():
    global _server, _thread
    if _server:
        _server.shutdown()
        _server.server_close()
        _server = None
        _thread = None
        _log("stopped")


def initializePlugin(mobject):
    om2.MFnPlugin(mobject, "Yanis Faida Norville", "1.0")
    try:
        start()
    except OSError as e:
        _log("cannot open port %d: %s" % (PORT, e))


def uninitializePlugin(mobject):
    stop()
