import { Routes, Route, Navigate } from "react-router-dom";
import ExplorePage from "./pages/Explore";
import PlaceDetailPage from "./pages/PlaceDetail";
import ChatPage from "./pages/Chat";
import { ChatProvider } from "./context/ChatContext";

export default function App() {
  return (
    <ChatProvider>
      <Routes>
        <Route path="/" element={<Navigate to="/explore" replace />} />
        <Route path="/explore" element={<ExplorePage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/place/:id" element={<PlaceDetailPage />} />
      </Routes>
    </ChatProvider>
  );
}
