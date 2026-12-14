import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import type { ReactNode } from "react";
import ChatPage from "../pages/Chat";
import { ChatProvider, useChat } from "../context/ChatContext";
import { CHAT_STORAGE_KEY } from "../hooks/useStreamingChat";

const PLACE = {
  id: 42,
  name: "El Jem Amphitheatre",
  city: "El Jem",
  category: "Historical",
  cover_image: null,
  latitude: 35.29,
  longitude: 10.7,
  rate: 4.8,
};

function sseResponse(conversationId: number, answer: string): Response {
  const events = [
    { type: "sources", places: [PLACE] },
    { type: "token", content: answer },
    { type: "cited", ids: [PLACE.id] },
    { type: "done", conversation_id: conversationId },
  ];
  const body = events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join("");
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function mockChatServer() {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    const payload = JSON.parse(String(init?.body)) as { message: string };
    return sseResponse(7, `Answer to: ${payload.message}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

// Stand-in for the real place page, which needs the map and the API.
function FakePlacePage() {
  const navigate = useNavigate();
  return (
    <div>
      <p>Place page</p>
      <button type="button" onClick={() => navigate(-1)}>
        Back
      </button>
    </div>
  );
}

function renderApp() {
  return render(
    <MemoryRouter initialEntries={["/chat"]}>
      <ChatProvider>
        <Routes>
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/place/:id" element={<FakePlacePage />} />
        </Routes>
      </ChatProvider>
    </MemoryRouter>
  );
}

async function ask(question: string) {
  fireEvent.change(screen.getByLabelText("Message the travel assistant"), {
    target: { value: question },
  });
  fireEvent.click(screen.getByLabelText("Send message"));
  await screen.findByText(`Answer to: ${question}`);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("chat persistence", () => {
  it("keeps the conversation after opening a suggested place and going back", async () => {
    const fetchMock = mockChatServer();
    renderApp();

    await ask("Roman sites?");

    // Click the place chip in the answer (the sidebar has a second button for it).
    fireEvent.click(screen.getAllByRole("button", { name: /El Jem Amphitheatre/ })[0]);
    expect(await screen.findByText("Place page")).toBeTruthy();

    fireEvent.click(screen.getByText("Back"));
    expect(await screen.findByText("Roman sites?")).toBeTruthy();
    expect(screen.getByText("Answer to: Roman sites?")).toBeTruthy();

    // The follow-up question continues the same conversation on the server.
    await ask("Anything nearby?");
    const secondBody = JSON.parse(String(fetchMock.mock.calls[1][1]?.body));
    expect(secondBody.conversation_id).toBe(7);
  });

  it("restores the conversation after a page reload", async () => {
    mockChatServer();
    const first = renderApp();
    await ask("Beaches near Sousse?");
    first.unmount();

    // A fresh provider, as after a reload, reads the chat back from sessionStorage.
    renderApp();
    expect(screen.getByText("Beaches near Sousse?")).toBeTruthy();
    expect(screen.getByText("Answer to: Beaches near Sousse?")).toBeTruthy();
  });

  it("clears the saved chat when a new chat is started", async () => {
    mockChatServer();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <ChatProvider>{children}</ChatProvider>
    );
    const { result } = renderHook(() => useChat(), { wrapper });

    await act(async () => {
      await result.current.chat.sendMessage("Hello");
    });
    expect(window.sessionStorage.getItem(CHAT_STORAGE_KEY)).not.toBeNull();
    expect(result.current.chat.conversationId).toBe(7);

    act(() => result.current.chat.clearChat());
    expect(result.current.chat.messages).toHaveLength(0);
    expect(result.current.chat.conversationId).toBeNull();
    expect(window.sessionStorage.getItem(CHAT_STORAGE_KEY)).toBeNull();
  });

  it("remembers whether the Explore chat panel is open", () => {
    const wrapper = ({ children }: { children: ReactNode }) => (
      <ChatProvider>{children}</ChatProvider>
    );
    const first = renderHook(() => useChat(), { wrapper });
    act(() => first.result.current.togglePanel());
    expect(first.result.current.panelOpen).toBe(true);
    first.unmount();

    const second = renderHook(() => useChat(), { wrapper });
    expect(second.result.current.panelOpen).toBe(true);
  });
});
