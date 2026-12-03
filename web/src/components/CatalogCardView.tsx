import { label, type CatalogCard } from "../api";

interface Props {
  card: CatalogCard;
  /** Si se indica, la tarjeta se puede agregar o quitar de una selección (Crear deck). */
  selected?: boolean;
  onToggle?: () => void;
  canSelect?: boolean;
}

/** Tarjeta de una carta para el jugador: la misma en el catálogo y al armar un deck. */
export function CatalogCardView({ card, selected = false, onToggle, canSelect = true }: Props) {
  const classes = ["card", card.owned ? "card--owned" : "card--missing"];
  if (selected) classes.push("card--selected");
  return (
    <article className={classes.join(" ")}>
      {/* Versión grande de la imagen (criterio de la US 124). */}
      <img src={card.image_url} alt={card.name} width={200} height={280} loading="lazy" />
      <div className="card__body">
        <strong>{card.name}</strong>
        <code>{card.code}</code>
        <span>
          {label(card.type)} · {label(card.rarity)}
        </span>
        <span>
          Costo {card.cost} · Poder {card.power}
        </span>
        <span>{card.ability ? card.ability.name : "Sin habilidad"}</span>
        <span className={card.owned ? "ok" : "muted"}>
          {card.owned
            ? `La tienes · ${card.copies} ${card.copies === 1 ? "copia" : "copias"}`
            : "No la tienes"}
        </span>
      </div>
      {onToggle && (
        <button
          type="button"
          className={selected ? "secondary" : undefined}
          aria-pressed={selected}
          disabled={!selected && !canSelect}
          onClick={onToggle}
        >
          {selected ? "Quitar del deck" : "Agregar al deck"}
        </button>
      )}
    </article>
  );
}
