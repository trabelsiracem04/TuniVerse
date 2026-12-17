import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import ChatMarkdown from "../components/AIChatPanel/ChatMarkdown";

const place = (id: number, name: string) => ({ id, name });
const card = (p: { id: number; name: string }) => <span data-card={p.id}>card {p.name}</span>;

function view(content: string, places = [place(1, "Sidi Bou Saïd Beach"), place(2, "Dar El-Annabi")]) {
  return render(<ChatMarkdown content={content} places={places} renderPlace={card} />).container;
}

describe("place cards in the answer", () => {
  it("shows each card under the list item that names it", () => {
    const html = view("Try:\n- **Sidi Bou Said Beach** (Free)\n- **Dar El-Annabi** (8–10 TND)");
    const items = [...html.querySelectorAll("ul li")];
    expect(items[0].querySelector("[data-card]")?.getAttribute("data-card")).toBe("1");
    expect(items[1].querySelector("[data-card]")?.getAttribute("data-card")).toBe("2");
  });

  it("shows a place once, at its first mention", () => {
    const html = view("**Dar El-Annabi** is lovely.\n\nAgain, Dar El-Annabi!", [place(2, "Dar El-Annabi")]);
    expect(html.querySelectorAll("[data-card]")).toHaveLength(1);
    expect(html.querySelector("p + div [data-card]")).not.toBeNull();
  });

  it("puts places no line names at the end", () => {
    const html = view("- **Dar El-Annabi**", [place(2, "Dar El-Annabi"), place(3, "Ennejma Ezzahra")]);
    expect(html.querySelector("li [data-card='2']")).not.toBeNull();
    const last = html.firstElementChild?.lastElementChild;
    expect(last?.querySelector("[data-card='3']")).not.toBeNull();
  });

  it("shows no cards without places", () => {
    expect(view("- **Dar El-Annabi**", []).querySelector("[data-card]")).toBeNull();
  });
});
