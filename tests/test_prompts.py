from app.prompts import build_prompt, SYSTEM_PROMPT


def test_build_prompt_does_not_crash_on_few_shot_json():
    # Regression for the production bug: LangChain read the `{...}` in the
    # few-shot JSON as template variables -> KeyError: '"category"'.
    system, messages = build_prompt("ERROR: boom", job_name="api/main")
    assert system == SYSTEM_PROMPT
    assert messages[-1]["role"] == "user"
    assert "api/main" in messages[-1]["content"]


def test_braces_in_logs_are_passed_through():
    log = 'deploy failed: {"error": "x"} ${HOME} {{ .Values.image }}'
    _, messages = build_prompt(log)
    assert log in messages[-1]["content"]


def test_roles_alternate_and_end_with_user():
    _, messages = build_prompt("log", similar_failures_context="Similar past failures:\n- X")
    roles = [m["role"] for m in messages]
    assert roles[0] == "user" and roles[-1] == "user"
    assert all(a != b for a, b in zip(roles, roles[1:], strict=False))
    assert messages[-1]["content"].startswith("Similar past failures")
