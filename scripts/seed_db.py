#!/usr/bin/env python3
"""Seed the database with synthetic failure records for demo purposes."""

import asyncio
import sys
import os
from datetime import datetime, timedelta, timezone
import random

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.db import init_db, async_session_maker
from app.models import FailureRecord, FailureCategory, Status
from app.llm_client import LLMClient

SYNTHETIC_FAILURES = [
    {
        "job_name": "backend-api/main",
        "build_number": 142,
        "category": "BUILD_ERROR",
        "root_cause": "Maven compilation failed: UserRepository class not found in package com.example.repo.",
        "confidence": 0.95,
        "suggested_fix": "Add the missing import statement: `import com.example.repo.UserRepository;` in Service.java.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 1250,
        "completion_tokens": 180,
        "estimated_cost_usd": 0.00054,
        "cleaned_log_snippet": "[ERROR] COMPILATION ERROR\n[ERROR] /src/main/java/com/example/service/Service.java:[42,8] error: cannot find symbol\n[ERROR]   symbol:   class UserRepository",
    },
    {
        "job_name": "frontend-build/develop",
        "build_number": 890,
        "category": "DEPENDENCY_ERROR",
        "root_cause": "npm install failed due to an unresolved peer dependency for react-router-dom.",
        "confidence": 0.92,
        "suggested_fix": "Update the version of react-router-dom in package.json to match the peer dependency requirements, or use --legacy-peer-deps.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 1500,
        "completion_tokens": 120,
        "estimated_cost_usd": 0.00045,
        "cleaned_log_snippet": "npm ERR! code ERESOLVE\nnpm ERR! ERESOLVE unable to resolve dependency tree\nnpm ERR! Found: react@18.2.0",
    },
    {
        "job_name": "data-pipeline/daily-sync",
        "build_number": 45,
        "category": "TEST_FAILURE",
        "root_cause": "Data extraction test failed: AssertionError: Expected 500 rows, got 498.",
        "confidence": 0.88,
        "suggested_fix": "Investigate the source database for missing records or update the test assertion if the source data has intentionally changed.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 800,
        "completion_tokens": 90,
        "estimated_cost_usd": 0.00028,
        "cleaned_log_snippet": "=================================== FAILURES ===================================\n___ test_data_extraction ___\nE       AssertionError: Expected 500 rows, got 498",
    },
    {
        "job_name": "mobile-app/ios-release",
        "build_number": 210,
        "category": "NETWORK_TIMEOUT",
        "root_cause": "CocoaPods installation timed out while fetching specs from GitHub.",
        "confidence": 0.96,
        "suggested_fix": "Retry the build. If the issue persists, check GitHub status or use a VPN/different network to bypass throttling.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 600,
        "completion_tokens": 65,
        "estimated_cost_usd": 0.00020,
        "cleaned_log_snippet": "[!] Error installing Pods\n[!] /usr/bin/git clone https://github.com/CocoaPods/Specs.git -- ... \nfatal: unable to access 'https://github.com/CocoaPods/Specs.git/': Failed to connect to github.com port 443: Operation timed out",
    },
    {
        "job_name": "k8s-deploy/prod",
        "build_number": 77,
        "category": "DEPLOY_ERROR",
        "root_cause": "Helm upgrade failed: timed out waiting for the condition (Deployment not ready).",
        "confidence": 0.90,
        "suggested_fix": "Check the pod logs for crash loops. Ensure the new image has the correct entrypoint and passes liveness probes.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 1800,
        "completion_tokens": 150,
        "estimated_cost_usd": 0.00065,
        "cleaned_log_snippet": "Error: UPGRADE FAILED: timed out waiting for the condition\nhelm upgrade --install api-service ./charts/api-service",
    },
    {
        "job_name": "backend-api/pr-check",
        "build_number": 901,
        "category": "LINT_ERROR",
        "root_cause": "Flake8 detected multiple styling issues: lines too long and missing docstrings.",
        "confidence": 0.99,
        "suggested_fix": "Run `black` and `ruff` on the changed files locally before pushing to fix formatting issues automatically.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 500,
        "completion_tokens": 70,
        "estimated_cost_usd": 0.00018,
        "cleaned_log_snippet": "./src/main.py:45:80: E501 line too long (85 > 79 characters)\n./src/utils.py:12:1: D103 Missing docstring in public function",
    },
    {
        "job_name": "ml-training-pipeline",
        "build_number": 12,
        "category": "OOM_KILL",
        "root_cause": "The Python process was killed by the OS (OOMKilled) due to exceeding memory limits during matrix multiplication.",
        "confidence": 0.97,
        "suggested_fix": "Increase the memory limit for the container running the ML pipeline, or optimize the training script to process data in smaller batches.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 900,
        "completion_tokens": 110,
        "estimated_cost_usd": 0.00035,
        "cleaned_log_snippet": "Killed\nmake: *** [Makefile:20: train] Error 137",
    },
    {
        "job_name": "auth-service/docker-build",
        "build_number": 333,
        "category": "DOCKER_ERROR",
        "root_cause": "Docker build failed: COPY failed: file not found in build context.",
        "confidence": 0.98,
        "suggested_fix": "Ensure that `config/prod.yaml` exists in the repository and is not excluded by `.dockerignore`.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 400,
        "completion_tokens": 60,
        "estimated_cost_usd": 0.00015,
        "cleaned_log_snippet": "Step 5/10 : COPY config/prod.yaml /app/config/\nCOPY failed: file not found in build context or excluded by .dockerignore: stat config/prod.yaml: file does not exist",
    },
    {
        "job_name": "infra-terraform",
        "build_number": 56,
        "category": "CONFIG_ERROR",
        "root_cause": "Terraform plan failed due to invalid syntax in AWS provider block.",
        "confidence": 0.94,
        "suggested_fix": "Fix the syntax error in `main.tf` line 14: `region = us-east-1` should be `region = \"us-east-1\"`.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 1100,
        "completion_tokens": 85,
        "estimated_cost_usd": 0.00038,
        "cleaned_log_snippet": "Error: Invalid literal value\n\n  on main.tf line 14, in provider \"aws\":\n  14:   region = us-east-1\n\nStrings must be enclosed in quotes.",
    },
    {
        "job_name": "legacy-monolith/nightly",
        "build_number": 9999,
        "category": "UNKNOWN",
        "root_cause": "The build script exited with code 1, but no clear error message was identified in the truncated logs.",
        "confidence": 0.45,
        "suggested_fix": "Review the full build logs manually. Consider adding `set -e` and `set -x` to the bash script for better traceability.",
        "model_used": "claude-haiku-5-5",
        "prompt_tokens": 2000,
        "completion_tokens": 100,
        "estimated_cost_usd": 0.00060,
        "cleaned_log_snippet": "Running post-build tasks...\nDone.\nScript exited with status 1.",
    },
]

