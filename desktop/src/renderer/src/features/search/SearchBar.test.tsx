import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { SearchBar } from "./SearchBar";

it("passes a pasted image to the image search handler", () => {
  const onPasteImage = vi.fn();
  const { container } = render(
    <SearchBar
      value=""
      onChange={() => undefined}
      onSubmit={() => undefined}
      onPasteImage={onPasteImage}
      semantic
      total={0}
    />,
  );
  const input = container.querySelector("input")!;
  const file = new File([new Uint8Array([1, 2, 3])], "pasted.png", {
    type: "image/png",
  });

  fireEvent.paste(input, { clipboardData: { files: [file], items: [] } });

  expect(onPasteImage).toHaveBeenCalledWith(file);
});

it("ignores pasted text", () => {
  const onPasteImage = vi.fn();
  const { container } = render(
    <SearchBar
      value=""
      onChange={() => undefined}
      onSubmit={() => undefined}
      onPasteImage={onPasteImage}
      semantic={false}
      total={0}
    />,
  );

  fireEvent.paste(container.querySelector("input")!, {
    clipboardData: { files: [], items: [] },
  });

  expect(onPasteImage).not.toHaveBeenCalled();
});

it("shows search progress while fetching", () => {
  render(
    <SearchBar
      value=""
      onChange={() => undefined}
      onSubmit={() => undefined}
      onPasteImage={() => undefined}
      semantic={false}
      total={0}
      searching
    />,
  );
  expect(screen.getByText("搜索中…")).toBeTruthy();
});