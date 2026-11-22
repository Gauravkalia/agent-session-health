"""agent-session-health: see how an AI coding-agent session is behaving.

Layers (each only talks to the one below it through plain data):

    sources/    read a tool's session logs  -> neutral events + model facts
    core        events -> running state -> metrics + hints   (state, metrics)
    frontends/  metrics -> status line, JSON, herdr panel
"""

__version__ = "0.1.0"
