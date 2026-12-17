"""Dynamic manual generator describing the sandbox and MCP tools for the LLM.

Generates clear Python-oriented documentation from SandboxConfig and discovered
MCP tool/resource/prompt schemas so the agent adapts to any MCP server.
"""

from dataclasses import dataclass, field
from typing import Any, Sequence

from src.models import SandboxConfig


@dataclass
class ToolSpec:
    """Normalized representation of an MCP tool schema.

    Attributes:
        name: Tool identifier callable from Python inside the sandbox.
        description: Human-readable summary of what the tool does.
        input_schema: JSON Schema dictionary describing tool parameters.
    """

    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


def _json_type_to_python(prop_schema: dict[str, Any]) -> str:
    """Convert a JSON Schema property type into a Python type hint string.

    Args:
        prop_schema: JSON Schema definition for a single parameter.

    Returns:
        Readable Python type name (e.g., 'str', 'int', 'list', 'Any').
    """
    mapping = {
        "string": "str", "integer": "int", "number": "float",
        "boolean": "bool", "array": "list", "object": "dict",
        "null": "None"
    }
    variants = prop_schema.get("anyOf") or prop_schema.get("oneOf")

    if isinstance(variants, list) and variants:
        parts: list[str] = []
        for sub in variants:
            if isinstance(sub, dict):
                t = _json_type_to_python(sub)
                if t not in parts:
                    parts.append(t)
        return " | ".join(parts) if parts else "Any"
    raw_type = prop_schema.get("type")

    if isinstance(raw_type, list) and raw_type:
        type_list: list[str] = []
        for item in raw_type:
            mapped = mapping.get(str(item), "Any")
            if mapped not in type_list:
                type_list.append(mapped)
        return " | ".join(type_list)

    if isinstance(raw_type, str):
        items = prop_schema.get("items")
        if raw_type == "array" and isinstance(items, dict):
            return f"list[{_json_type_to_python(items)}]"
        else:
            return mapping.get(raw_type, "Any")

    else:
        return "Any"


def format_tool_doc(tool: ToolSpec) -> str:
    """Format a single MCP tool schema as Python function documentation.

    Args:
        tool: Tool specification extracted from an MCP server.

    Returns:
        Formatted Markdown block with Python signature and parameter docs.
    """
    prop: dict[str, dict[str, Any]] = dict(
        tool.input_schema.get("properties", {}))
    req: list[str] = list(tool.input_schema.get("required", []))
    param_parts: list[str] = []
    arg_docs: list[str] = []

    for name, schema in sorted(prop.items(),
                               key=lambda item: item[0] not in req):
        type_py = _json_type_to_python(schema)
        if name in req:
            param_parts.append(f"{name}: {type_py}")
        else:
            def_value = (repr(schema["default"]) if
                         "default" in schema else "None")
            param_parts.append(f"{name}: {type_py} = {def_value}")
        arg_docs.append(
            f"    {name} ({type_py}): {schema.get('description', '')}")

    res = f"def {tool.name}({', '.join(param_parts)}) -> Any:\n"
    if not prop:
        res += f"    '''{tool.description}\n    '''"
    else:
        res += (f"    '''{tool.description}\n    Args:\n")
        for arg in arg_docs:
            res += f"    {arg}\n"
        res += "    '''"
    return res


def generate_sandbox_manual(
    config: SandboxConfig,
    tools: Sequence[ToolSpec] = (),
    resources: Sequence[dict[str, str]] = (),
    prompts: Sequence[dict[str, str]] = (),
) -> str:
    """Build the complete sandbox manual injected into the agent system prompt.

    Args:
        config: Active SandboxConfig defining runtime restrictions.
        tools: Dynamically discovered MCP tool schemas.
        resources: Optional list of MCP resource metadata dicts.
        prompts: Optional list of MCP prompt metadata dicts.

    Returns:
        Markdown-formatted manual string ready for the LLM prompt.
    """
    sections: list[str] = []
    sections.append("# Sandbox manual:\n")

    environment = ""
    environment += "## Config:\n\n### Authorized imports:\n"
    environment += ((", ".join(config.authorized_imports) + "\n") if
                    config.authorized_imports else "none\n")
    environment += "### Allowed directories:\n"
    environment += ((", ".join(config.allowed_directories) + "\n") if
                    config.allowed_directories else "none\n")
    environment += f"### Timeout: {config.max_execution_time_seconds} s\n"
    environment += f"### Max memory usage: {config.max_memory_mb} MB\n"
    environment += "### Network: disabled\n"
    environment += "### Variables you create persist across steps.\n"
    environment += "Use print(...) to display what you want to observe.\n"
    sections.append(environment)

    answer = ""
    answer += ("## Final_answer:\n\n'final_answer(answer: str) -> None'\n"
               "Built into the sandbox (it is not an MCP tool). "
               "You must call it with your final solution "
               "to complete the task.\n")
    sections.append(answer)

    mcp_tools = "## MCP tools available:\n\n"
    if tools:
        mcp_tools += "```python\n"
        for t in tools:
            mcp_tools += (f"{format_tool_doc(t)}\n")
        mcp_tools += "\n```"
    else:
        mcp_tools += "No external MCP tools connected.\n"
    sections.append(mcp_tools)

    if resources:
        res = "## MCP resources metadata:\n\n"
        res += ("Access with read_resource(uri: str) -> str or "
                "list_resources()\n")
        for r in resources:
            for key, value in r.items():
                res += f"- {key}: {value}\n"
            res += "\n"
        sections.append(res)

    if prompts:
        pro = "## MCP prompts metadata:\n\n"
        pro += ("Access with get_prompt(name: str, arguments: dict[str, str] "
                "| None = None) -> str or list_prompts()\n")
        for p in prompts:
            for k_p, k_v in p.items():
                pro += f"- {k_p}: {k_v}\n"
            pro += "\n"
        sections.append(pro)

    return "\n\n".join(sections)
