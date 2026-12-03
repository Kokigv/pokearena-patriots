import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError, type CatalogCard, type Deck } from "../api";
import { ErrorBanner, Field } from "./Field";
import { useIdempotencyKey } from "./useIdempotencyKey";

const DECK_SIZE = 12;

/** Todas las cartas que posee el jugador, recorriendo las páginas del catálogo. */
async function ownedCards(): Promise<CatalogCard[]> {
  const all: CatalogCard[] = [];
  let cursor: string | null = null;
  do {
    const params = new URLSearchParams({ owned: "true", limit: "100" });
    if (cursor) params.set("cursor", cursor);
    const page = await api.catalog(params);
    all.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return all;
}

export function DeckBuilder() {
  const [cards, setCards] = useState<CatalogCard[]>([]);
  const [decks, setDecks] = useState<Deck[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState<Deck | null>(null);
  const [busy, setBusy] = useState(false);
  const idem = useIdempotencyKey();

  const load = useCallback(async () => {
    try {
      const [owned, mine] = await Promise.all([ownedCards(), api.decks()]);
      setCards(owned);
      setDecks(mine);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "network", String(err)));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function toggle(code: string) {
    setChosen((prev) =>
      prev.includes(code)
        ? prev.filter((c) => c !== code)
        : prev.length < DECK_SIZE
          ? [...prev, code]
          : prev,
    );
    idem.renew();
  }

  function rename(value: string) {
    setName(value);
    idem.renew();
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const deck = await api.createDeck({ name: name.trim(), card_codes: chosen }, idem.current());
      setSaved(deck);
      setChosen([]);
      setName("");
      idem.renew();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "network", String(err)));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="search">
      <form className="panel" onSubmit={submit}>
        <h2>Mis decks</h2>
        <ErrorBanner message={error && !error.errors.length ? error.message : null} />
        {saved && <p className="ok">Deck «{saved.name}» guardado.</p>}
        {decks.length === 0 ? (
          <p className="muted">Aún no tienes decks.</p>
        ) : (
          <ul>
            {decks.map((d) => (
              <li key={d.id}>
                {d.name} · {d.card_codes.length} cartas
              </li>
            ))}
          </ul>
        )}
        <h3>
          Crear deck ({chosen.length}/{DECK_SIZE} cartas distintas)
        </h3>
        <Field label="Nombre del deck" error={error?.fieldError("name")}>
          <input value={name} maxLength={60} onChange={(e) => rename(e.target.value)} />
        </Field>
        {error?.fieldError("card_codes") && (
          <div className="banner banner--error">{error.fieldError("card_codes")}</div>
        )}
        <div className="deck-grid">
          {cards.map((c) => (
            <button
              key={c.code}
              type="button"
              aria-pressed={chosen.includes(c.code)}
              className={chosen.includes(c.code) ? "deck-card deck-card--chosen" : "deck-card"}
              onClick={() => toggle(c.code)}
            >
              {c.name} ({c.code})
            </button>
          ))}
        </div>
        <div className="row">
          <button disabled={busy || chosen.length !== DECK_SIZE || !name.trim()}>
            Guardar deck
          </button>
        </div>
      </form>
    </div>
  );
}
