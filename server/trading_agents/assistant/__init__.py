"""The assistant panel's server side and the tools an LLM may call (docs/ceo-plan.md, work packages 22 and 23).

* tools.py    the tool registry: read tools over the app's services, and propose_directive
* prompt.py   the frozen system prompt
* service.py  `ctx.assistant`: status(), ask() and tools(), a manual tool loop on the Claude API
"""
