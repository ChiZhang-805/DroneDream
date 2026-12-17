import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { getLiveMap } from "./agentCore";
import { InlineMissionMap } from "./MissionMap";

describe("InlineMissionMap", () => {
  it("uses the running map registration and rejects a different map revision", async () => {
    const digest = "a".repeat(64);
    const registration = { map_id: "campus", map_content_sha256: digest,
      coordinate_frame: "gazebo-enu", width_px: 640, height_px: 400,
      world_to_image: [2, 0, 320, 0, -2, 200] };
    const invoke = vi.fn(async (_command, { request }) => ({
      status: 200, contentType: "application/json",
      bodyBase64: btoa(request.path.endsWith("live-map") ? JSON.stringify(registration) : "pixels"),
    }));
    vi.stubGlobal("__TAURI__", { core: { invoke } });
    try {
      expect(await getLiveMap("thread", "campus", "b".repeat(64))).toBeNull();
      expect(invoke).toHaveBeenCalledTimes(1);
      const image = await getLiveMap("thread", "campus", digest);
      expect(image?.transform).toBe("matrix(0.5 0 0 0.5 -160 -100)");
      expect(invoke.mock.calls.at(-1)?.[1].request.path).toBe(
        "/v1/threads/thread/live-map-image?map_content_sha256=" + digest,
      );
    } finally { vi.unstubAllGlobals(); }
  });

  it("projects a round trip onto the map and places the aircraft from live telemetry", () => {
    const { container } = render(<InlineMissionMap
      chinese
      routePositions={[
        { x: -41, y: -83, z: 1.5 },
        { x: -41, y: -83, z: 35 },
        { x: 0, y: -5, z: 35 },
        { x: 43, y: 55, z: 2 },
        { x: 0, y: -5, z: 35 },
        { x: -41, y: -83, z: 1.5 },
      ]}
      telemetry={{
        schema_version: "dronedream.live-telemetry.v1",
        mode: "simulation",
        coordinate_frame: "gazebo-enu",
        east_m: 4,
        north_m: 12,
        body_heading_deg: 90,
        up_m: 18,
        updated_at_unix_ms: 1,
      }}
      bounds={{ x: 500, y: 500, z: 35 }}
      previewUrl="/assets/maps/images/kumpula-campus-orthophoto.jpg"
    />);

    expect(screen.getByRole("img", { name: "二维任务地图" })).toBeVisible();
    expect(screen.getByText("起点 / 返航")).toBeVisible();
    expect(screen.getByText("中转点")).toBeVisible();
    expect(screen.getByText("终点")).toBeVisible();
    expect(screen.getByText("无人机")).toBeVisible();
    expect(screen.getByText("高度 18.0 m")).toBeVisible();
    expect(container.querySelector(".autonomy-inline-map-route")?.getAttribute("points"))
      .toBe("-41,83 0,5 43,-55 0,5 -41,83");
    expect(container.querySelector(".autonomy-inline-map-aircraft")?.getAttribute("transform"))
      .toBe("translate(4 -12)");
    expect(container.querySelector(".autonomy-inline-map-aircraft path")?.getAttribute("transform"))
      .toBe("rotate(90)");
  });

  it("keeps a position-only marker when an earlier Runtime supplies no attitude", () => {
    const { container } = render(<InlineMissionMap chinese={false} routePositions={[]}
      telemetry={{ schema_version: "dronedream.live-telemetry.v1", mode: "simulation",
        coordinate_frame: "gazebo-enu", east_m: 4, north_m: 12, updated_at_unix_ms: 1 }}
      bounds={{ x: 100, y: 100, z: 20 }} previewUrl={null} />);
    expect(container.querySelector(".autonomy-inline-map-aircraft path")).toBeNull();
    expect(container.querySelector(".autonomy-inline-map-position")).not.toBeNull();
  });

  it("uses the last point as the destination for a one-way route", () => {
    render(<InlineMissionMap
      chinese={false}
      routePositions={[{ x: 1, y: 2, z: 1 }, { x: 40, y: 60, z: 9 }]}
      telemetry={null}
      bounds={{ x: 100, y: 100, z: 20 }}
      previewUrl={null}
    />);

    expect(screen.getByText("Start")).toBeVisible();
    expect(screen.getByText("Destination")).toBeVisible();
    expect(screen.queryByText("Waypoint")).toBeNull();
    expect(screen.queryByText("Aircraft")).toBeNull();
    expect(screen.getByText("Altitude —")).toBeVisible();
  });
});
