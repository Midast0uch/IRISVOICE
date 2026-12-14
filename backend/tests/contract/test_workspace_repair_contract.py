

def test_an_unclear_repair_target_is_answered_before_any_plan():
    """Performance (live iris-454-ambig): 38.7 s of a 42.9 s turn went to planning steps
    that could not edit anything. The checker decides an unclear target first."""
    from backend.tests._kernel_source import kernel_function_source

    src = kernel_function_source("process_text_message")
    assert 0 <= src.index("WorkspaceRepair(") < src.index("self._plan_task("), \
        "the unclear-target answer must come before the planner call"


def test_a_repair_node_closes_without_a_self_summary():
    """Performance (live iris-460/462): the closing self-summary took 35-74 s and the repair
    checker owns both the verdict and the reply, so a repair node returns before it."""
    import inspect

    from backend.agent import node_executor as ne

    src = inspect.getsource(ne.run_node)
    assert src.index("repair closed without summary") < src.index("Stop here:")
