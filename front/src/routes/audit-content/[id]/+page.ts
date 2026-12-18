import { error, redirect } from "@sveltejs/kit";

import { getAnomalyReview } from "#lib/requests/audit-content.ts";
import { isAuthenticated } from "#lib/utils/auth.ts";

import type { PageLoad } from "./$types";
import { decisionFromAction } from "./review";

export const ssr = false;

export const load: PageLoad = async ({ fetch, url, params, parent }) => {
  await parent();

  // La page est réservée aux membres de la structure : après la connexion,
  // on revient à la même URL, réponse présélectionnée comprise.
  if (!isAuthenticated()) {
    redirect(
      302,
      `/auth/connexion?next=${encodeURIComponent(url.pathname + url.search)}`
    );
  }

  // Inconnu, ou portant sur un service que l'utilisateur ne peut pas modifier.
  const anomaly = await getAnomalyReview(params.id, fetch);
  if (!anomaly) {
    error(404, "Page Not Found");
  }

  return {
    title: "Vérifier une thématique | DORA",
    noIndex: true,
    anomaly,
    preselectedDecision: decisionFromAction(url.searchParams.get("action")),
  };
};
