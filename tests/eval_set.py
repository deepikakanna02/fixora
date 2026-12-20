"""
Eval harness: measures LLM classification accuracy against known-good samples.
Usage: python -m tests.eval_set [--mock]
--mock: use rule-based mock instead of real LLM (for CI)
"""
import asyncio
import sys
import os
from app.log_processor import LogProcessor
from app.llm_client import LLMClient
from app.models import FailureAnalysis

EVAL_CASES = [
    {
        "id": "maven-compilation",
        "log_file": "tests/sample_logs/maven_build_error.log",
        "expected_category": "BUILD_ERROR",
        "expected_confidence_min": 0.8,
    },
    {
        "id": "pytest-failure",
        "log_file": "tests/sample_logs/pytest_test_failure.log",
        "expected_category": "TEST_FAILURE",
        "expected_confidence_min": 0.8,
    },
    {
        "id": "npm-oom",
        "log_file": "tests/sample_logs/npm_oom_error.log",
        "expected_category": "OOM_KILL",
        "expected_confidence_min": 0.8,
    },
    {
        "id": "docker-build",
        "log_file": "tests/sample_logs/docker_build_error.log",
        # "COPY failed: file not found in build context" is a Docker build
        # failure; the prompt defines DOCKER_ERROR for exactly this case.
        "expected_category": "DOCKER_ERROR",
        "expected_confidence_min": 0.8,
    },
    {
        "id": "network-timeout",
        "log_file": "tests/sample_logs/network_timeout.log",
        "expected_category": "NETWORK_TIMEOUT",
        "expected_confidence_min": 0.8,
    },
    {
        "id": "dependency-error",
        "log_file": "tests/sample_logs/dependency_error.log",
        "expected_category": "DEPENDENCY_ERROR",
        "expected_confidence_min": 0.8,
    }
]

def mock_classify(log: str) -> FailureAnalysis:
    # Simple keyword-based classifier for testing without API
    log_lower = log.lower()
    
    if 'oomkilled' in log_lower or 'exit code 137' in log_lower or 'heap out of memory' in log_lower:
        return FailureAnalysis(category="OOM_KILL", root_cause="OOM", suggested_fix="Increase memory", confidence=0.9, chain_of_thought="")
    if 'failed' in log_lower and 'test' in log_lower or 'assertionerror' in log_lower:
        return FailureAnalysis(category="TEST_FAILURE", root_cause="Test failed", suggested_fix="Fix test", confidence=0.9, chain_of_thought="")
    if 'copy failed' in log_lower or 'dockerfile' in log_lower:
        return FailureAnalysis(category="DOCKER_ERROR", root_cause="Docker build failed", suggested_fix="Fix Dockerfile", confidence=0.9, chain_of_thought="")
    if 'compilation error' in log_lower or 'build failure' in log_lower:
        return FailureAnalysis(category="BUILD_ERROR", root_cause="Build failed", suggested_fix="Fix build", confidence=0.9, chain_of_thought="")
    if 'timeout' in log_lower or 'timed out' in log_lower or 'could not resolve host' in log_lower:
        return FailureAnalysis(category="NETWORK_TIMEOUT", root_cause="Network issue", suggested_fix="Retry", confidence=0.9, chain_of_thought="")
    if 'conflict' in log_lower or 'no matching distribution' in log_lower:
        return FailureAnalysis(category="DEPENDENCY_ERROR", root_cause="Dependency issue", suggested_fix="Update deps", confidence=0.9, chain_of_thought="")
        
    return FailureAnalysis(category="UNKNOWN", root_cause="Unknown", suggested_fix="Unknown", confidence=0.0, chain_of_thought="")

async def run_eval(use_mock: bool = True) -> dict:
    correct = 0
    total = len(EVAL_CASES)
    per_category = {}
    
    client = LLMClient() if not use_mock else None
    
    for case in EVAL_CASES:
        log_path = case["log_file"]
        if not os.path.exists(log_path):
            print(f"Warning: {log_path} not found")
            total -= 1
            continue
            
        with open(log_path, "r", encoding="utf-8") as f:
            raw_log = f.read()
            
        processed_log = LogProcessor.process(raw_log)

        if use_mock:
            analysis = mock_classify(processed_log)
        else:
            analysis, *_ = await client.analyze(processed_log)
            
        expected = case["expected_category"]
        if expected not in per_category:
            per_category[expected] = {"correct": 0, "total": 0}
            
        per_category[expected]["total"] += 1
        
        got = analysis.category.value
        if got == expected:
            correct += 1
            per_category[expected]["correct"] += 1
            print(f"[PASS] {case['id']}: Got {got}")
        else:
            print(f"[FAIL] {case['id']}: Expected {expected}, got {got}")
            
    return {
        "accuracy": correct / total if total > 0 else 0,
        "correct": correct,
        "total": total,
        "per_category": per_category
    }

if __name__ == "__main__":
    use_mock = "--mock" in sys.argv
    result = asyncio.run(run_eval(use_mock=use_mock))
    print(f"Accuracy: {result['accuracy']*100:.1f}% ({result['correct']}/{result['total']})")
