"""Related plugin options exposed through one discoverable module."""

from __future__ import annotations

from dronedream_agent_core.plugin_api import PluginDefinition
from dronedream_agent_core.plugins.contracts import (
    PluginCapability,
    PluginManifest,
    PluginPlacement,
    PluginRuntime,
)


def balanced() -> PluginDefinition:
    definition = PluginDefinition(
        manifest=PluginManifest(
            plugin_id="workflow.balanced",
            name="均衡规划流程",
            version="1.0.0",
            description="在规划质量、模型调用次数和响应时间之间保持均衡。",
            publisher="DroneDream",
            runtime=PluginRuntime(
                kind="builtin-python", entrypoint=f"{__name__}:balanced"
            ),
            capabilities=[
                PluginCapability(
                    capability_id="workflow.balanced.policy",
                    kind="workflow-policy",
                    name="均衡规划",
                    description="最多三轮意图审查、五轮规划修复和两轮工具路由。",
                    authority="plan",
                    metadata={
                        "max_intent_rounds": 3,
                        "max_planning_rounds": 5,
                        "plugin_router_rounds": 2,
                        "maximum_plugin_calls": 8,
                        "intent_reviews_per_round": 1,
                        "plan_reviews_per_round": 1,
                    },
                )
            ],
            permissions=["mission.read"],
            default_enabled=True,
            removable=False,
            placement=PluginPlacement(
                category_id="planning",
                category_label="任务规划",
                slot_id="planning.workflow-policy",
                slot_label="规划工作流",
                activation_mode="single",
                scope="mission",
                category_order=20,
                slot_order=20,
                plugin_order=10,
            ),
        )
    )
    return definition


def deliberate() -> PluginDefinition:
    definition = PluginDefinition(
        manifest=PluginManifest(
            plugin_id="workflow.deliberate",
            name="审慎规划流程",
            version="1.0.0",
            description="为复杂室内、载荷和高不确定性任务增加意图与插件路由审查。",
            publisher="DroneDream",
            runtime=PluginRuntime(
                kind="builtin-python", entrypoint=f"{__name__}:deliberate"
            ),
            capabilities=[
                PluginCapability(
                    capability_id="workflow.deliberate.policy",
                    kind="workflow-policy",
                    name="审慎规划",
                    description="最多五轮意图审查、五轮规划修复和三轮工具路由。",
                    authority="plan",
                    metadata={
                        "max_intent_rounds": 5,
                        "max_planning_rounds": 5,
                        "plugin_router_rounds": 3,
                        "maximum_plugin_calls": 12,
                        "intent_reviews_per_round": 2,
                        "plan_reviews_per_round": 2,
                    },
                )
            ],
            permissions=["mission.read"],
            default_enabled=False,
            removable=False,
            placement=PluginPlacement(
                category_id="planning",
                category_label="任务规划",
                slot_id="planning.workflow-policy",
                slot_label="规划工作流",
                activation_mode="single",
                scope="mission",
                category_order=20,
                slot_order=20,
                plugin_order=20,
            ),
        )
    )
    return definition


def _definition(
    *,
    plugin_id: str,
    name: str,
    description: str,
    order: int,
    metadata: dict[str, int],
) -> PluginDefinition:
    definition = PluginDefinition(
        manifest=PluginManifest(
            plugin_id=plugin_id,
            name=name,
            version="1.0.0",
            description=description,
            publisher="DroneDream",
            runtime=PluginRuntime(
                kind="builtin-python", entrypoint=f"{__name__}:variants"
            ),
            capabilities=[
                PluginCapability(
                    capability_id=f"{plugin_id}.policy",
                    kind="workflow-policy",
                    name=name,
                    description=description,
                    authority="plan",
                    metadata=metadata,
                )
            ],
            permissions=["mission.read"],
            default_enabled=False,
            removable=False,
            placement=PluginPlacement(
                category_id="planning",
                category_label="任务规划",
                slot_id="planning.workflow-policy",
                slot_label="规划工作流",
                activation_mode="single",
                scope="mission",
                failure_mode="fail-closed",
                category_order=40,
                slot_order=20,
                plugin_order=order,
            ),
        )
    )
    return definition


# 功能：
#   提供低调用量预览与高审查密度委员会两种方案，均不移除必需安全检查。
# 输入：
#   无。
# 输出：
#   definitions：默认未启用的两个替代工作流定义。
def variants() -> list[PluginDefinition]:
    definitions = [
        _definition(
            plugin_id="workflow.fast-preview",
            name="快速计划预览",
            description="以较少模型调用快速形成可供用户修改的初版计划，安全门保持不变。",
            order=30,
            metadata={
                "max_intent_rounds": 2,
                "max_planning_rounds": 2,
                "plugin_router_rounds": 1,
                "maximum_plugin_calls": 4,
                # Rapid preview keeps the three generative stages, while the
                # fixed Core validates intent bindings, graph dependencies,
                # route clearance, track export, and execution evidence.
                "intent_reviews_per_round": 0,
                "plan_reviews_per_round": 0,
            },
        ),
        _definition(
            plugin_id="workflow.committee-review",
            name="委员会审查流程",
            description="每轮执行三次独立意图与计划审查，全部接受后才生成可确认计划。",
            order=40,
            metadata={
                "max_intent_rounds": 5,
                "max_planning_rounds": 5,
                "plugin_router_rounds": 3,
                "maximum_plugin_calls": 16,
                "intent_reviews_per_round": 3,
                "plan_reviews_per_round": 3,
            },
        ),
    ]
    return definitions


def plugin_definitions() -> list[PluginDefinition]:
    return [balanced(), deliberate(), *variants()]
