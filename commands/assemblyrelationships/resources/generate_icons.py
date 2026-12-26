#!/usr/bin/env python3
# Copyright (C) Industrial Machine Arts LLC WA, USA - All Rights Reserved
#
# This source code is protected under international copyright law.  All rights
# reserved and protected by the copyright holders.
#
# This file is confidential and only available to authorized individuals with the
# permission of the copyright holders.  If you encounter this file and do not have
# permission, please contact the copyright holders and delete this file.

"""Generate the command icon for Assembly Relationships.

Two components and the relationship between them: a solid block at each corner
and a ring where they meet, the way a joint is drawn in the viewport. The bars
from block to ring say "connected" rather than "near each other".

At 16px one pixel is four design units, so the small variant is redrawn with
its edges on whole pixels, and the ring becomes a solid dot: a hole one pixel
wide fills in with grey.

Only the geometry lives here; the drawing and PNG machinery is shared with the
other icon generators in tools/icons/iconkit.py.  Run this from anywhere:

    python commands/assemblyrelationships/resources/generate_icons.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_KIT_PATH = Path(__file__).resolve().parents[3] / "tools" / "icons" / "iconkit.py"
_spec = importlib.util.spec_from_file_location("pt_iconkit", _KIT_PATH)
kit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kit)


def build_mask(size: int):
    if size <= 16:
        return kit.filled(
            [
                kit.round_box(14, 14, 10, 10, 2),
                kit.round_box(50, 50, 10, 10, 2),
                kit.capsule(16, 16, 48, 48, 3.6),
                kit.round_disc(32, 32, 8),
            ]
        )
    parts = [
        kit.round_box(17, 17, 11, 11, 3),
        kit.round_box(47, 47, 11, 11, 3),
        kit.capsule(22, 22, 42, 42, 3),
        kit.round_disc(32, 32, 10),
    ]
    return kit.filled(parts, holes=[kit.round_disc(32, 32, 4.6)])


def main() -> None:
    kit.render_set(str(Path(__file__).resolve().parent), build_mask, kit.ALL_VARIANTS)


if __name__ == "__main__":
    main()
