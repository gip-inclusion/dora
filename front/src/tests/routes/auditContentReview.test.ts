import { describe, expect, test } from "vitest";
import type { AnomalyReview } from "#lib/requests/audit-content.ts";
import {
  DECISION_CHOICES,
  decisionFromAction,
  describeCategories,
  serviceEditPath,
} from "../../routes/audit-content/[id]/review";

const ANOMALY: AnomalyReview = {
  id: 12,
  check: "thematiques",
  key: "mobilite",
  label: "Mobilité",
  highlightedCategories: ["mobilite"],
  highlightedSubcategories: ["mobilite--preparer-un-permis"],
  resolution: null,
  service: {
    slug: "atelier-numerique",
    name: "Atelier numérique",
    description: "Un atelier pour apprendre à utiliser un ordinateur.",
    structureName: "Association Exemple",
    categories: [
      { value: "mobilite", label: "Mobilité" },
      { value: "numerique", label: "Numérique" },
    ],
    subcategories: [
      { value: "mobilite--preparer-un-permis", label: "Préparer un permis" },
      { value: "numerique--acquerir-un-equipement", label: "S’équiper" },
    ],
  },
};

describe("page de revue d’une anomalie", () => {
  test("propose les deux réponses, avec les libellés de l’e-mail", () => {
    expect(DECISION_CHOICES).toEqual([
      { value: "removal_confirmed", label: "Elle ne correspond pas" },
      { value: "kept", label: "Elle correspond bien" },
    ]);
  });

  test.each([
    ["retirer", "removal_confirmed"],
    ["conserver", "kept"],
    [null, null],
    ["", null],
    ["RETIRER", null],
    ["kept", null],
    ["constructor", null],
  ])("lit l’action « %s » du lien", (action, expected) => {
    expect(decisionFromAction(action)).toBe(expected);
  });

  test("met en évidence la thématique en question, avec ses besoins", () => {
    expect(describeCategories(ANOMALY)).toEqual([
      {
        value: "mobilite",
        label: "Mobilité",
        highlighted: true,
        subcategories: ["Préparer un permis"],
      },
      {
        value: "numerique",
        label: "Numérique",
        highlighted: false,
        subcategories: ["S’équiper"],
      },
    ]);
  });

  test("ne met rien en évidence sans thématique désignée par l’anomalie", () => {
    const anomaly = { ...ANOMALY, highlightedCategories: [] };

    expect(
      describeCategories(anomaly).filter((category) => category.highlighted)
    ).toEqual([]);
  });

  test("renvoie vers le formulaire de modification du service", () => {
    expect(serviceEditPath("atelier-numerique")).toBe(
      "/services/atelier-numerique/editer"
    );
  });
});
