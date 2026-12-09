import { afterEach, describe, expect, test, vi } from "vitest";
import {
  type AnomalyReview,
  getAnomalyReview,
  postAnomalyDecision,
} from "#lib/requests/audit-content.ts";

// l'URL de l'API vient d'un `.env` non versionné : on la force pour que les
// tests ne dépendent pas de l'environnement
vi.mock("#lib/utils/api.ts", () => ({
  getApiURL: () => "https://api.dora.test",
  defaultAcceptHeader: "application/json; version=1.0",
}));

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
    ],
  },
};

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? "OK" : "Erreur",
    json: () => Promise.resolve(body),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("revue d’une anomalie : lecture", () => {
  test("appelle l’API de l’anomalie et rend sa réponse", async () => {
    const fetchFunction = vi.fn().mockResolvedValue(jsonResponse(ANOMALY));

    const anomaly = await getAnomalyReview("12", fetchFunction);

    expect(anomaly).toEqual(ANOMALY);
    expect(fetchFunction).toHaveBeenCalledTimes(1);
    const [url, options] = fetchFunction.mock.calls[0];
    expect(url).toBe("https://api.dora.test/audit-content/anomalies/12/");
    expect(options.method).toBeUndefined();
    expect(options.headers.Accept).toBe("application/json; version=1.0");
  });

  test("encode l’identifiant dans l’URL", async () => {
    const fetchFunction = vi.fn().mockResolvedValue(jsonResponse({}, 404));

    await getAnomalyReview("../services", fetchFunction);

    expect(fetchFunction.mock.calls[0][0]).toBe(
      "https://api.dora.test/audit-content/anomalies/..%2Fservices/"
    );
  });

  test.each([401, 404])("rend null quand l’API répond %i", async (status) => {
    const fetchFunction = vi.fn().mockResolvedValue(jsonResponse({}, status));

    expect(await getAnomalyReview("12", fetchFunction)).toBeNull();
  });
});

describe("revue d’une anomalie : décision", () => {
  test.each(["removal_confirmed", "kept"] as const)(
    "envoie la décision %s et rend l’anomalie résolue",
    async (decision) => {
      const resolved = { ...ANOMALY, resolution: decision };
      const fetchMock = vi.fn().mockResolvedValue(jsonResponse(resolved));
      vi.stubGlobal("fetch", fetchMock);

      const anomaly = await postAnomalyDecision(12, decision);

      expect(anomaly).toEqual(resolved);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, options] = fetchMock.mock.calls[0];
      expect(url).toBe("https://api.dora.test/audit-content/anomalies/12/");
      expect(options.method).toBe("POST");
      expect(options.headers["Content-Type"]).toBe("application/json");
      expect(JSON.parse(options.body)).toEqual({ decision });
    }
  );

  test("lève une erreur quand l’API refuse la décision", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({}, 400)));

    await expect(postAnomalyDecision(12, "kept")).rejects.toThrow("Erreur");
  });
});
