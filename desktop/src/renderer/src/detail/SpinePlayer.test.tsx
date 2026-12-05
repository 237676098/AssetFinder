import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { AssetDetail } from "../../../shared/types";
import { SpinePlayer } from "./SpinePlayer";

const setAnimation = vi.fn();
const play = vi.fn();

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;

it("switches animation through the dropdown", async () => {
  (window as unknown as { assetfinder: unknown }).assetfinder = {
    engine: { baseUrl: "http://127.0.0.1:9000", token: "t" },
    platform: "win32",
    pickFolder: async () => null,
    pickImage: async () => null,
    revealPath: async () => undefined,
  };
  (window as unknown as { spine: unknown }).spine = {
    SpinePlayer: class {
      constructor(_parent: string, config: { success: (player: unknown) => void }) {
        config.success({ setAnimation, play });
      }
    },
  };

  const asset = {
    id: "asset-1",
    primary_path: "D:/assets/hero.json",
    meta: { animations: ["idle", "run"] },
  } as unknown as AssetDetail;

  const { container } = render(<SpinePlayer asset={asset} />);
  const selector = container.querySelector(".ant-select-selector");
  if (!selector) throw new Error("select not rendered");
  fireEvent.mouseDown(selector);
  const options = await screen.findAllByText("run");
  fireEvent.click(options[options.length - 1]);
  expect(setAnimation).toHaveBeenCalledWith("run", true);
});
