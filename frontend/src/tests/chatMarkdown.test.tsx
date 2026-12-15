import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import ChatMarkdown from "../components/AIChatPanel/ChatMarkdown";

function html(content: string) {
  return render(<ChatMarkdown content={content} />).container;
}

describe("ChatMarkdown", () => {
  it("shows bold text without the asterisks", () => {
    const view = html("Visit **Place Mongi Bali**, or **Dar el Mestiri**!");
    expect([...view.querySelectorAll("strong")].map((e) => e.textContent)).toEqual([
      "Place Mongi Bali",
      "Dar el Mestiri",
    ]);
    expect(view.textContent).toBe("Visit Place Mongi Bali, or Dar el Mestiri!");
  });

  it("shows bullet and numbered lists between paragraphs", () => {
    const view = html("Try:\n- **El Jem** (12 TND)\n* Kairouan\n\n1. First\n2. Second\n\nEnjoy!");
    expect([...view.querySelectorAll("ul li")].map((e) => e.textContent)).toEqual([
      "El Jem (12 TND)",
      "Kairouan",
    ]);
    expect(view.querySelectorAll("ol li")).toHaveLength(2);
    expect(view.querySelectorAll("p")).toHaveLength(2);
  });

  it("hides an unclosed ** while the answer is streaming", () => {
    expect(html("Visit **El J").textContent).toBe("Visit El J");
  });

  it("never renders HTML from the answer", () => {
    const view = html("<img src=x onerror=alert(1)> **<b>hi</b>**");
    expect(view.querySelector("img, b")).toBeNull();
  });
});
