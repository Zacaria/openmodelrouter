import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ContextMode } from "./context-mode";

const commands = [
  "context-mode setup --agents codex",
  "claude plugin marketplace add mksglu/context-mode &amp;&amp; claude plugin install context-mode@context-mode",
  "hermes mcp add context-mode -- context-mode",
];

function render(stored: string | null) {
  vi.stubGlobal("localStorage", { getItem: () => stored });
  return renderToStaticMarkup(<ContextMode />);
}

describe("context-mode", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("is off by default and shows no command", () => {
    const markup = render(null);
    expect(markup).toContain('role="switch"');
    expect(markup).toContain('aria-checked="false"');
    expect(markup).toContain("npm i -g context-mode");
    for (const command of commands) expect(markup).not.toContain(command);
  });

  it("shows the three declarations once switched on", () => {
    const markup = render("1");
    expect(markup).toContain('aria-checked="true"');
    for (const command of commands) expect(markup).toContain(command);
    expect(markup).toContain("hermes mcp remove context-mode");
  });
});
