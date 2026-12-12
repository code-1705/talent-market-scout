"""The agent as an explicit LangGraph StateGraph. Read this file first.

    load_prefs -> assess_clarity --(unclear)--> clarify [PAUSE] --> assess_clarity
                        |(clear)
                    plan_search -> review_plan [PAUSE] -> scout <-> tools
                                                            |
                                    broaden <--(too few)-- screen --(enough)--> pay_search (more ads that show pay)
                                                                                      |
                                                                                extract_batch x N (parallel, Send)
                                                                                      |
                                                                                gather_market (public data: trend, official pay, skills, developer pool)
                                                                                      |
                     finalize <--(ok)-- verify_brief <-- write_brief <-- compute_stats
                        |                    |(numbers or words wrong, up to 2 rewrites)
                    save_prefs -> END        +--> write_brief
"""

from __future__ import annotations

import inspect
import sqlite3
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from langgraph.store.sqlite import SqliteStore
from pydantic import BaseModel

from scout import schemas
from scout.config import settings
from scout.nodes.analyse import compute_stats, extract_batch, gather_market
from scout.nodes.intake import assess_clarity, clarify, load_prefs, route_after_assess
from scout.nodes.search import broaden, pay_search, plan_search, review_plan, route_after_pay, route_after_screen, route_after_scout, route_after_tools, scout, screen
from scout.nodes.write import finalize, route_after_verify, save_prefs, verify_brief, write_brief
from scout.state import ScoutState
from scout.tools.jobs import TOOLS


def build_graph() -> StateGraph:
    g = StateGraph(ScoutState)
    g.add_node("load_prefs", load_prefs)
    g.add_node("assess_clarity", assess_clarity)
    g.add_node("clarify", clarify)
    g.add_node("plan_search", plan_search)
    g.add_node("review_plan", review_plan)
    g.add_node("scout", scout)
    g.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    g.add_node("screen", screen)
    g.add_node("broaden", broaden)
    g.add_node("pay_search", pay_search)
    g.add_node("extract_batch", extract_batch)
    g.add_node("gather_market", gather_market)
    g.add_node("compute_stats", compute_stats)
    g.add_node("write_brief", write_brief)
    g.add_node("verify_brief", verify_brief)
    g.add_node("finalize", finalize)
    g.add_node("save_prefs", save_prefs)

    g.add_edge(START, "load_prefs")
    g.add_edge("load_prefs", "assess_clarity")
    # Decision 1: is the request clear enough to search?
    g.add_conditional_edges("assess_clarity", route_after_assess, ["clarify", "plan_search"])
    g.add_edge("clarify", "assess_clarity")
    g.add_edge("plan_search", "review_plan")
    g.add_edge("review_plan", "scout")
    g.add_conditional_edges("scout", route_after_scout, ["tools", "screen"])
    g.add_conditional_edges("tools", route_after_tools, ["scout", "screen"])
    # Decision 2: enough relevant postings? If not, broaden (max 2). If yes, look for more ads that show pay
    # (pay figures only), then fan out extraction in parallel.
    g.add_conditional_edges("screen", route_after_screen, ["broaden", "pay_search", "gather_market"])
    g.add_conditional_edges("pay_search", route_after_pay, ["extract_batch", "gather_market"])
    g.add_edge("broaden", "scout")
    g.add_edge("extract_batch", "gather_market")
    g.add_edge("gather_market", "compute_stats")
    g.add_edge("compute_stats", "write_brief")
    g.add_edge("write_brief", "verify_brief")
    # Decision 3: does every number in the draft match the stats table?
    g.add_conditional_edges("verify_brief", route_after_verify, ["write_brief", "finalize"])
    g.add_edge("finalize", "save_prefs")
    g.add_edge("save_prefs", END)
    return g


def _serde() -> JsonPlusSerializer:
    allowed = [("scout.schemas", name) for name, obj in inspect.getmembers(schemas) if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == "scout.schemas"]
    return JsonPlusSerializer(allowed_msgpack_modules=allowed)


def make_app(persistent: bool = True, store: BaseStore | None = None):
    """Compile the graph with a checkpointer (so paused runs resume on the same thread) and a Store
    (long-term memory across runs). persistent=True uses SQLite files so a paused run survives a restart."""
    if persistent:
        d: Path = settings().data_dir
        cp = SqliteSaver(sqlite3.connect(d / "checkpoints.sqlite", check_same_thread=False), serde=_serde())
        if store is None:
            store = SqliteStore(sqlite3.connect(d / "store.sqlite", check_same_thread=False, isolation_level=None))
            store.setup()
    else:
        cp = MemorySaver(serde=_serde())
        store = store or InMemoryStore()
    return build_graph().compile(checkpointer=cp, store=store)


def mermaid() -> str:
    return build_graph().compile().get_graph().draw_mermaid()
