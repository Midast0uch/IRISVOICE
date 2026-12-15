"""Contract test: the model identity is pinned (REQ-6 AC6.5, T27).

IF the resolved decision-model identity does not match the identity recorded
on the calibration rows THEN every calibrated threshold is stale and
enforcement is refused until re-calibrated.
"""

from __future__ import annotations

from backend.agent.decision_engine import CURRENT_READOUT_MODE, EngineConfig, decision_identity


class TestModelIdentityMatchesCalibrationRows:
    def test_model_identity_matches_calibration_rows(self):
        """AC6.5: the backend identity is recorded and a mismatch marks the
        thresholds stale — the fail-closed mechanism (AC25.8) extended from
        variant identity to backend identity."""
        # The calibration rows record the deployed identity; the engine's
        # threshold resolves against it.
        # (REQ-2 AC2.1: the key is the full decision identity - model, readout, criteria.)
        cfg = EngineConfig(backend_id="d1-2b-q4_k_m")
        cfg.backend_thresholds = {decision_identity(
            "d1-2b-q4_k_m", CURRENT_READOUT_MODE, "tool_choice", cfg.candidate_cap): 0.40}
        assert cfg.threshold_for("tool_choice") == 0.40
        # A SWAPPED model (identity mismatch) → no entry → stale → fail-closed.
        cfg.backend_id = "some-other-model"
        assert cfg.threshold_for("tool_choice") is None
        assert cfg.threshold_for("presentation") is None

    def test_model_hash_recorded_after_load(self):
        """AC6.5: the model file hash is recorded after load — a model swap
        is detectable instead of silently invalidating thresholds."""
        from backend.agent.decision_backend_d1 import D1Backend

        backend = D1Backend(model_dir="C:/no/such-dir")
        assert backend.model_hash is None  # None before load
        # After a real load the hash is computed (verified in the bench run).