async def seed():
    print("Initializing database...")
    await init_db()
    
    print(f"Seeding {len(SYNTHETIC_FAILURES)} failure records...")
    
    async with async_session_maker() as session:
        now = datetime.now(timezone.utc)
        for i, item in enumerate(SYNTHETIC_FAILURES):
            # Spread timestamps over the last 30 days
            days_ago = random.randint(0, 30)
            hours_ago = random.randint(0, 23)
            created_at = now - timedelta(days=days_ago, hours=hours_ago)
            
            record = FailureRecord(
                job_name=item["job_name"],
                build_number=item["build_number"],
                raw_log_url=f"https://jenkins.internal/{item['job_name']}/{item['build_number']}/console",
                status=Status.COMPLETED.value,
                category=FailureCategory(item["category"]).value,
                root_cause=item["root_cause"],
                confidence=item["confidence"],
                suggested_fix=item["suggested_fix"],
                model_used=item["model_used"],
                prompt_tokens=item["prompt_tokens"],
                completion_tokens=item["completion_tokens"],
                # Derived from the price table so demo costs match real pricing.
                estimated_cost_usd=LLMClient.calculate_cost(
                    item["model_used"], item["prompt_tokens"], item["completion_tokens"]
                ),
                cleaned_log_snippet=item["cleaned_log_snippet"],
                timestamp=created_at,
            )
            session.add(record)
            print(f"Added {item['job_name']} build #{item['build_number']}")
            
        await session.commit()
        
    print("Database seeding completed successfully.")

if __name__ == "__main__":
    asyncio.run(seed())
