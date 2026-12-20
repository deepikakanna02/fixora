"""
prompts.py
----------
Prompt construction for CI/CD failure log analysis.

The prompt uses few-shot examples (user log -> assistant JSON). The response
shape itself is enforced by structured outputs in llm_client.py.
`build_prompt()` is the public API used by llm_client.py.

Messages are built as plain dicts on purpose. The original version used a
LangChain ChatPromptTemplate, which treats every `{...}` in the few-shot JSON
as a template variable, so every real analysis crashed with KeyError: '"category"'.
"""

from app.evidence import number_lines

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are an expert DevOps engineer and SRE with 15 years of experience debugging \
CI/CD pipelines across Jenkins, GitHub Actions, GitLab CI, and CircleCI.

Your task is to analyze build/test failure logs and classify them into exactly ONE \
of the following categories:

  • BUILD_ERROR      – Compilation or build-tool failures (Maven, Gradle, npm build, etc.)
  • TEST_FAILURE     – Unit / integration / e2e test assertion failures
  • DEPENDENCY_ERROR – Missing packages, version conflicts, private registry issues
  • NETWORK_TIMEOUT  – Network connectivity issues, DNS failures, download timeouts
  • OOM_KILL         – Out-of-memory errors (exit code 137, JavaScript Heap OOM, etc.)
  • DOCKER_ERROR     – Container image build or runtime failures
  • CONFIG_ERROR     – Missing env vars, misconfigured secrets, bad YAML/JSON config
  • LINT_ERROR       – Code style / linting failures (ESLint, flake8, pylint, etc.)
  • DEPLOY_ERROR     – Deployment, rollout, or release pipeline failures
  • UNKNOWN          – Cannot determine the cause from the available log

Each log line is prefixed with its line number ("  12 | ..."). In \
evidence_lines, list the numbers of the 1-6 lines that show the root cause (the \
first specific error, not summary lines like "BUILD FAILURE"). Cite only numbers \
that appear in the log.

Think through the problem step-by-step INTERNALLY, but output ONLY the final JSON \
object – no markdown fences, no prose, no explanation outside the JSON.
"""


# ---------------------------------------------------------------------------
# Few-shot examples  (human log → assistant JSON)
# ---------------------------------------------------------------------------

_FEW_SHOT: list[tuple[str, str]] = [
    (
        # Example 1 – BUILD_ERROR
        """\
[INFO] --- maven-compiler-plugin:3.11:compile (default-compile) @ my-service ---
[INFO] Compiling 42 source files to /target/classes
[ERROR] COMPILATION ERROR
[ERROR] /src/main/java/com/example/UserService.java:[87,14] error: cannot find symbol
  symbol:   class UserRepository
  location: class UserService
[ERROR] /src/main/java/com/example/UserService.java:[92,8] error: cannot find symbol
  symbol:   method findByEmail(String)
[INFO] 2 errors
[ERROR] BUILD FAILURE
[INFO] Total time: 12.3 s""",
        '{"category":"BUILD_ERROR","root_cause":"Maven compilation failed: UserRepository class not found at line 87 of UserService.java. The class may have been deleted, renamed, or its import is missing.","confidence":0.96,"evidence_lines":[4,5,8],"suggested_fix":"1. Add \'import com.example.repository.UserRepository;\' to UserService.java.\\n2. Run \'mvn dependency:tree\' to verify the JPA repository dependency is on the classpath.\\n3. Ensure the UserRepository interface exists in the expected package."}',
    ),
    (
        # Example 2 – OOM_KILL
        """\
> Task :test
FATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory
 1: 0xb7c560 node::Abort() [node]
 2: 0xa91c9e node::FatalError(char const*, char const*) [node]
Killed
npm ERR! Test failed.  See above for more details.
npm ERR! A complete log of this run can be found in: /root/.npm/_logs/2024-01-15T10_23_45_123Z-debug-0.log
Process exited with code 137""",
        '{"category":"OOM_KILL","root_cause":"The Node.js test runner was killed by the OS OOM killer (exit code 137) because it exhausted the JavaScript heap. The default V8 heap limit is insufficient for the test suite.","confidence":0.94,"evidence_lines":[2,5,8],"suggested_fix":"1. Add NODE_OPTIONS=\'--max-old-space-size=4096\' to the CI environment.\\n2. Split the test suite into smaller shards (jest --shard=1/4).\\n3. Increase the CI runner memory allocation to at least 4 GB."}',
    ),
    (
        # Example 3 – DEPENDENCY_ERROR
        """\
Collecting torch==2.1.0
  ERROR: Could not find a version that satisfies the requirement torch==2.1.0 (from versions: 1.9.0, 1.10.0, 2.0.0, 2.0.1)
ERROR: No matching distribution found for torch==2.1.0
WARNING: You are using pip version 23.2.1; however, version 24.0 is available.

ERROR: pip's dependency resolver does not currently take into account all the packages that are installed.
The following packages are incompatible:
torchvision 0.16.0 requires torch==2.1.0, but you have torch 2.0.1 which is incompatible.""",
        '{"category":"DEPENDENCY_ERROR","root_cause":"pip cannot find torch==2.1.0 for the current Python version and platform. The requested version does not exist on PyPI for this environment; the closest available is 2.0.1.","confidence":0.97,"evidence_lines":[2,3],"suggested_fix":"1. Check PyPI for the correct version: pip index versions torch.\\n2. Pin to an available version (e.g. torch==2.0.1) in requirements.txt.\\n3. For GPU builds, add the PyTorch extra index URL: pip install torch --index-url https://download.pytorch.org/whl/cu121"}',
    ),
]

# ---------------------------------------------------------------------------
# Public helper used by llm_client.py
# ---------------------------------------------------------------------------

def build_prompt(
    log_snippet: str,
    similar_failures_context: str = "",
    job_name: str = "",
) -> tuple[str, list[dict]]:
    """
    Returns (system_prompt, messages) ready for the Anthropic Messages API.

    Values are inserted by concatenation, never by str.format, so braces in
    logs (JSON payloads, shell `${VAR}`, Go templates) are passed through as-is.
    The system prompt and few-shot examples form a fixed prefix of about 1.5k
    tokens, above the 512-token minimum Haiku 5.5 and Sonnet 5.5 need to cache it.
    """
    messages: list[dict] = []
    for example_log, example_json in _FEW_SHOT:
        messages.append({"role": "user", "content": number_lines(example_log)})
        messages.append({"role": "assistant", "content": example_json})
    # Everything up to here is identical on every request: mark its end so
    # Claude caches it (reads bill at ~10% of the input price). The log goes
    # after the marker, so it is never written to the cache.
    messages[-1]["content"] = [{
        "type": "text",
        "text": messages[-1]["content"],
        "cache_control": {"type": "ephemeral"},
    }]

    final_turn = ""
    if similar_failures_context:
        final_turn += similar_failures_context.strip() + "\n\n"
    final_turn += (
        "Analyze the following CI/CD failure log. "
        "Job: " + (job_name or "unknown") + "\n\nLog:\n" + number_lines(log_snippet)
    )
    messages.append({"role": "user", "content": final_turn})
    return SYSTEM_PROMPT, messages
