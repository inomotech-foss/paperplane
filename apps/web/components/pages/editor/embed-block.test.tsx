// SPDX-License-Identifier: AGPL-3.0-only
// See the LICENSE file for details.

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PageEmbedBlock } from "./embed-block";

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({
    config: { external_embed_allowed_origins: ["https://miro.com", "https://contoso.sharepoint.com"] },
  }),
}));

const FILE = "https://contoso.sharepoint.com/sites/IMS/Docs/chart.pdf";

const renderBlock = (props: Partial<Parameters<typeof PageEmbedBlock>[0]> = {}) =>
  render(<PageEmbedBlock url={FILE} width={null} height={null} title={null} {...props} />);

const frame = () => document.querySelector("iframe");

describe("PageEmbedBlock", () => {
  it("frames SharePoint's viewer and links to the file itself", () => {
    renderBlock({ title: "Org chart" });
    expect(frame()?.getAttribute("src")).toBe(
      "https://contoso.sharepoint.com/sites/IMS/_layouts/15/embed.aspx?id=%2Fsites%2FIMS%2FDocs%2Fchart.pdf"
    );
    expect(screen.getByText("Org chart").getAttribute("href")).toBe(FILE);
  });

  it("frames other allowed pages as they are", () => {
    renderBlock({ url: "https://miro.com/app/board/abc/" });
    expect(frame()?.getAttribute("src")).toBe("https://miro.com/app/board/abc/");
  });

  it("shows a link where SharePoint has no viewer", () => {
    renderBlock({ url: "https://contoso.sharepoint.com/sites/IMS" });
    expect(frame()).toBeNull();
    expect(screen.getByText("page_embed.no_preview")).toBeTruthy();
  });

  it("does not frame a SharePoint that is not allowed", () => {
    renderBlock({ url: "https://other.sharepoint.com/sites/IMS/Docs/chart.pdf" });
    expect(frame()).toBeNull();
    expect(screen.getByText("page_embed.origin_not_allowed")).toBeTruthy();
  });

  it("offers to show a link only when the page can be edited", () => {
    const onShowAsLink = vi.fn();
    const { rerender } = renderBlock({ onShowAsLink });
    fireEvent.click(screen.getByText("page_embed.show_as_link"));
    expect(onShowAsLink).toHaveBeenCalledOnce();
    rerender(<PageEmbedBlock url={FILE} width={null} height={null} title={null} />);
    expect(screen.queryByText("page_embed.show_as_link")).toBeNull();
  });
});
