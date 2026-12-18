import { getApiURL } from "#lib/utils/api.ts";
import { fetchData } from "#lib/utils/misc.ts";

// Réponses qu'une structure peut donner sur une anomalie de l'audit des contenus.
export type AnomalyDecision = "removal_confirmed" | "kept";
// `dismissed` : anomalie écartée par l'équipe DORA.
export type AnomalyResolution = AnomalyDecision | "dismissed";

interface Choice {
  value: string;
  label: string;
}

export interface AnomalyReview {
  id: number;
  check: string;
  key: string;
  // ce sur quoi porte l'anomalie, telle que la décrit le contrôle qui l'a relevée
  label: string;
  // valeurs des thématiques et des besoins du service à mettre en évidence
  highlightedCategories: string[];
  highlightedSubcategories: string[];
  resolution: AnomalyResolution | null;
  service: {
    slug: string;
    name: string;
    description: string;
    structureName: string;
    categories: Choice[];
    subcategories: Choice[];
  };
}

function anomalyUrl(anomalyId: number | string) {
  return `${getApiURL()}/audit-content/anomalies/${encodeURIComponent(anomalyId)}/`;
}

// Rend l'anomalie, ou `null` si elle n'existe pas pour l'utilisateur. L'API note
// au passage la première consultation de l'anomalie.
export async function getAnomalyReview(
  anomalyId: number | string,
  fetchFunction = fetch
): Promise<AnomalyReview | null> {
  const result = await fetchData<AnomalyReview>(
    anomalyUrl(anomalyId),
    fetchFunction
  );
  return result.ok ? result.data : null;
}

// Enregistre la réponse de la structure. Le service n'est pas modifié. Sur une
// anomalie déjà résolue, rien ne change et l'API rend son issue.
export async function postAnomalyDecision(
  anomalyId: number | string,
  decision: AnomalyDecision
): Promise<AnomalyReview> {
  const response = await fetch(anomalyUrl(anomalyId), {
    method: "POST",
    headers: {
      Accept: "application/json; version=1.0",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ decision }),
  });
  if (!response.ok) {
    throw Error(response.statusText);
  }
  return (await response.json()) as AnomalyReview;
}
