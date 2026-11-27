# QIDI Auto Z-Offset support: picks the implementation matching Klipper's probe API
#
# Copyright (C) 2024  Joe Maples <joe@maples.dev>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Klipper commit 21ad5d82 (2026-05-25) renamed probe.ProbeSessionHelper to
# probe.SampleAveragingHelper and changed how probe sessions work. Only this file is
# symlinked into klippy/extras/, so the implementations are loaded from next to the
# real file.

import importlib.util
import os
import sys

from . import probe

if hasattr(probe, "SampleAveragingHelper"):
    _IMPL = "auto_z_offset_new"
elif hasattr(probe, "ProbeSessionHelper"):
    _IMPL = "auto_z_offset_legacy"
else:
    _IMPL = None


def _load_impl():
    name = "%s.%s" % (__package__, _IMPL)
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(
        os.path.dirname(os.path.realpath(__file__)), _IMPL + ".py"
    )
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def load_config(config):
    if _IMPL is None:
        raise config.error(
            "auto_z_offset: unsupported Klipper probe API (neither "
            "SampleAveragingHelper nor ProbeSessionHelper found in extras.probe)"
        )
    return _load_impl().load_config(config)
