from runner import run_tests
from strategy import verify_results


def test_parameter_ids_with_separators_and_long_names_survive(tmp_path):
    test = tmp_path / "test_cases.py"
    code = 'import pytest\n@pytest.mark.parametrize("x",[1],ids=["prefix - long]"+"a"*110])\ndef test_value(x):\n    assert x == '
    test.write_text(code + "20\n")
    before = run_tests(tmp_path, False)
    test.write_text(code + "1\n")
    after = run_tests(tmp_path, False)
    assert before["failed"] == after["passed_ids"] and len(before["failed"][0]) > 110
    assert verify_results(before, after)


def test_skip_and_error_markers(tmp_path):
    test = tmp_path / "test_cases.py"
    test.write_text("import pytest\ndef test_a(): pytest.skip()\ndef test_b(): pass\n")
    assert run_tests(tmp_path, False)["skipped"]
    test.write_text("def test_a(missing_fixture): pass\ndef test_b(): pass\n")
    assert run_tests(tmp_path, False)["status"] == "error"
