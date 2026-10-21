import pytest
from app.log_processor import LogProcessor

def test_strips_ansi_codes():
    log = "[31m[ERROR][0m Something failed"
    result = LogProcessor.clean_log(log)
    assert "[ERROR] Something failed" in result
    assert "[31m" not in result

def test_strips_timestamps():
    log = "2023-10-27T10:00:00.123Z [INFO] Started\n[2023-10-27 10:00:01] [ERROR] Failed"
    result = LogProcessor.clean_log(log)
    assert "[INFO] Started" in result
    assert "[ERROR] Failed" in result

def test_strips_jenkins_pipeline_noise():
    log = "[Pipeline] node\n[Pipeline] {\nStarted by user admin\n[ERROR] Actual error"
    result = LogProcessor.clean_log(log)
    assert "[Pipeline] node" not in result
    assert "Started by user" not in result
    assert "[ERROR] Actual error" in result

def test_extract_key_lines_finds_errors():
    log = "INFO: init\nINFO: running\nERROR: compilation failed\nINFO: done"
    result = LogProcessor.extract_key_lines(log)
    assert "ERROR: compilation failed" in result

def test_extract_key_lines_includes_context():
    log = "line 1\nline 2\nERROR: bad\nline 4\nline 5"
    result = LogProcessor.extract_key_lines(log, context_lines=1)
    assert "line 2" in result
    assert "ERROR: bad" in result
    assert "line 4" in result
    assert "line 1" not in result
    assert "line 5" not in result

def test_truncation_under_limit():
    log = "line 1\nline 2"
    result = LogProcessor.truncate_log(log, max_length=100)
    assert result == log

def test_truncation_over_limit():
    log = "a" * 1000
    result = LogProcessor.truncate_log(log, max_length=100)
    assert len(result) <= 100
    assert "...[TRUNCATED]..." in result

def test_truncation_keeps_tail():
    log = "head\n" + "middle\n" * 100 + "tail"
    result = LogProcessor.truncate_log(log, max_length=50)
    assert "tail" in result

def test_process_full_pipeline():
    log = "[Pipeline] start\n[31m[ERROR][0m error here\n" + "noise\n" * 1000 + "end"
    result = LogProcessor.process(log, max_length=100)
    assert "[ERROR] error here" in result
    assert "end" in result
    assert len(result) <= 100

def test_empty_log():
    assert LogProcessor.process("") == ""

def test_log_with_only_noise():
    log = "[Pipeline] start\n[Pipeline] end"
    assert LogProcessor.process(log) == ""
