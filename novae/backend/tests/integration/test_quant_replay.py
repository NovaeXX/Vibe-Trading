from datetime import date

from tests.services.test_quant_runtime import make_runtime


def test_same_frozen_inputs_replay_to_same_hash(tmp_path):
    runtime = make_runtime(tmp_path)
    first = runtime.replay(date(2026, 8, 24), date(2026, 8, 25))
    second = runtime.replay(date(2026, 8, 24), date(2026, 8, 25))
    assert first.result_hash == second.result_hash
