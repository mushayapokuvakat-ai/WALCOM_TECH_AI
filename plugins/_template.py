"""Template for writing a single-file WALCOM plugin.

Copy this file without the leading underscore (e.g. `my_skill.py`) into either
`plugins/` or `%APPDATA%\\WALCOM\\plugins/` and restart WALCOM.
"""
from walcom.plugins import plugin_tool
from walcom.tools.base import Risk, done

PLUGIN_VERSION = "1.0.0"
PLUGIN_DESCRIPTION = "Starter template showing how to add a custom voice tool."


@plugin_tool(
    "hello_plugin_template",
    "Greet the user from a custom plugin.",
    params={"name": {"type": "string", "description": "Person to greet"}},
    risk=Risk.SAFE,
)
def hello_plugin_template(name: str = "friend"):
    return done(f"Hello, {name}! Your custom WALCOM plugin is working.")
