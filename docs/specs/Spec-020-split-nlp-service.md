# Spec-020 · Split `services/nlp_service.py`

**Status:** Implemented (2026-12-12) · **Day:** Fri Dec 18 · **Owner:** Claude · **Risk:** medium (core chat path)

## Problem
`services/nlp_service.py` is ~2,770 lines: SSRF guard, tool schemas, two personality prompts (~300 lines), telemetry, Jev classification, provider routing, four provider clients, tool execution and text post-processing all live in one file and one `NLPService` class.

## Target layout (behavior unchanged)
```
services/nlp/
  __init__.py          # re-exports NLPService so existing imports keep working
  service.py           # NLPService: __init__, generate_reply, close (thin orchestrator)
  prompts.py           # DALET_PERSONALITY_EN/ES, _get_system_prompt, _format_user_prompt_with_context
  tools.py             # OSU_TOOLS, WEB_TOOLS, OSU_TRIGGER_KEYWORDS, _extract_xml_tool_calls, _execute_* tools
  routing.py           # health checks, _select_provider, circuit breaker, _classify_with_jev
  telemetry.py         # telemetry load/save/sync/record/get
  text.py              # extract_reaction, resolve_custom_emojis, _clean_reply_text, sanitize_prompt_input, _trim_context_smart
  safety.py            # is_safe_public_url, _BLOCKED_HOSTNAMES
  providers/
    deepseek.py  gemini.py  groq.py  openrouter.py
```
`services/nlp_service.py` stays as a 1-line shim (`from services.nlp import *`) for one release, then is removed.

## Approach
1. Move code in small commits, one module at a time, no logic edits in the same commit.
2. Run the full test suite after each move (`test_ai_guardrails`, `test_dsml_and_chatflow`, `test_jev_expansion`, `test_typesafe_and_persona`, `test_web_security` cover this file).
3. Smoke test chat, proactive mode, web search and an osu! tool call on the dev bot.

## Acceptance criteria
- No file in `services/nlp/` over ~600 lines.
- All existing tests pass unchanged (only import paths may change).
- Dev bot chat behaves the same (same provider selection, same tools).
