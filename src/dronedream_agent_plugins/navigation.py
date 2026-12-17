"""Related plugin options exposed through one discoverable module."""

from __future__ import annotations

from dronedream_agent_core.contracts import GraphRoute, RouteQuery
from dronedream_agent_core.navigation import clearance_first_route, shortest_route
from dronedream_agent_core.plugin_api import PluginDefinition, ToolEnvironment
from dronedream_agent_core.plugins.contracts import (
    PluginCapability,
    PluginManifest,
    PluginPlacement,
    PluginRuntime,
)
from dronedream_agent_core.tools import ToolPlugin


def _shortest_tools(environment: ToolEnvironment) -> list[ToolPlugin]:
    """Bind shortest-path search to the selected graph, not a built-in map fallback."""
    return [
        ToolPlugin(
            tool_id="navigation.shortest-route",
            version="1.0.0",
            authority="plan",
            input_type=RouteQuery,
            output_type=GraphRoute,
            handler=lambda query: shortest_route(environment.map_graph, query),
            routing_metadata={
                "algorithm": "dijkstra",
                "objective_profile": "shortest-distance",
                "best_for": ["small or weakly heuristic graphs", "distance-optimal baseline"],
                "tradeoffs": ["may expand many nodes", "topology-bound"],
                "selection_authority": "model",
                "requires_deterministic_validation": True,
            },
        )
    ]


def shortest() -> PluginDefinition:
    """Expose high-level route planning separately from live body-control decisions."""
    return PluginDefinition(
        manifest=PluginManifest(
            plugin_id="navigation.shortest-route",
            name="最短路径",
            version="1.0.0",
            description="在合格三维地图图结构上生成可验证的最短航路。",
            publisher="DroneDream",
            runtime=PluginRuntime(
                kind="builtin-python",
                entrypoint=f"{__name__}:shortest",
            ),
            capabilities=[
                PluginCapability(
                    capability_id="navigation.shortest-route",
                    kind="planner",
                    name="三维最短路径",
                    description="按地图节点和飞行边界计算从起点到目标点的航路。",
                    authority="plan",
                    input_schema=RouteQuery.model_json_schema(),
                    output_schema=GraphRoute.model_json_schema(),
                    metadata={
                        "algorithm": "dijkstra",
                        "objective_profile": "shortest-distance",
                        "selection_authority": "model",
                    },
                )
            ],
            permissions=["asset.read", "mission.read"],
            default_enabled=True,
            removable=False,
            placement=PluginPlacement(
                category_id="planning",
                category_label="任务规划",
                slot_id="planning.route-strategy",
                slot_label="路径策略",
                activation_mode="single",
                scope="mission",
                category_order=20,
                slot_order=10,
                plugin_order=10,
            ),
        ),
        tool_factory=_shortest_tools,
    )


def _clearance_tools(environment: ToolEnvironment) -> list[ToolPlugin]:
    """Bind clearance-biased graph search to the selected mission map."""
    return [
        ToolPlugin(
            tool_id="navigation.clearance-first-route",
            version="1.0.0",
            authority="plan",
            input_type=RouteQuery,
            output_type=GraphRoute,
            handler=lambda query: clearance_first_route(environment.map_graph, query),
            routing_metadata={
                "algorithm": "dijkstra",
                "objective_profile": "clearance-first",
                "best_for": ["narrow corridors", "qualification-sensitive routing"],
                "tradeoffs": ["longer route possible", "topology metadata dependent"],
                "selection_authority": "model",
                "requires_deterministic_validation": True,
            },
        )
    ]


def clearance() -> PluginDefinition:
    """Offer a route-cost strategy; continuous collision checks remain mandatory."""
    return PluginDefinition(
        manifest=PluginManifest(
            plugin_id="navigation.clearance-first-route",
            name="净空优先路径",
            version="1.0.0",
            description="在距离之外提高狭窄路段与未经飞行验证路段的代价，优先选择宽裕航路。",
            publisher="DroneDream",
            runtime=PluginRuntime(
                kind="builtin-python",
                entrypoint=f"{__name__}:clearance",
            ),
            capabilities=[
                PluginCapability(
                    capability_id="navigation.clearance-first-route",
                    kind="planner",
                    name="净空优先路径",
                    description="以净空、验证状态和距离的组合代价生成路径。",
                    authority="plan",
                    input_schema=RouteQuery.model_json_schema(),
                    output_schema=GraphRoute.model_json_schema(),
                    metadata={
                        "algorithm": "dijkstra",
                        "objective_profile": "clearance-first",
                        "selection_authority": "model",
                    },
                )
            ],
            permissions=["asset.read", "mission.read"],
            default_enabled=False,
            removable=False,
            placement=PluginPlacement(
                category_id="planning",
                category_label="任务规划",
                slot_id="planning.route-strategy",
                slot_label="路径策略",
                activation_mode="single",
                scope="mission",
                category_order=20,
                slot_order=10,
                plugin_order=20,
            ),
        ),
        tool_factory=_clearance_tools,
    )


def plugin_definitions() -> list[PluginDefinition]:
    return [shortest(), clearance()]
