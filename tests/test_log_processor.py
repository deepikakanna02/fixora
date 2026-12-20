from app.log_processor import LogProcessor, TRUNCATION_MARKER

ESC = "\x1b"


def test_strips_ansi_codes():
    log = f"{ESC}[31m[ERROR]{ESC}[0m Something failed"
    result = LogProcessor.clean(log)
    assert "[ERROR] Something failed" in result
    assert ESC not in result


def test_strips_timestamps():
    log = "2023-10-27T10:00:00.123Z [INFO] Started\n[2023-10-27 10:00:01] [ERROR] Failed"
    result = LogProcessor.clean(log)
    assert result.splitlines() == ["[INFO] Started", "[ERROR] Failed"]


def test_strips_iso_timestamps_without_fraction():
    # Regression: the old regex required fractional seconds.
    assert LogProcessor.clean("2023-10-27T10:00:00Z npm ERR! boom") == "npm ERR! boom"


def test_strips_jenkins_pipeline_noise():
    log = "[Pipeline] node\n[Pipeline] {\nStarted by user admin\n[ERROR] Actual error"
    result = LogProcessor.clean(log)
    assert "[Pipeline]" not in result
    assert "Started by user" not in result
    assert "[ERROR] Actual error" in result


def test_extract_key_lines_finds_errors():
    log = "INFO: init\nINFO: running\nERROR: compilation failed\nINFO: done"
    assert "ERROR: compilation failed" in LogProcessor.extract_key_lines(log)


def test_extract_key_lines_includes_context():
    log = "line 1\nline 2\nERROR: bad\nline 4\nline 5"
    result = LogProcessor.extract_key_lines(log, context_lines=1).splitlines()
    assert result == ["line 2", "ERROR: bad", "line 4"]


def test_extract_key_lines_keeps_repeated_lines_in_separate_regions():
    # Regression: a set-based dedup dropped the second occurrence.
    log = "\n".join(["ERROR: retrying"] + ["ok"] * 10 + ["ERROR: retrying"])
    result = LogProcessor.extract_key_lines(log, context_lines=0).splitlines()
    assert result == ["ERROR: retrying", "---", "ERROR: retrying"]


def test_truncation_under_limit():
    log = "line 1\nline 2"
    assert LogProcessor.truncate(log, max_chars=100) == log


def test_truncation_over_limit_never_exceeds_limit():
    # Regression: the marker used to be added on top of the budget.
    result = LogProcessor.truncate("a" * 1000, max_chars=100)
    assert len(result) <= 100
    assert TRUNCATION_MARKER in result


def test_truncation_keeps_tail():
    log = "head\n" + "middle\n" * 100 + "tail"
    assert LogProcessor.truncate(log, max_chars=50).endswith("tail")


def test_process_short_log_is_sent_whole():
    log = "step 1\nstep 2\nERROR: boom\nstep 4"
    assert LogProcessor.process(log) == log


def test_process_long_log_keeps_early_error():
    # Regression: a short error region near the top of a long log fell back
    # to "whole log, keep the tail", which dropped the error entirely.
    log = "ERROR: the real cause\n" + "noise\n" * 20000 + "end"
    result = LogProcessor.process(log, max_tokens=100)
    assert "ERROR: the real cause" in result
    assert len(result) <= 400


def test_process_works_on_instance_and_class():
    assert LogProcessor().process("x") == LogProcessor.process("x") == "x"


def test_empty_log():
    assert LogProcessor.process("") == ""


def test_log_with_only_noise():
    assert LogProcessor.process("[Pipeline] start\n[Pipeline] end") == ""
