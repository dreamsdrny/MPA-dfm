"""State transitions for the Qt workbench. UI supplies prompts and threads.

The controller is the only writer of :class:`WorkbenchState`; QtWorkbench
keeps legacy attribute names as delegating properties, so behaviour and tests
stay identical. Every transition returns or compares generation tokens so the
window can reject stale background callbacks without scattering manual guards.
"""
from src.ui.qt_state import Phase, WorkbenchState, brd_replacement_candidate

__all__ = ["WorkbenchController", "brd_replacement_candidate"]


class WorkbenchController:
    def __init__(self, state=None):
        self.state = state if state is not None else WorkbenchState()

    # ── 导入生命周期 ──────────────────────────────────────────────
    def begin_import(self):
        """Open a new import transaction; returns the generation token."""
        self.state.import_generation += 1
        self.state.phase = Phase.IMPORTING
        return self.state.import_generation

    def import_stale(self, token):
        return token != self.state.import_generation

    def _source_phase(self):
        return Phase.IMPORTED if self.state.primary is not None else Phase.EMPTY

    def finish_import(self, token):
        """End an uncommitted import; never disturb a newer transaction."""
        if self.import_stale(token):
            return False
        self.state.phase = self._source_phase()
        return True

    def commit_batch(self, batch):
        """Commit a planned multi-source batch as the active source set."""
        state = self.state
        state.primary = batch["primary"]
        state.supplements = list(batch["supplements"])
        state.bom = batch["bom"]
        state.batch_mode = True
        state.phase = Phase.IMPORTED

    def commit_primary(self, record):
        self.state.primary = record
        self.state.phase = Phase.IMPORTED

    def reset_source_set(self):
        """Clear the whole source set and every derived result/setting."""
        state = self.state
        state.primary = None
        state.supplements = []
        state.bom = None
        state.stackup = None
        state.options = {}
        state.batch_mode = False
        state.import_generation += 1
        state.phase = Phase.EMPTY
        self.invalidate_result()

    def clear_supplements(self):
        """Supplements belong to the current primary; clearing keeps both."""
        self.state.supplements = []

    # ── 附属输入（不改变主来源身份） ──────────────────────────────
    def set_bom(self, record):
        self.state.bom = record

    def set_stackup(self, payload):
        self.state.stackup = payload

    def set_options(self, options):
        self.state.options = options

    def set_brd_settings(self, settings):
        self.state.brd_settings = settings

    # ── 分析生命周期 ──────────────────────────────────────────────
    def invalidate_result(self):
        """Bump the result generation and drop every derived result."""
        state = self.state
        state.revision += 1
        state.result = None
        state.smt_result = None
        state.smt_design = {}
        state.model = None
        state.view_models = []
        if state.phase is not Phase.IMPORTING:
            state.phase = self._source_phase()

    def mark_analyzing(self):
        self.state.phase = Phase.ANALYZING

    def analysis_stale(self, token):
        return token != self.state.revision

    def finish_analysis(self, token):
        """Restore the source phase after failure/cancellation, not success."""
        if self.analysis_stale(token):
            return False
        self.state.phase = self._source_phase()
        return True

    def accept_payload(self, payload):
        """Store an analysis payload as the current valid results."""
        state = self.state
        state.result = payload.get("result")
        state.smt_result = payload.get("smt")
        state.smt_design = payload.get("smt_design", {})
        state.model = payload.get("model")
        state.view_models = payload.get("models") or (
            [dict(label="当前分析来源", model=state.model)] if state.model else [])
        state.phase = Phase.ANALYZED
        return state.result or state.smt_result
