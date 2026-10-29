import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import PortfolioCommands from "../PortfolioCommands";

it("renders the desk's command surface: Analyze, update prices and scan", () => {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <PortfolioCommands pid="max" portfolioName="MAX" />
    </QueryClientProvider>,
  );
  expect(html).toContain("Analyze in the Observatory");
  expect(html).toContain("Update Prices");
  expect(html).toContain("Full Analyze");
  expect(html.length).toBeGreaterThan(2000);
});
