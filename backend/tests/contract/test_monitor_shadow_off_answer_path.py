"""Turn-end shadow work never holds the reply (2026-10-01).

Measured (eval c04, backend log): at the end of a DER turn the `done` shadow
score took 4.3 s and `on_track` 1.3 s, inline, before synthesis.

RETIRED 2026-11-29 (owner): the `done` and `sufficient` consumers and
monitor_shadow.py with them (nothing scores the Brain's bit any more, so the
three tests that pinned the deferral and the bounded monitor statement went
too). What stays is the one structural pin that is not about them: the kernel
installs no review / depth-route shadow wiring.
"""
from __future__ import annotations

import ast


def test_kernel_wires_off_path_shadows():
    from backend.tests._kernel_source import kernel_tree
    tree = kernel_tree()
    attrs = {
        n.func.attr: n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }
    # (2026-11-10: the review_verdict and depth_route halves went with the
    # retired consumers - neither is consulted at all now; see
    # test_six_consumers_retired_contract. 2026-11-29: the monitor_bool half
    # went with done / sufficient; see test_prediction_consumers_retired_contract.)
    assert "set_shadow_sink" not in attrs and "depth_route" not in attrs
    assert "monitor_bool" not in attrs and "sufficiency_gate" not in attrs
