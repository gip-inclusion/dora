import type {
  AnomalyDecision,
  AnomalyReview,
} from "#lib/requests/audit-content.ts";

// Valeurs du paramètre `action` des liens de l'e-mail envoyé aux structures.
const DECISION_BY_ACTION = new Map<string, AnomalyDecision>([
  ["retirer", "removal_confirmed"],
  ["conserver", "kept"],
]);

// Mêmes libellés que les boutons de l'e-mail : ils demandent un avis et ne
// promettent aucun changement, puisque la réponse est seulement enregistrée.
export const DECISION_CHOICES: { value: AnomalyDecision; label: string }[] = [
  { value: "removal_confirmed", label: "Elle ne correspond pas" },
  { value: "kept", label: "Elle correspond bien" },
];

// Réponse présélectionnée par le lien de l'e-mail, s'il en porte une valide.
export function decisionFromAction(
  action: string | null
): AnomalyDecision | null {
  return (action && DECISION_BY_ACTION.get(action)) || null;
}

export interface DescribedCategory {
  value: string;
  label: string;
  // la thématique sur laquelle porte l'anomalie
  highlighted: boolean;
  // libellés des besoins du service dans cette thématique
  subcategories: string[];
}

// Thématiques du service dans son état actuel, chacune avec ses besoins.
export function describeCategories(
  anomaly: AnomalyReview
): DescribedCategory[] {
  return anomaly.service.categories.map((category) => ({
    value: category.value,
    label: category.label,
    highlighted: anomaly.highlightedCategories.includes(category.value),
    subcategories: anomaly.service.subcategories
      .filter(
        (subcategory) => subcategory.value.split("--")[0] === category.value
      )
      .map((subcategory) => subcategory.label),
  }));
}

export function serviceEditPath(slug: string) {
  return `/services/${slug}/editer`;
}
