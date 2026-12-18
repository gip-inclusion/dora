import { beforeEach, describe, expect, test, vi } from "vitest";
import { isHttpError, isRedirect } from "@sveltejs/kit";
import {
  type AnomalyReview,
  getAnomalyReview,
} from "#lib/requests/audit-content.ts";
import { isAuthenticated } from "#lib/utils/auth.ts";
import { load } from "../../routes/audit-content/[id]/+page";

vi.mock("#lib/requests/audit-content.ts", () => ({
  getAnomalyReview: vi.fn(),
}));

vi.mock("#lib/utils/auth.ts", () => ({
  isAuthenticated: vi.fn(),
}));

const ANOMALY = { id: 12, key: "mobilite", resolution: null } as AnomalyReview;

function callLoad(search = "") {
  const url = new URL(`https://dora.fr/audit-content/12${search}`);
  return load({
    fetch: vi.fn(),
    params: { id: "12" },
    parent: () => Promise.resolve({}),
    url,
  } as never);
}

async function capture(search = "") {
  try {
    await callLoad(search);
  } catch (err) {
    if (isRedirect(err)) {
      return { location: err.location };
    }
    if (isHttpError(err)) {
      return { status: err.status };
    }
    throw err;
  }
  throw new Error("ni redirection ni erreur");
}

describe("page de revue d’une anomalie : chargement", () => {
  beforeEach(() => {
    vi.mocked(isAuthenticated).mockReturnValue(true);
    vi.mocked(getAnomalyReview).mockReset().mockResolvedValue(ANOMALY);
  });

  test("envoie le visiteur anonyme se connecter, puis revenir à la même URL", async () => {
    vi.mocked(isAuthenticated).mockReturnValue(false);

    expect(await capture("?action=retirer")).toEqual({
      location: `/auth/connexion?next=${encodeURIComponent("/audit-content/12?action=retirer")}`,
    });
    expect(getAnomalyReview).not.toHaveBeenCalled();
  });

  test("garde aussi les paramètres de campagne au retour de la connexion", async () => {
    vi.mocked(isAuthenticated).mockReturnValue(false);

    const result = await capture("?action=conserver&mtm_kwd=AuditContenus");

    const location = "location" in result ? result.location : "";
    expect(new URL(location, "https://dora.fr").searchParams.get("next")).toBe(
      "/audit-content/12?action=conserver&mtm_kwd=AuditContenus"
    );
  });

  test("répond 404 pour une anomalie inconnue ou inaccessible", async () => {
    vi.mocked(getAnomalyReview).mockResolvedValue(null);

    expect(await capture()).toEqual({ status: 404 });
  });

  test("charge l’anomalie demandée", async () => {
    const data = await callLoad("?action=retirer");

    expect(vi.mocked(getAnomalyReview).mock.calls[0][0]).toBe("12");
    expect(data).toMatchObject({ anomaly: ANOMALY, noIndex: true });
  });

  test.each([
    ["?action=retirer", "removal_confirmed"],
    ["?action=conserver", "kept"],
    ["", null],
    ["?action=supprimer", null],
    ["?action=", null],
    ["?action=dismissed", null],
  ])(
    "présélectionne la réponse portée par « %s »",
    async (search, expected) => {
      const data = await callLoad(search);

      expect(data).toMatchObject({ preselectedDecision: expected });
    }
  );
});
