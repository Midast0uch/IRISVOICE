"""The sufficiency gate reads what the step did (2026-11-10).

Its gate tested `item.tool`, which a node step never has (since 2026-09-29),
so the gate and its consumer never ran again (last row 2026-09-29). Now: the
gate reads what the step DID (`_step_calls`).

RETIRED 2026-11-29 (owner): the Oracle `sufficient` consumer itself (its row,
its turn-verdict label and the two tests that pinned them). The Brain's
sufficiency bit decides alone; this file keeps the one guard that still
describes the incumbent: the gate that decides WHEN the Brain is asked.

The guard FAILS on the old code: the gate tested item.tool.
"""
from __future__ import annotations


def test_the_gate_reads_what_the_step_did_not_item_tool():
    from backend.tests._kernel_source import kernel_source
    src = kernel_source(encoding="utf-8", errors="replace")
    assert 'if (getattr(item, "tool", None) or "").lower() in self._DER_GATHER_TOOLS:' not in src
    assert "for c in _step_calls(item)):" in src
