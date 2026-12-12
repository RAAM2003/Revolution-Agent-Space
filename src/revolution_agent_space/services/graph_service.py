from typing import TypedDict, Any
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph


class AgentState(TypedDict, total=False):
    input: str
    outputs: dict[str, Any]


def compile_graph(spec: dict):
    """Compile the UI's node/edge JSON into a LangGraph graph."""
    nodes = spec.get("nodes", [])
    edges = spec.get("edges", [])
    if not nodes:
        return None
    builder = StateGraph(AgentState)
    ids = {str(node["id"]) for node in nodes if node.get("id")}
    if len(ids) != len(nodes):
        raise ValueError("Every graph node needs a unique id")
    for node in nodes:
        node_id = str(node["id"])
        # LangChain Runnable nodes keep the graph executable and are the extension
        # point for planner, model, document, and user-defined tool nodes.
        builder.add_node(node_id, RunnableLambda(lambda state, key=node_id: {
            **state, "outputs": {**state.get("outputs", {}), key: state.get("input", "")}
        }))
    if not edges:
        builder.add_edge(START, next(iter(ids)))
        builder.add_edge(next(iter(ids)), END)
    else:
        linked = set()
        for edge in edges:
            source, target = edge[0], edge[1]
            if source not in ids or target not in ids:
                raise ValueError(f"Unknown graph edge: {source} → {target}")
            if source not in linked:
                builder.add_edge(START, source)
            builder.add_edge(source, target)
            linked.add(target)
        linked_sources = {edge[0] for edge in edges}
        for node_id in ids - linked_sources:
            builder.add_edge(node_id, END)
    return builder.compile()
