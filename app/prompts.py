"""
prompts.py
----------
LangChain prompt template for CI/CD failure log analysis.

The prompt uses few-shot examples (human log → assistant JSON) and asks Claude
to reason internally but output ONLY the final structured JSON.
`build_prompt()` is the public API used by llm_client.py.
"""

from langchain_core.prompts import ChatPromptTemplate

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
        '{"category":"BUILD_ERROR","root_cause":"Maven compilation failed: UserRepository class not found at line 87 of UserService.java. The class may have been deleted, renamed, or its import is missing.","confidence":0.96,"suggested_fix":"1. Add \'import com.example.repository.UserRepository;\' to UserService.java.\\n2. Run \'mvn dependency:tree\' to verify the JPA repository dependency is on the classpath.\\n3. Ensure the UserRepository interface exists in the expected package."}',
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
        '{"category":"OOM_KILL","root_cause":"The Node.js test runner was killed by the OS OOM killer (exit code 137) because it exhausted the JavaScript heap. The default V8 heap limit is insufficient for the test suite.","confidence":0.94,"suggested_fix":"1. Add NODE_OPTIONS=\'--max-old-space-size=4096\' to the CI environment.\\n2. Split the test suite into smaller shards (jest --shard=1/4).\\n3. Increase the CI runner memory allocation to at least 4 GB."}',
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
        '{"category":"DEPENDENCY_ERROR","root_cause":"pip cannot find torch==2.1.0 for the current Python version and platform. The requested version does not exist on PyPI for this environment; the closest available is 2.0.1.","confidence":0.97,"suggested_fix":"1. Check PyPI for the correct version: pip index versions torch.\\n2. Pin to an available version (e.g. torch==2.0.1) in requirements.txt.\\n3. For GPU builds, add the PyTorch extra index URL: pip install torch --index-url https://download.pytorch.org/whl/cu121"}',
    ),
]

# ---------------------------------------------------------------------------
# Build the ChatPromptTemplate
# ---------------------------------------------------------------------------

def _build_template() -> ChatPromptTemplate:
    """Construct the few-shot ChatPromptTemplate once at import time."""
    messages: list = [("system", SYSTEM_PROMPT)]

    for human_log, assistant_json in _FEW_SHOT:
        messages.append(("human", human_log))
        messages.append(("assistant", assistant_json))

    # Final human turn – placeholders filled by build_prompt()
    messages.append((
        "human",
        "{similar_failures_context}"
        "\n\nAnalyze the following CI/CD failure log. "
        "Job: {job_name}\n\nLog:\n{log}\n\n"
        "Respond with ONLY a JSON object (no markdown, no extra text):",
    ))

    return ChatPromptTemplate.from_messages(messages)


# Module-level template (created once)
failure_analysis_prompt = _build_template()


# ---------------------------------------------------------------------------
# Public helper used by llm_client.py
# ---------------------------------------------------------------------------

def build_prompt(
    log_snippet: str,
    similar_failures_context: str = "",
    job_name: str = "",
) -> tuple[str, list[dict]]:
    """
    Returns (system_prompt_str, messages_list) ready for the Anthropic client.

    The Anthropic Messages API takes `system` as a separate top-level param and
    `messages` as a list of {"role": ..., "content": ...} dicts, so we extract
    those from the LangChain template output here.
    """
    formatted = failure_analysis_prompt.format_messages(
        log=log_snippet,
        similar_failures_context=similar_failures_context or "",
        job_name=job_name or "unknown",
    )

    system_content = ""
    anthropic_messages: list[dict] = []

    for msg in formatted:
        role = msg.type  # "system", "human", "ai"
        if role == "system":
            system_content = msg.content
        elif role == "human":
            anthropic_messages.append({"role": "user", "content": msg.content})
        elif role == "ai":
            anthropic_messages.append({"role": "assistant", "content": msg.content})

    return system_content, anthropic_messages
