import { useEffect, useState } from "react";
import { api, ApiError, label, type Deck, type MatchSearch } from "../api";
import { ErrorBanner, Field } from "./Field";

const POLL_MS = 3000;

export function Matchmaking() {
  const [decks, setDecks] = useState<Deck[]>([]);
  const [selected, setSelected] = useState("");
  const [search, setSearch] = useState<MatchSearch | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const searchId = search?.search_id;
  const waiting = search?.status === "WAITING";

  useEffect(() => {
    api
      .decks()
      .then(setDecks)
      .catch((err) =>
        setError(err instanceof ApiError ? err : new ApiError(0, "network", String(err))),
      );
  }, []);

  // Mientras la búsqueda está en espera se consulta su estado cada 3 segundos (US 128).
  useEffect(() => {
    if (!searchId || !waiting) return;
    let running = true;
    let timer: number;
    const poll = async () => {
      try {
        const state = await api.searchStatus(searchId);
        if (running) {
          setSearch((current) =>
            current?.search_id === searchId && current.status === "WAITING" ? state : current,
          );
        }
      } catch (err) {
        if (running)
          setError(err instanceof ApiError ? err : new ApiError(0, "network", String(err)));
      } finally {
        if (running) timer = window.setTimeout(poll, POLL_MS);
      }
    };
    timer = window.setTimeout(poll, POLL_MS);
    return () => {
      running = false;
      window.clearTimeout(timer);
    };
  }, [searchId, waiting]);

  async function run(action: () => Promise<MatchSearch>) {
    setBusy(true);
    setError(null);
    try {
      setSearch(await action());
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "network", String(err)));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="search">
      <div className="panel">
        <h2>Buscar partida clasificatoria</h2>
        <ErrorBanner message={error?.message ?? null} />
        <Field label="Deck">
          <select value={selected} onChange={(e) => setSelected(e.target.value)}>
            <option value="">Selecciona un deck</option>
            {decks.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </Field>
        <div className="row">
          <button
            disabled={busy || !selected || waiting}
            onClick={() => run(() => api.startSearch(selected))}
          >
            Buscar rival
          </button>
        </div>
        {search && (
          <div role="status">
            <p>Estado: {label(search.status)}</p>
            {search.match_id && (
              <p>
                Partida: <code>{search.match_id}</code>
              </p>
            )}
            <div className="row">
              {waiting && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => run(() => api.cancelSearch(search.search_id))}
                >
                  Cancelar búsqueda
                </button>
              )}
              {waiting && search.bot_available && (
                <button disabled={busy} onClick={() => run(() => api.acceptBot(search.search_id))}>
                  Jugar contra el bot
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
