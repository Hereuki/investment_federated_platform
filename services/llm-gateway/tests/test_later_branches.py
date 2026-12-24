"""Cases of later branches, written now and expected to fail until then (delivery plan,
section 1: "cases that depend on a later branch are marked expected to fail").

No case of the gateway waits for a later branch any more:

- LLM-32 and contract case 20 (the llama.cpp route) moved to test_llama.py in branch 28
  feat/access-local-model.
- The hosted cases (LLM-20 to LLM-30, contract cases 2, 14, 15, 16) were here until branch 29;
  they run now in test_hosted.py against the real llm-egress and fake-anthropic. LLM-31 (from
  local-llm's network nothing but the gateway is reachable) is a stack case: it runs in
  checks/hosted_stack_check.sh.
"""
