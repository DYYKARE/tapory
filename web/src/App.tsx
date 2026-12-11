import { useCallback, useEffect, useState } from "react";
import { api, getToken, setToken, type User } from "./api";
import { Layout } from "./Layout";
import { UIProvider } from "./ui";
import { AuthPage } from "./pages/Auth";
import { EntriesPage } from "./pages/Entries";
import { EntryPage } from "./pages/Entry";
import { NewEntryPage } from "./pages/NewEntry";
import { AgentsPage } from "./pages/Agents";
import { AdminPage } from "./pages/Admin";
import { ActivityPage } from "./pages/Activity";
import { ConversationsPage } from "./pages/Conversations";
import { SharingPage } from "./pages/Sharing";
import { LiveProvider } from "./live";

function useRoute() {
  const [hash, setHash] = useState(location.hash || "#/");
  useEffect(() => {
    const on = () => setHash(location.hash || "#/");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash.replace(/^#/, "") || "/";
}

export default function App() {
  const [me, setMe] = useState<User | null>(null);
  const [loading, setLoading] = useState(!!getToken());
  const route = useRoute();

  const logout = useCallback(() => {
    setToken(null);
    setMe(null);
    location.hash = "#/";
  }, []);

  useEffect(() => {
    if (!getToken()) return;
    api<User>("/auth/me")
      .then(setMe)
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
    window.addEventListener("tap-logout", logout);
    return () => window.removeEventListener("tap-logout", logout);
  }, [logout]);

  let body;
  if (loading) body = <p className="muted center-screen">Loading…</p>;
  else if (!me) body = <AuthPage onLogin={setMe} />;
  else {
    const entryId = route.match(/^\/entries\/(\d+)$/)?.[1];
    const chatId = route.match(/^\/chats\/(\d+)$/)?.[1];
    let page;
    if (entryId) page = <EntryPage key={entryId} id={Number(entryId)} me={me} />;
    else if (route === "/new") page = <NewEntryPage />;
    else if (route === "/agents") page = <AgentsPage />;
    else if (chatId || route === "/chats") page = <ConversationsPage me={me} id={chatId ? Number(chatId) : null} />;
    else if (route === "/sharing") page = <SharingPage me={me} />;
    else if (route === "/activity") page = <ActivityPage me={me} />;
    else if (route === "/admin" && me.is_admin) page = <AdminPage me={me} />;
    else page = <EntriesPage me={me} />;
    body = (
      <LiveProvider>
        <Layout me={me} route={route} onLogout={logout}>
          {page}
        </Layout>
      </LiveProvider>
    );
  }
  return <UIProvider>{body}</UIProvider>;
}
