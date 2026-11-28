"""Partner technologies, each one switchable and usable on its own.

* ``tavily_standards``: the public source behind each auditing standard a finding cites (Tavily search).
* ``vonage_verify``: a code by SMS before an accusation is released, the four-eyes step (Vonage Verify).
* ``gemini_reader``: reads scans and photos, and argues the innocent explanation (Google Gemini).
* ``gradium_voice``: ask a question aloud and hear the answer (Gradium).

The rules they share are in ``partners/_common.py``.
"""
