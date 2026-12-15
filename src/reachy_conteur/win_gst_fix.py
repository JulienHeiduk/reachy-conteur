"""Correctif Windows : rend visibles toutes les DLL GStreamer installées par pip.

Sans lui, le module WebRTC de GStreamer (gstwebrtc.dll) ne trouve pas ses dépendances et le son
ne peut pas être envoyé à un Reachy Mini Wireless. À importer avant `reachy_mini`.
"""

import glob
import logging
import os
import site
import sys

# Fait taire les journaux techniques de GStreamer et du SDK, qui se mêlent à la conversation.
os.environ.setdefault("GST_DEBUG", "0")
logging.basicConfig(level=logging.WARNING)
logging.getLogger("reachy_mini").setLevel(logging.CRITICAL)

if sys.platform == "win32":
    for _sp in site.getsitepackages():
        for _dir in sorted({os.path.dirname(f) for f in glob.glob(os.path.join(_sp, "gstreamer*", "**", "*.dll"), recursive=True)}):
            os.environ["PATH"] = _dir + os.pathsep + os.environ["PATH"]
            os.add_dll_directory(_dir)
