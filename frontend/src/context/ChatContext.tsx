import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useStreamingChat } from "../hooks/useStreamingChat";

type ChatState = ReturnType<typeof useStreamingChat>;

interface ChatContextValue {
  chat: ChatState;
  /** Whether the floating chat panel on Explore is open. */
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
  togglePanel: () => void;
}

const PANEL_STORAGE_KEY = "tuniverse.chat.panelOpen";

const ChatContext = createContext<ChatContextValue | null>(null);

function readPanelOpen(): boolean {
  try {
    return window.sessionStorage.getItem(PANEL_STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

/**
 * Holds the one chat conversation of the app. It sits above the routes, so
 * opening a place page and coming back keeps the conversation (and any answer
 * still streaming) instead of starting a new one.
 */
export function ChatProvider({ children }: { children: ReactNode }) {
  const chat = useStreamingChat();
  const [panelOpen, setPanelOpen] = useState(readPanelOpen);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(PANEL_STORAGE_KEY, String(panelOpen));
    } catch {
      // Storage unavailable: the panel state just isn't kept across reloads.
    }
  }, [panelOpen]);

  const togglePanel = useCallback(() => setPanelOpen((open) => !open), []);

  const value = useMemo(
    () => ({ chat, panelOpen, setPanelOpen, togglePanel }),
    [chat, panelOpen, togglePanel]
  );

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}

export function useChat(): ChatContextValue {
  const value = useContext(ChatContext);
  if (!value) {
    throw new Error("useChat must be used inside <ChatProvider>.");
  }
  return value;
}
