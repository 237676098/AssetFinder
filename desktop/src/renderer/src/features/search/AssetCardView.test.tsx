import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { AssetCard } from "../../../../shared/types";
import { AssetCardView } from "./AssetCardView";

function stubEngine() {
  (window as unknown as { assetfinder: unknown }).assetfinder = {
    engine: { baseUrl: "http://127.0.0.1:9000", token: "t" },
    platform: "win32",
    pickFolder: async () => null,
    pickImage: async () => null,
    revealPath: async () => undefined,
  };
}

function card(kind: AssetCard["kind"]): AssetCard {
  return {
    id: `${kind}-1`,
    workspace_id: "w1",
    kind,
    display_name: "素材",
    primary_path: `D:/assets/素材.${kind === "spine" ? "json" : "png"}`,
    status: "ready",
    width: 64,
    height: 64,
    meta: { animations: ["idle", "run"] },
    caption: "",
    score: null,
    thumb_url: "/api/assets/thumb",
  };
}

afterEach(() => {
  vi.useRealTimers();
});

it("loads the apng preview only after the hover delay", () => {
  vi.useFakeTimers();
  stubEngine();
  const { container } = render(
    <AssetCardView card={card("apng")} onSelect={() => undefined} />,
  );
  const root = container.firstElementChild!;
  fireEvent.mouseEnter(root);
  act(() => vi.advanceTimersByTime(299));
  expect(container.querySelector(".hover-preview")).toBeNull();

  act(() => vi.advanceTimersByTime(1));
  const preview = container.querySelector(".hover-preview");
  expect(preview).not.toBeNull();
  expect(preview!.querySelector("img")!.getAttribute("src")).toContain(
    "/api/assets/apng-1/preview",
  );

  fireEvent.mouseLeave(root);
  expect(container.querySelector(".hover-preview")).toBeNull();
});

it("does not animate plain images", () => {
  vi.useFakeTimers();
  stubEngine();
  const { container } = render(
    <AssetCardView card={card("image")} onSelect={() => undefined} />,
  );
  fireEvent.mouseEnter(container.firstElementChild!);
  act(() => vi.advanceTimersByTime(500));
  expect(container.querySelector(".hover-preview")).toBeNull();
});

it("plays the spine preview and stops it on leave", () => {
  vi.useFakeTimers();
  stubEngine();
  const stopRendering = vi.fn();
  const setAnimation = vi.fn();
  const play = vi.fn();
  let config: Record<string, unknown> | null = null;
  (window as unknown as { spine: unknown }).spine = {
    SpinePlayer: class {
      constructor(_id: string, value: Record<string, unknown>) {
        config = value;
        (value.success as (player: unknown) => void)({
          setAnimation,
          play,
          pause: vi.fn(),
          stopRendering,
          context: { gl: { getExtension: () => ({ loseContext: vi.fn() }) } },
        });
      }
    },
  };

  const { container } = render(
    <AssetCardView card={card("spine")} onSelect={() => undefined} />,
  );
  const root = container.firstElementChild!;
  fireEvent.mouseEnter(root);
  act(() => vi.advanceTimersByTime(300));

  expect(config).not.toBeNull();
  expect(config!.jsonUrl).toContain("/api/assets/spine-1/spine/t/skeleton");
  expect(setAnimation).toHaveBeenCalledWith("idle", true);
  expect(play).toHaveBeenCalled();
  expect(
    container.querySelector(".hover-preview")!.getAttribute("data-hover-state"),
  ).toBe("ready");

  fireEvent.mouseLeave(root);
  expect(stopRendering).toHaveBeenCalled();
});
