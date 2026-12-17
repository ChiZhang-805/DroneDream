import { fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../../src/api/client";
import { I18nProvider } from "../../src/i18n/I18nProvider";
import { FixedScenarios } from "../../src/pages/FixedScenarios";

function LocationProbe() {
  const location = useLocation();
  return <output aria-label="location">{`${location.pathname}${location.search}`}</output>;
}

function renderPage(locale: "en" | "zh-CN" = "en") {
  window.localStorage.setItem("drone-dream:locale", locale);
  const router = createMemoryRouter([
    { path: "/scenarios", element: <FixedScenarios /> },
    { path: "/jobs/new", element: <LocationProbe /> },
  ], { initialEntries: ["/scenarios"] });
  const result = render(
    <I18nProvider>
      <RouterProvider router={router} />
    </I18nProvider>,
  );
  return { ...result, router };
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("fixed scenario library", () => {
  it("paginates pairs of scenarios without creating a job", async () => {
    const createSpy = vi.spyOn(apiClient, "createJob");
    const { router } = renderPage();

    expect(screen.getByRole("heading", { name: "Fixed Scenario Lab" })).toBeVisible();
    expect(document.querySelectorAll(".fixed-scenario-simple")).toHaveLength(2);
    expect(document.querySelectorAll(".fixed-scenario-medium")).toHaveLength(0);
    expect(document.querySelectorAll("[data-template-key]")).toHaveLength(2);
    expect(screen.getAllByText("Local track preview")).toHaveLength(2);
    for (const card of document.querySelectorAll<HTMLElement>("[data-template-key]")) {
      const preview = card.querySelector(".experience-preview");
      const useLink = within(card).getByRole("link", { name: /Use this scenario/i });
      expect(Array.from(card.children).indexOf(preview as Element))
        .toBeLessThan(Array.from(card.children).indexOf(useLink));
    }
    expect(screen.getByText(/never creates or starts a job/i)).toBeVisible();
    expect(screen.getByText("1 / 12")).toBeVisible();
    expect(screen.queryByText("PX4 / GAZEBO STUDY")).not.toBeInTheDocument();
    expect(screen.queryByText("Scenario catalog v1")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next scenario page" }));
    expect(screen.getByText("2 / 12")).toBeVisible();
    const combinedCard = screen.getByRole("heading", {
      name: "Wind and sensor-noise circle",
    }).closest("article");
    expect(combinedCard).not.toBeNull();
    const useLink = within(combinedCard as HTMLElement).getByRole("link", {
      name: /Use this scenario/i,
    });
    expect(useLink).toHaveAttribute(
      "href",
      "/jobs/new?scenario=wind-sensor-circle%401",
    );

    fireEvent.click(screen.getByRole("button", { name: "Next scenario page" }));
    expect(screen.getByText("3 / 12")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Wide 8 m circle" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Tight 3 m circle" })).toBeVisible();
    expect(document.querySelectorAll("[data-template-key]")).toHaveLength(2);
    expect(createSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Previous scenario page" }));
    const restoredCombinedCard = screen.getByRole("heading", {
      name: "Wind and sensor-noise circle",
    }).closest("article");
    fireEvent.click(within(restoredCombinedCard as HTMLElement).getByRole("link", {
      name: /Use this scenario/i,
    }));
    expect(await screen.findByLabelText("location"))
      .toHaveTextContent("/jobs/new?scenario=wind-sensor-circle%401");
    expect(createSpy).not.toHaveBeenCalled();
    router.dispose();
  });

  it("renders independently authored Simplified Chinese scenario copy", () => {
    const { router } = renderPage("zh-CN");

    expect(screen.getByRole("heading", { name: "固定场景体验" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "稳定悬停" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "无风 5 米圆形" })).toBeVisible();
    expect(screen.getAllByRole("link", { name: "使用这个场景" })).toHaveLength(2);
    router.dispose();
  });
});
