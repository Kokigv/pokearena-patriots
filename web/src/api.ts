// Cliente de la API. Todas las llamadas pasan por aquí (estándar V6).

export const CARD_TYPES = ["FUEGO", "AGUA", "PLANTA", "ELECTRICO", "PSIQUICO", "LUCHA"] as const;
export const RARITIES = ["COMUN", "POCO_COMUN", "RARA", "LEGENDARIA"] as const;
export const TRIGGERS = ["AL_REVELARSE", "CONTINUO", "NINGUNO"] as const;
export const EFFECTS = [
  "SIN_EFECTO",
  "MODIFICAR_PODER",
  "MODIFICAR_COSTO",
  "GANAR_ENERGIA",
  "MOVER",
  "DESTRUIR",
  "DESCARTAR",
  "EVOLUCIONAR",
] as const;

export const LABELS: Record<string, string> = {
  FUEGO: "Fuego",
  AGUA: "Agua",
  PLANTA: "Planta",
  ELECTRICO: "Eléctrico",
  PSIQUICO: "Psíquico",
  LUCHA: "Lucha",
  COMUN: "Común",
  POCO_COMUN: "Poco común",
  RARA: "Rara",
  LEGENDARIA: "Legendaria",
  AL_REVELARSE: "Al revelarse",
  CONTINUO: "Continuo",
  NINGUNO: "Ninguno",
  READY: "Lista",
  FAILED: "Falló",
  PENDING: "Pendiente",
  WAITING: "Buscando rival",
  MATCHED: "Partida encontrada",
  EXPIRED: "Expirada",
  CANCELLED: "Cancelada",
};

export const label = (value: string | null | undefined) => (value ? (LABELS[value] ?? value) : "—");

export interface Ability {
  code: string;
  name: string;
  trigger: string;
  effect: string;
  affected_type: string | null;
  params: Record<string, unknown>;
}

export interface ImageInfo {
  status: string;
  url: string;
  small_url: string | null;
}

export interface Card {
  code: string;
  name: string;
  cost: number;
  power: number;
  type: string;
  rarity: string;
  ability: Ability | null;
  image: ImageInfo;
  available_to_players: boolean;
}

export interface Location {
  id: string;
  name: string;
  description: string;
  card_limit: number;
  extra_energy: { mode: string; amount: number };
  effect: { type: string; params: Record<string, unknown> };
  image: ImageInfo;
  assignable_to_matches: boolean;
}

export interface CardPage {
  items: Card[];
  next_cursor: string | null;
}

export interface Player {
  id: string;
  display_name: string;
  email: string | null;
  role: string;
  elo: number;
  is_test: boolean;
}

export interface Session {
  access_token: string;
  token_type: string;
  expires_in: number;
  player: Player;
  first_login: boolean;
  onboarding: { status: "COMPLETED" | "PENDING_CATALOG" | "PENDING_RETRY"; message: string | null };
}

export interface Me {
  subject: string;
  roles: string[];
  player: Player;
}

export interface CatalogCard {
  code: string;
  name: string;
  cost: number;
  power: number;
  type: string;
  rarity: string;
  image_url: string;
  ability: { code: string; name: string; trigger: string; effect: string } | null;
  owned: boolean;
  copies: number;
}

export interface CatalogPage {
  items: CatalogCard[];
  next_cursor: string | null;
}

export interface Collection {
  initial_granted: boolean;
  cubes: number;
  distinct_cards: number;
  cards: { card_code: string; copies: number }[];
}

export interface Deck {
  id: string;
  name: string;
  card_codes: string[];
}

export type SearchStatus = "WAITING" | "MATCHED" | "EXPIRED" | "CANCELLED";

export interface MatchSearch {
  search_id: string;
  status: SearchStatus;
  match_id?: string | null;
  bot_available?: boolean;
}

export interface FieldError {
  field: string;
  reason: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public type: string,
    message: string,
    public errors: FieldError[] = [],
    public correlationId: string | null = null,
  ) {
    super(message);
  }

  fieldError(field: string): string | undefined {
    return this.errors.find((e) => e.field === field || e.field.startsWith(`${field}.`))?.reason;
  }
}

const TOKEN_KEY = "pokearena.token";

export const session = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

const NETWORK_MESSAGE =
  "No se pudo conectar con el servidor. Revisa tu conexión e intenta de nuevo.";

/** Convierte cualquier falla en ApiError para que todas las pantallas la muestren igual. */
export function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err;
  console.error("Error inesperado en la web", err);
  return new ApiError(0, "network", NETWORK_MESSAGE);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = session.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let resp: Response;
  try {
    resp = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(0, "network", NETWORK_MESSAGE);
  }
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const type =
      String(body.type ?? "")
        .split("/")
        .pop() ?? "";
    // Sprint 4: con el código de seguimiento, soporte encuentra el error en los logs de la API.
    const correlationId = resp.headers.get("X-Correlation-Id");
    let message: string = body.detail ?? resp.statusText;
    if (resp.status >= 500 && correlationId && !message.includes(correlationId)) {
      message = `${message} (código de seguimiento: ${correlationId})`;
    }
    throw new ApiError(resp.status, type, message, body.errors ?? [], correlationId);
  }
  return body as T;
}

export const api = {
  testToken: (subject: string) =>
    request<Session>("/v1/dev/tokens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ subject }),
    }),
  googleLogin: (idToken: string) =>
    request<Session>("/v1/auth/google", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_token: idToken }),
    }),
  me: () => request<Me>("/v1/me"),
  catalog: (params: URLSearchParams) => request<CatalogPage>(`/v1/catalog?${params}`),
  myCollection: () => request<Collection>("/v1/me/collection"),
  abilities: () => request<Ability[]>("/v1/abilities"),
  decks: () => request<Deck[]>("/v1/me/decks"),
  createDeck: (data: { name: string; card_codes: string[] }, idempotencyKey: string) =>
    request<Deck>("/v1/me/decks", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(data),
    }),
  startSearch: (deckId: string) =>
    request<MatchSearch>("/v1/matches/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ deck_id: deckId }),
    }),
  searchStatus: (id: string) => request<MatchSearch>(`/v1/matches/search/${id}`),
  cancelSearch: (id: string) =>
    request<MatchSearch>(`/v1/matches/search/${id}/cancel`, { method: "POST" }),
  acceptBot: (id: string) =>
    request<MatchSearch>(`/v1/matches/search/${id}/bot`, { method: "POST" }),
  createCard: (form: FormData, idempotencyKey: string) =>
    request<Card>("/v1/cards", {
      method: "POST",
      body: form,
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  retryCardImage: (code: string) =>
    request<Card>(`/v1/cards/${code}/image/retry`, { method: "POST" }),
  searchCards: (params: URLSearchParams) => request<CardPage>(`/v1/cards?${params}`),
  createLocation: (form: FormData, idempotencyKey: string) =>
    request<Location>("/v1/locations", {
      method: "POST",
      body: form,
      headers: { "Idempotency-Key": idempotencyKey },
    }),
};
